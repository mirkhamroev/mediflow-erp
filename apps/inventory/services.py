from datetime import date
from decimal import Decimal
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.core.exceptions import ValidationError

from apps.accounts.models import User
from .models import (
    Product,
    Warehouse,
    StorageLocation,
    InventoryBatch,
    StockMovement,
    TemperatureLog,
)


class StockMovementService:
    """
    Domain service governing inventory mutations and stock ledger postings (Task 9.4).
    All physical inventory additions, transfers, reservations, and deductions execute through
    this service under strict ACID database transactions with row-level locks.
    """

    @staticmethod
    def create_batch_receipt(
        product: Product,
        warehouse: Warehouse,
        batch_number: str,
        expiration_date: date,
        quantity: int,
        purchase_price: Decimal = Decimal('0.00'),
        selling_price: Decimal = Decimal('0.00'),
        storage_location: StorageLocation = None,
        supplier=None,
        manufacture_date: date = None,
        performed_by: User = None,
        reference_number: str = '',
        notes: str = '',
    ) -> InventoryBatch:
        """
        Record receipt of an incoming product batch and append an initial RECEIPT ledger entry.

        Args:
            product: The Product being received.
            warehouse: Destination warehouse.
            batch_number: Unique lot/batch identifier.
            expiration_date: Shelf-life expiration date.
            quantity: Received quantity (must be > 0).
            purchase_price: Unit procurement cost.
            selling_price: Baseline patient dispensing price.
            storage_location: Optional specific location inside warehouse.
            supplier: Supplier delivering the batch.
            manufacture_date: Optional production date.
            performed_by: User executing the receipt operation.
            reference_number: Inbound PO or invoice reference.
            notes: Operational annotations.

        Returns:
            The newly created InventoryBatch instance.

        Raises:
            ValidationError: If quantity <= 0 or expiration date is in the past.
        """
        if quantity <= 0:
            raise ValidationError("Received quantity must be greater than zero.")

        # In-line comment: Reject expired batches at the point of receipt
        if expiration_date <= date.today():
            raise ValidationError(f"Cannot receive expired stock (expiration date: {expiration_date}).")

        # In-line comment: Ensure location belongs to the target warehouse
        if storage_location and storage_location.warehouse_id != warehouse.id:
            raise ValidationError(f"Storage location '{storage_location.name}' does not belong to warehouse '{warehouse.name}'.")

        # In-line comment: Wrap the entire receipt operation in a database transaction boundary
        with transaction.atomic():
            # In-line comment: Create the batch record tracking this manufactured lot
            batch = InventoryBatch.objects.create(
                product=product,
                warehouse=warehouse,
                storage_location=storage_location,
                supplier=supplier,
                batch_number=batch_number,
                manufacture_date=manufacture_date,
                expiration_date=expiration_date,
                purchase_price=purchase_price,
                selling_price=selling_price,
                initial_quantity=quantity,
                quantity=quantity,
                reserved_quantity=0,
                status=InventoryBatch.Status.AVAILABLE,
            )

            # In-line comment: Append immutable RECEIPT record to the stock ledger
            StockMovement.objects.create(
                movement_type=StockMovement.MovementType.RECEIPT,
                product=product,
                batch=batch,
                quantity=quantity,
                quantity_before=0,
                quantity_after=quantity,
                destination_warehouse=warehouse,
                destination_location=storage_location,
                reference_number=reference_number,
                unit_price=purchase_price,
                performed_by=performed_by,
                notes=notes or f"Initial batch receipt of {quantity} units",
            )

            return batch

    @staticmethod
    def transfer_stock(
        batch_id: str,
        destination_warehouse: Warehouse,
        quantity: int,
        destination_location: StorageLocation = None,
        performed_by: User = None,
        reference_number: str = '',
        notes: str = '',
    ) -> InventoryBatch:
        """
        Transfer available stock from an existing batch to a target warehouse or location.
        Uses row-level locking to guarantee concurrency safety and records reciprocal ledger movements.

        Args:
            batch_id: Primary key of source InventoryBatch.
            destination_warehouse: Target facility receiving the stock.
            quantity: Units to transfer (must be > 0 and <= available quantity).
            destination_location: Optional shelf/bin within destination warehouse.
            performed_by: Staff member executing the transfer.
            reference_number: Transfer order or dispatch manifest reference.
            notes: Operational annotations.

        Returns:
            The destination InventoryBatch instance holding the transferred inventory.

        Raises:
            ValidationError: If transfer quantity is invalid or exceeds unreserved stock.
        """
        if quantity <= 0:
            raise ValidationError("Transfer quantity must be greater than zero.")

        # In-line comment: Verify destination location belongs to destination warehouse
        if destination_location and destination_location.warehouse_id != destination_warehouse.id:
            raise ValidationError("Destination location does not belong to the destination warehouse.")

        # In-line comment: Open atomic transaction for source deduction and destination credit
        with transaction.atomic():
            # In-line comment: Acquire row-level lock on source batch to prevent race condition during transfer
            source_batch = InventoryBatch.objects.select_for_update().get(pk=batch_id)

            if source_batch.available_for_dispensing < quantity:
                raise ValidationError(
                    f"Insufficient available stock for transfer. Requested: {quantity}, "
                    f"Available: {source_batch.available_for_dispensing}."
                )

            # In-line comment: Capture snapshot before state mutation
            source_qty_before = source_batch.quantity
            source_qty_after = source_qty_before - quantity

            # In-line comment: Update source batch quantity and persist
            source_batch.quantity = source_qty_after
            source_batch.save(update_fields=['quantity', 'status', 'updated_at'])

            # In-line comment: Record outbound TRANSFER movement for source warehouse
            StockMovement.objects.create(
                movement_type=StockMovement.MovementType.TRANSFER,
                product=source_batch.product,
                batch=source_batch,
                quantity=-quantity,
                quantity_before=source_qty_before,
                quantity_after=source_qty_after,
                source_warehouse=source_batch.warehouse,
                source_location=source_batch.storage_location,
                destination_warehouse=destination_warehouse,
                destination_location=destination_location,
                reference_number=reference_number,
                unit_price=source_batch.purchase_price,
                performed_by=performed_by,
                notes=notes or f"Outbound transfer of {quantity} units to {destination_warehouse.name}",
            )

            # In-line comment: Check if matching batch already exists at destination, or create new batch
            dest_batch, created = InventoryBatch.objects.select_for_update().get_or_create(
                product=source_batch.product,
                warehouse=destination_warehouse,
                batch_number=source_batch.batch_number,
                defaults={
                    'storage_location': destination_location,
                    'supplier': source_batch.supplier,
                    'manufacture_date': source_batch.manufacture_date,
                    'expiration_date': source_batch.expiration_date,
                    'purchase_price': source_batch.purchase_price,
                    'selling_price': source_batch.selling_price,
                    'initial_quantity': quantity,
                    'quantity': 0,
                    'reserved_quantity': 0,
                    'status': InventoryBatch.Status.AVAILABLE,
                }
            )

            dest_qty_before = dest_batch.quantity
            dest_qty_after = dest_qty_before + quantity
            dest_batch.quantity = dest_qty_after
            if destination_location and not dest_batch.storage_location:
                dest_batch.storage_location = destination_location
            dest_batch.save(update_fields=['quantity', 'storage_location', 'status', 'updated_at'])

            # In-line comment: Record inbound TRANSFER movement for destination warehouse
            StockMovement.objects.create(
                movement_type=StockMovement.MovementType.TRANSFER,
                product=dest_batch.product,
                batch=dest_batch,
                quantity=quantity,
                quantity_before=dest_qty_before,
                quantity_after=dest_qty_after,
                source_warehouse=source_batch.warehouse,
                source_location=source_batch.storage_location,
                destination_warehouse=destination_warehouse,
                destination_location=destination_location,
                reference_number=reference_number,
                unit_price=source_batch.purchase_price,
                performed_by=performed_by,
                notes=notes or f"Inbound transfer of {quantity} units from {source_batch.warehouse.name}",
            )

            return dest_batch

    @staticmethod
    def adjust_stock(
        batch_id: str,
        new_quantity: int,
        performed_by: User = None,
        reference_number: str = '',
        notes: str = '',
    ) -> InventoryBatch:
        """
        Adjust physical batch stock based on physical cycle counts or reconciliation audits.

        Args:
            batch_id: Primary key of InventoryBatch to adjust.
            new_quantity: Reconciled physical count (must be >= reserved_quantity).
            performed_by: Staff member performing the cycle count adjustment.
            reference_number: Audit report or cycle count ticket number.
            notes: Audit justification for variance.

        Returns:
            The updated InventoryBatch instance.

        Raises:
            ValidationError: If new_quantity is negative or less than already reserved quantity.
        """
        if new_quantity < 0:
            raise ValidationError("Batch quantity cannot be adjusted to a negative number.")

        # In-line comment: Encapsulate adjustment in transaction with lock
        with transaction.atomic():
            # In-line comment: Lock batch row for exclusive adjustment update
            batch = InventoryBatch.objects.select_for_update().get(pk=batch_id)

            if new_quantity < batch.reserved_quantity:
                raise ValidationError(
                    f"New quantity ({new_quantity}) cannot be lower than existing reserved quantity ({batch.reserved_quantity})."
                )

            qty_before = batch.quantity
            delta = new_quantity - qty_before

            if delta == 0:
                return batch  # No variance detected

            # In-line comment: Update batch physical count
            batch.quantity = new_quantity
            batch.save(update_fields=['quantity', 'status', 'updated_at'])

            # In-line comment: Record ledger ADJUSTMENT entry reflecting positive or negative variance
            StockMovement.objects.create(
                movement_type=StockMovement.MovementType.ADJUSTMENT,
                product=batch.product,
                batch=batch,
                quantity=delta,
                quantity_before=qty_before,
                quantity_after=new_quantity,
                source_warehouse=batch.warehouse if delta < 0 else None,
                source_location=batch.storage_location if delta < 0 else None,
                destination_warehouse=batch.warehouse if delta > 0 else None,
                destination_location=batch.storage_location if delta > 0 else None,
                reference_number=reference_number,
                unit_price=batch.purchase_price,
                performed_by=performed_by,
                notes=notes or f"Inventory cycle count adjustment (Variance: {delta:+d})",
            )

            return batch

    @staticmethod
    def reserve_stock(
        batch_id: str,
        quantity: int,
        performed_by: User = None,
        reference_number: str = '',
        notes: str = '',
    ) -> InventoryBatch:
        """
        Reserve a quantity of batch stock for a pending clinical prescription or inpatient order.
        Guarantees that the reserved units cannot be allocated to another doctor or order.

        Args:
            batch_id: Primary key of InventoryBatch to reserve from.
            quantity: Number of units to reserve (must be > 0 and <= available stock).
            performed_by: Requesting user / clinical staff.
            reference_number: Prescription RX# or Clinical Order reference.
            notes: Clinical reservation notes.

        Returns:
            The updated InventoryBatch instance with updated reserved_quantity.

        Raises:
            ValidationError: If requested quantity is not available.
        """
        if quantity <= 0:
            raise ValidationError("Reservation quantity must be greater than zero.")

        # In-line comment: Atomic transaction with row-level lock ensures race condition prevention
        with transaction.atomic():
            # In-line comment: SELECT ... FOR UPDATE acquires database row lock
            batch = InventoryBatch.objects.select_for_update().get(pk=batch_id)

            if batch.available_for_dispensing < quantity:
                raise ValidationError(
                    f"Cannot reserve {quantity} units from batch '{batch.batch_number}'. "
                    f"Only {batch.available_for_dispensing} units available."
                )

            # In-line comment: Increment reservation counter (physical quantity remains unchanged)
            batch.reserved_quantity += quantity
            batch.save(update_fields=['reserved_quantity', 'status', 'updated_at'])

            # In-line comment: Record RESERVATION event in stock ledger (delta is 0 as physical count doesn't change yet)
            StockMovement.objects.create(
                movement_type=StockMovement.MovementType.RESERVATION,
                product=batch.product,
                batch=batch,
                quantity=0,
                quantity_before=batch.quantity,
                quantity_after=batch.quantity,
                source_warehouse=batch.warehouse,
                source_location=batch.storage_location,
                reference_number=reference_number,
                unit_price=batch.selling_price,
                performed_by=performed_by,
                notes=notes or f"Reserved {quantity} units for {reference_number}",
            )

            return batch

    @staticmethod
    def release_reservation(
        batch_id: str,
        quantity: int,
        performed_by: User = None,
        reference_number: str = '',
        notes: str = '',
    ) -> InventoryBatch:
        """
        Release previously reserved stock back to general availability (e.g. cancelled prescription).

        Args:
            batch_id: Primary key of InventoryBatch.
            quantity: Number of units to release.
            performed_by: User releasing the reservation.
            reference_number: Cancelled order reference.
            notes: Reason for release.

        Returns:
            The updated InventoryBatch instance.
        """
        if quantity <= 0:
            raise ValidationError("Release quantity must be greater than zero.")

        with transaction.atomic():
            # In-line comment: Lock batch row during reservation release
            batch = InventoryBatch.objects.select_for_update().get(pk=batch_id)

            release_amount = min(quantity, batch.reserved_quantity)
            batch.reserved_quantity -= release_amount
            batch.save(update_fields=['reserved_quantity', 'status', 'updated_at'])

            # In-line comment: Log RELEASE_RESERVATION event in stock ledger
            StockMovement.objects.create(
                movement_type=StockMovement.MovementType.RELEASE_RESERVATION,
                product=batch.product,
                batch=batch,
                quantity=0,
                quantity_before=batch.quantity,
                quantity_after=batch.quantity,
                source_warehouse=batch.warehouse,
                source_location=batch.storage_location,
                reference_number=reference_number,
                unit_price=batch.selling_price,
                performed_by=performed_by,
                notes=notes or f"Released reservation of {release_amount} units for {reference_number}",
            )

            return batch

    @staticmethod
    def dispense_stock(
        batch_id: str,
        quantity: int,
        is_previously_reserved: bool = False,
        performed_by: User = None,
        reference_number: str = '',
        notes: str = '',
    ) -> InventoryBatch:
        """
        Dispense medication or consumables to a patient, permanently deducting from on-hand stock.
        Accommodates both pre-reserved fulfillment and immediate walk-in counter dispensing.

        Args:
            batch_id: Primary key of InventoryBatch being dispensed.
            quantity: Number of units dispensed (must be > 0).
            is_previously_reserved: True if stock was pre-reserved via reserve_stock.
            performed_by: Dispensing pharmacist or nurse.
            reference_number: Prescription RX# or Patient Billing Folio#.
            notes: Dispensing instructions or clinical label.

        Returns:
            The updated InventoryBatch instance.

        Raises:
            ValidationError: If batch is expired, inactive, or lacks sufficient inventory.
        """
        if quantity <= 0:
            raise ValidationError("Dispensed quantity must be greater than zero.")

        with transaction.atomic():
            # In-line comment: Lock batch row for exclusive deduction
            batch = InventoryBatch.objects.select_for_update().get(pk=batch_id)

            # In-line comment: Block dispensing of expired medication
            if batch.is_expired:
                raise ValidationError(f"Batch '{batch.batch_number}' is expired ({batch.expiration_date}) and cannot be dispensed.")

            # In-line comment: Check stock availability depending on prior reservation state
            if is_previously_reserved:
                if batch.reserved_quantity < quantity:
                    raise ValidationError(
                        f"Cannot dispense {quantity} units: batch has only {batch.reserved_quantity} units reserved."
                    )
                # Release reservation allocation since physical dispensing consumes it
                batch.reserved_quantity -= quantity
            else:
                if batch.available_for_dispensing < quantity:
                    raise ValidationError(
                        f"Cannot dispense {quantity} units: only {batch.available_for_dispensing} units available."
                    )

            qty_before = batch.quantity
            qty_after = qty_before - quantity

            # In-line comment: Commit physical inventory deduction
            batch.quantity = qty_after
            batch.save(update_fields=['quantity', 'reserved_quantity', 'status', 'updated_at'])

            # In-line comment: Append DISPENSING entry to the stock movement ledger
            StockMovement.objects.create(
                movement_type=StockMovement.MovementType.DISPENSING,
                product=batch.product,
                batch=batch,
                quantity=-quantity,
                quantity_before=qty_before,
                quantity_after=qty_after,
                source_warehouse=batch.warehouse,
                source_location=batch.storage_location,
                reference_number=reference_number,
                unit_price=batch.selling_price,
                performed_by=performed_by,
                notes=notes or f"Dispensed {quantity} units for {reference_number}",
            )

            return batch

    @staticmethod
    def record_expiration(
        batch_id: str,
        performed_by: User = None,
        reference_number: str = '',
        notes: str = '',
    ) -> InventoryBatch:
        """
        Write off and dispose of expired inventory stock, setting available quantity to 0
        and recording an EXPIRATION ledger entry for legal audit compliance.

        Args:
            batch_id: Primary key of expired InventoryBatch.
            performed_by: User authorizing disposal.
            reference_number: Disposal certificate or waste manifest number.
            notes: Disposal method (e.g. incineration, medical hazardous waste).

        Returns:
            The expired InventoryBatch instance.
        """
        with transaction.atomic():
            # In-line comment: Lock batch row for write-off
            batch = InventoryBatch.objects.select_for_update().get(pk=batch_id)

            qty_to_expire = batch.quantity
            if qty_to_expire == 0:
                # In-line comment: Already depleted, just ensure status is EXPIRED
                batch.status = InventoryBatch.Status.EXPIRED
                batch.save(update_fields=['status', 'updated_at'])
                return batch

            batch.quantity = 0
            batch.reserved_quantity = 0
            batch.status = InventoryBatch.Status.EXPIRED
            batch.save(update_fields=['quantity', 'reserved_quantity', 'status', 'updated_at'])

            # In-line comment: Record EXPIRATION disposal in the stock ledger
            StockMovement.objects.create(
                movement_type=StockMovement.MovementType.EXPIRATION,
                product=batch.product,
                batch=batch,
                quantity=-qty_to_expire,
                quantity_before=qty_to_expire,
                quantity_after=0,
                source_warehouse=batch.warehouse,
                source_location=batch.storage_location,
                reference_number=reference_number,
                unit_price=batch.purchase_price,
                performed_by=performed_by,
                notes=notes or f"Disposal of {qty_to_expire} expired units (Expiry: {batch.expiration_date})",
            )

            return batch


class FEFOAllocationService:
    """
    First-Expire, First-Out (FEFO) Allocation Engine (Task 9.2, 10.3).
    Automatically prioritizes batches with the nearest expiration date, ensuring stock rotation,
    preventing pharmaceutical wastage, and rejecting expired inventory lots.
    """

    @staticmethod
    def get_eligible_batches(product: Product, warehouse: Warehouse = None):
        """
        Query all valid, non-expired batches for a product sorted strictly by FEFO order.

        Args:
            product: The Product to query.
            warehouse: Optional filter for a specific pharmacy warehouse depot.

        Returns:
            QuerySet of InventoryBatch ordered by expiration_date ASC, received_at ASC.
        """
        today = date.today()
        # In-line comment: Filter out expired, recalled, or quarantined batches
        qs = InventoryBatch.objects.filter(
            product=product,
            status=InventoryBatch.Status.AVAILABLE,
            expiration_date__gt=today,
            quantity__gt=F('reserved_quantity'),  # Available unreserved quantity > 0
        )
        if warehouse:
            qs = qs.filter(warehouse=warehouse)

        # In-line comment: FEFO sort: nearest expiration date first, then oldest receipt timestamp
        return qs.order_by('expiration_date', 'received_at')

    @staticmethod
    def allocate_stock_fefo(
        product: Product,
        required_quantity: int,
        warehouse: Warehouse = None,
        performed_by: User = None,
        reference_number: str = '',
        reserve_only: bool = True,
    ) -> list:
        """
        Allocate required product stock across eligible batches according to FEFO principles.
        Operates inside a database transaction with row locks to prevent concurrent race-condition over-allocation.

        Args:
            product: The Product requested.
            required_quantity: Total units required (must be > 0).
            warehouse: Optional specific warehouse to allocate from.
            performed_by: Authenticated staff member requesting allocation.
            reference_number: Prescription or clinical order identifier.
            reserve_only: If True, reserves stock; if False, dispenses directly.

        Returns:
            List of allocation dictionaries: [{'batch': InventoryBatch, 'quantity': int}, ...]

        Raises:
            ValidationError: If total available stock across eligible batches is insufficient.
        """
        if required_quantity <= 0:
            raise ValidationError("Required allocation quantity must be greater than zero.")

        # In-line comment: Wrap multi-batch allocation in an atomic transaction
        with transaction.atomic():
            today = date.today()

            # In-line comment: Fetch eligible candidate batch IDs in FEFO order
            candidate_qs = InventoryBatch.objects.filter(
                product=product,
                status=InventoryBatch.Status.AVAILABLE,
                expiration_date__gt=today,
            )
            if warehouse:
                candidate_qs = candidate_qs.filter(warehouse=warehouse)

            candidate_batch_ids = list(
                candidate_qs.order_by('expiration_date', 'received_at').values_list('id', flat=True)
            )

            # In-line comment: Lock eligible batches for update to prevent simultaneous race conditions
            locked_batches = list(
                InventoryBatch.objects.filter(id__in=candidate_batch_ids)
                .select_for_update()
                .order_by('expiration_date', 'received_at')
            )

            # In-line comment: Verify total available capacity before executing any mutations
            total_available = sum(b.available_for_dispensing for b in locked_batches)
            if total_available < required_quantity:
                raise ValidationError(
                    f"Insufficient stock for product '{product.name}'. Required: {required_quantity}, "
                    f"Available in FEFO eligible batches: {total_available}."
                )

            allocations = []
            remaining_needed = required_quantity

            # In-line comment: Iterate through batches in FEFO sequence and satisfy quota
            for batch in locked_batches:
                if remaining_needed <= 0:
                    break

                batch_avail = batch.available_for_dispensing
                if batch_avail <= 0:
                    continue

                # Take the minimum of what is still needed and what this batch has available
                allocated_from_batch = min(remaining_needed, batch_avail)

                if reserve_only:
                    StockMovementService.reserve_stock(
                        batch_id=batch.id,
                        quantity=allocated_from_batch,
                        performed_by=performed_by,
                        reference_number=reference_number,
                        notes=f"FEFO reservation for {reference_number}",
                    )
                else:
                    StockMovementService.dispense_stock(
                        batch_id=batch.id,
                        quantity=allocated_from_batch,
                        is_previously_reserved=False,
                        performed_by=performed_by,
                        reference_number=reference_number,
                        notes=f"FEFO dispensing for {reference_number}",
                    )

                allocations.append({
                    'batch': batch,
                    'batch_number': batch.batch_number,
                    'expiration_date': batch.expiration_date,
                    'quantity': allocated_from_batch,
                })

                remaining_needed -= allocated_from_batch

            return allocations


class TemperatureMonitoringService:
    """
    Environmental temperature monitoring and cold-chain compliance service (Task 9.3 & 10.4).
    Evaluates temperature readings, detects excursions beyond safe thresholds,
    and identifies pharmaceutical batches potentially impacted by a cold-chain breach.
    """

    @staticmethod
    def log_temperature(
        warehouse: Warehouse,
        temperature: Decimal,
        storage_location: StorageLocation = None,
        humidity: Decimal = None,
        recorded_by: User = None,
        notes: str = '',
    ) -> TemperatureLog:
        """
        Record a temperature reading and flag whether a cold-chain breach occurred.

        Args:
            warehouse: The monitored facility.
            temperature: Recorded temperature in Celsius.
            storage_location: Optional specific storage compartment / refrigerator.
            humidity: Optional relative humidity percentage.
            recorded_by: User or automated IoT device.
            notes: Observation notes.

        Returns:
            The persisted TemperatureLog instance.
        """
        # In-line comment: Instantiate and save the temperature log; save() automatically computes is_out_of_range
        log = TemperatureLog(
            warehouse=warehouse,
            storage_location=storage_location,
            temperature=temperature,
            humidity=humidity,
            recorded_by=recorded_by,
            notes=notes,
        )
        log.save()
        return log

    @staticmethod
    def get_affected_batches_on_breach(temperature_log: TemperatureLog):
        """
        Identify inventory batches stored in a location where an out-of-range temperature was recorded.

        Args:
            temperature_log: The breached TemperatureLog record.

        Returns:
            QuerySet of InventoryBatch located in the compromised storage location or warehouse.
        """
        if not temperature_log.is_out_of_range:
            return InventoryBatch.objects.none()

        # In-line comment: If location-specific, narrow down to batches at that location; otherwise check entire warehouse
        if temperature_log.storage_location:
            return InventoryBatch.objects.filter(
                storage_location=temperature_log.storage_location,
                product__is_temperature_sensitive=True,
                status=InventoryBatch.Status.AVAILABLE,
            )

        return InventoryBatch.objects.filter(
            warehouse=temperature_log.warehouse,
            product__is_temperature_sensitive=True,
            status=InventoryBatch.Status.AVAILABLE,
        )
