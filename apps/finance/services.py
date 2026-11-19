from datetime import date, timedelta
from decimal import Decimal
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone
from django.core.exceptions import ValidationError

from apps.accounts.models import User
from apps.organizations.models import Hospital
from apps.clinical.models import (
    Patient,
    Encounter,
    Admission,
    Medication,
    Prescription,
    PrescriptionItem,
)
from apps.inventory.models import StockMovement
from .models import (
    Service,
    ServiceCategory,
    ServicePrice,
    MedicationPrice,
    PatientFolio,
    Invoice,
    InvoiceItem,
)


class BillingService:
    """
    Domain service orchestrating medical billing, folio management, and invoice operations (Task 12.2 & 12.3).
    Encapsulates all transaction boundaries, chargemaster lookups, price snapshotting,
    and financial state transitions.
    """

    @staticmethod
    def get_or_create_patient_folio(
        patient: Patient,
        encounter: Encounter = None,
        admission: Admission = None,
        notes: str = '',
    ) -> PatientFolio:
        """
        Retrieve an active open billing folio for a patient care episode, or instantiate a new one.

        Args:
            patient: The Patient receiving care.
            encounter: Optional outpatient encounter link.
            admission: Optional inpatient hospital admission link.
            notes: Initial folio notes or guarantor instructions.

        Returns:
            An active PatientFolio instance.
        """
        # In-line comment: First search for an existing open folio matching the specific encounter or admission
        if encounter:
            existing = PatientFolio.objects.filter(
                patient=patient,
                encounter=encounter,
                status=PatientFolio.Status.OPEN,
            ).first()
            if existing:
                return existing

        if admission:
            existing = PatientFolio.objects.filter(
                patient=patient,
                admission=admission,
                status=PatientFolio.Status.OPEN,
            ).first()
            if existing:
                return existing

        # In-line comment: If none exists, create a new active billing folio inside an atomic transaction
        with transaction.atomic():
            folio = PatientFolio.objects.create(
                patient=patient,
                encounter=encounter,
                admission=admission,
                status=PatientFolio.Status.OPEN,
                opened_at=timezone.now(),
                notes=notes,
            )
            return folio

    @staticmethod
    def get_service_price(service: Service, hospital: Hospital = None, on_date: date = None) -> Decimal:
        """
        Lookup the prevailing chargemaster price for a clinical service on a specific date.

        Args:
            service: The Service instance.
            hospital: Optional facility for localized price overrides.
            on_date: Effective date (defaults to today).

        Returns:
            Decimal monetary price tariff.
        """
        # In-line comment: Delegate to model method which handles date filtering and facility overrides
        return service.get_current_price(hospital=hospital, on_date=on_date)

    @staticmethod
    def get_medication_price(medication: Medication, hospital: Hospital = None, on_date: date = None) -> Decimal:
        """
        Lookup the active billing price for a pharmaceutical medication.

        Args:
            medication: The Medication instance.
            hospital: Optional facility override.
            on_date: Target valuation date (defaults to today).

        Returns:
            Decimal unit billing price.
        """
        val_date = on_date or date.today()

        # In-line comment: Query active prices matching the valuation date
        prices_qs = medication.billing_prices.filter(
            is_active=True,
            effective_from__lte=val_date,
        ).filter(
            models.Q(effective_to__isnull=True) | models.Q(effective_to__gte=val_date)
        )

        if hospital:
            hosp_override = prices_qs.filter(hospital=hospital).order_by('-effective_from').first()
            if hosp_override:
                return hosp_override.price

        global_price = prices_qs.filter(hospital__isnull=True).order_by('-effective_from').first()
        if global_price:
            return global_price.price

        return Decimal('0.00')

    @staticmethod
    def create_invoice(
        folio: PatientFolio,
        hospital: Hospital,
        items_data: list,
        tax_rate: Decimal = Decimal('0.00'),
        discount_amount: Decimal = Decimal('0.00'),
        discount_reason: str = '',
        due_days: int = 30,
        created_by: User = None,
        notes: str = '',
        auto_finalize: bool = False,
    ) -> Invoice:
        """
        Generate an itemized invoice for a patient folio with price snapshot preservation (Task 12.3).

        Args:
            folio: The active PatientFolio.
            hospital: Billing hospital facility.
            items_data: List of dicts specifying line items:
                        [{'item_type': str, 'description': str, 'quantity': Decimal,
                          'unit_price': Decimal (optional), 'service': Service (optional),
                          'medication': Medication (optional), 'discount_amount': Decimal (optional)}]
            tax_rate: Percentage VAT/Sales tax rate (e.g. 12.00).
            discount_amount: Discretionary invoice-level discount.
            discount_reason: Audit explanation for discount.
            due_days: Days until payment is due.
            created_by: Billing clerk / staff user.
            notes: Payment instructions or wire details.
            auto_finalize: If True, immediately transitions invoice to ISSUED.

        Returns:
            The created Invoice instance with all line items and calculated totals.

        Raises:
            ValidationError: If folio is closed, items_data is empty, or negative values are passed.
        """
        if folio.status == PatientFolio.Status.CLOSED:
            raise ValidationError("Cannot create an invoice for a closed patient folio.")

        if not items_data:
            raise ValidationError("Cannot create an invoice without any itemized line charges.")

        if discount_amount < Decimal('0.00'):
            raise ValidationError("Invoice discount cannot be negative.")

        if tax_rate < Decimal('0.00'):
            raise ValidationError("Tax rate cannot be negative.")

        # In-line comment: Enforce transaction boundary across invoice header and item creation
        with transaction.atomic():
            issue_d = date.today()
            due_d = issue_d + timedelta(days=due_days)

            # In-line comment: Instantiate invoice header record
            invoice = Invoice.objects.create(
                folio=folio,
                patient=folio.patient,
                hospital=hospital,
                status=Invoice.Status.DRAFT,
                issue_date=issue_d,
                due_date=due_d,
                tax_rate=tax_rate,
                discount_amount=discount_amount,
                discount_reason=discount_reason,
                created_by=created_by,
                notes=notes,
            )

            # In-line comment: Iterate through provided line items, resolving prices if not explicitly given
            for item in items_data:
                item_type = item.get('item_type', InvoiceItem.ItemType.SERVICE)
                service = item.get('service')
                medication = item.get('medication')
                desc = item.get('description', '')
                qty = Decimal(str(item.get('quantity', '1.00')))
                unit_price = item.get('unit_price')
                item_discount = Decimal(str(item.get('discount_amount', '0.00')))

                # In-line comment: Snapshot unit price from chargemaster if not explicitly provided
                if unit_price is None:
                    if service:
                        unit_price = BillingService.get_service_price(service=service, hospital=hospital, on_date=issue_d)
                        if not desc:
                            desc = service.name
                    elif medication:
                        unit_price = BillingService.get_medication_price(medication=medication, hospital=hospital, on_date=issue_d)
                        if not desc:
                            desc = medication.name
                    else:
                        unit_price = Decimal('0.00')
                else:
                    unit_price = Decimal(str(unit_price))

                if not desc:
                    desc = f"Charge for {item_type}"

                # In-line comment: Persist line item (save() automatically triggers recalculation of invoice totals)
                InvoiceItem.objects.create(
                    invoice=invoice,
                    item_type=item_type,
                    service=service,
                    medication=medication,
                    description=desc,
                    quantity=qty,
                    unit_price=unit_price,
                    discount_amount=item_discount,
                    notes=item.get('notes', ''),
                )

            # In-line comment: Refresh and commit final totals
            invoice.refresh_from_db()
            invoice.recalculate_totals()
            invoice.save(update_fields=['subtotal', 'tax_amount', 'total_amount', 'updated_at'])

            if auto_finalize:
                invoice = BillingService.finalize_invoice(invoice_id=invoice.id, finalized_by=created_by)

            return invoice

    @staticmethod
    def add_invoice_item(
        invoice_id: str,
        item_type: str,
        description: str,
        quantity: Decimal,
        unit_price: Decimal = None,
        service: Service = None,
        medication: Medication = None,
        discount_amount: Decimal = Decimal('0.00'),
        notes: str = '',
    ) -> InvoiceItem:
        """
        Add a single billable item to an existing draft invoice.

        Args:
            invoice_id: Primary key of target Invoice.
            item_type: Classification (service, medication, bed, etc.).
            description: Billing title.
            quantity: Units to charge.
            unit_price: Rate (auto-resolved from catalog if None).
            service: Optional Service FK.
            medication: Optional Medication FK.
            discount_amount: Line-level discount.
            notes: Itemized clinical or accounting note.

        Returns:
            The created InvoiceItem instance.

        Raises:
            ValidationError: If invoice is not in DRAFT status.
        """
        with transaction.atomic():
            # In-line comment: Acquire row lock on invoice to prevent concurrent modifications
            invoice = Invoice.objects.select_for_update().get(pk=invoice_id)

            if invoice.status != Invoice.Status.DRAFT:
                raise ValidationError("Cannot add items to a finalized or cancelled invoice.")

            if unit_price is None:
                if service:
                    unit_price = BillingService.get_service_price(service=service, hospital=invoice.hospital)
                elif medication:
                    unit_price = BillingService.get_medication_price(medication=medication, hospital=invoice.hospital)
                else:
                    unit_price = Decimal('0.00')

            item = InvoiceItem.objects.create(
                invoice=invoice,
                item_type=item_type,
                service=service,
                medication=medication,
                description=description,
                quantity=quantity,
                unit_price=unit_price,
                discount_amount=discount_amount,
                notes=notes,
            )
            return item

    @staticmethod
    def finalize_invoice(invoice_id: str, finalized_by: User = None) -> Invoice:
        """
        Finalize a draft invoice, transitioning it to ISSUED status and locking all line charges.

        Args:
            invoice_id: Primary key of target Invoice.
            finalized_by: Staff member approving finalization.

        Returns:
            The finalized Invoice instance.

        Raises:
            ValidationError: If invoice is not in DRAFT status or has no line items.
        """
        with transaction.atomic():
            # In-line comment: Lock invoice record for finalization
            invoice = Invoice.objects.select_for_update().get(pk=invoice_id)

            if invoice.status != Invoice.Status.DRAFT:
                raise ValidationError(f"Invoice is already {invoice.get_status_display().lower()} and cannot be finalized.")

            if invoice.items.count() == 0:
                raise ValidationError("Cannot finalize an invoice with zero line items.")

            # In-line comment: Perform final totals calculation before locking
            invoice.recalculate_totals()
            invoice.status = Invoice.Status.ISSUED
            invoice.finalized_at = timezone.now()
            invoice.finalized_by = finalized_by
            invoice.save(update_fields=['status', 'subtotal', 'tax_amount', 'total_amount', 'finalized_at', 'finalized_by', 'updated_at'])

            return invoice

    @staticmethod
    def cancel_invoice(invoice_id: str, cancellation_reason: str, cancelled_by: User = None) -> Invoice:
        """
        Cancel an issued or draft invoice with mandatory audit explanation (Task 12.3).

        Args:
            invoice_id: Primary key of target Invoice.
            cancellation_reason: Audit justification for voiding the invoice.
            cancelled_by: Staff member authorizing cancellation.

        Returns:
            The cancelled Invoice instance.

        Raises:
            ValidationError: If reason is missing, or invoice is already paid or cancelled.
        """
        if not cancellation_reason or not cancellation_reason.strip():
            raise ValidationError("A clear cancellation reason is mandatory to void an invoice.")

        with transaction.atomic():
            # In-line comment: Lock invoice row during cancellation
            invoice = Invoice.objects.select_for_update().get(pk=invoice_id)

            if invoice.status == Invoice.Status.CANCELLED:
                raise ValidationError("Invoice is already cancelled.")

            if invoice.status == Invoice.Status.PAID:
                raise ValidationError("Fully paid invoices cannot be cancelled directly; issue a formal refund first.")

            # In-line comment: Record cancellation timestamp, authorized user, and justification
            invoice.status = Invoice.Status.CANCELLED
            invoice.cancelled_at = timezone.now()
            invoice.cancelled_by = cancelled_by
            invoice.cancellation_reason = cancellation_reason.strip()
            invoice.save(update_fields=['status', 'cancelled_at', 'cancelled_by', 'cancellation_reason', 'updated_at'])

            return invoice

    @staticmethod
    def record_payment(
        invoice_id: str,
        amount: Decimal,
        recorded_by: User = None,
        notes: str = '',
    ) -> Invoice:
        """
        Apply a payment credit towards an outstanding invoice balance (Task 12.3 & Phase 16 preview).
        Updates cumulative paid amount and transitions status to PARTIALLY_PAID or PAID.

        Args:
            invoice_id: Primary key of target Invoice.
            amount: Monetary payment amount (must be > 0 and <= balance_due).
            recorded_by: Cashier / accountant user.
            notes: Payment reference / receipt details.

        Returns:
            The updated Invoice instance.

        Raises:
            ValidationError: If invoice is cancelled/draft or amount exceeds balance due.
        """
        if amount <= Decimal('0.00'):
            raise ValidationError("Payment amount must be greater than zero.")

        with transaction.atomic():
            # In-line comment: Lock invoice to prevent simultaneous overpayment race conditions
            invoice = Invoice.objects.select_for_update().get(pk=invoice_id)

            if invoice.status in [Invoice.Status.DRAFT, Invoice.Status.CANCELLED]:
                raise ValidationError(f"Cannot record payment on a {invoice.get_status_display().lower()} invoice.")

            if amount > invoice.balance_due:
                raise ValidationError(
                    f"Payment amount ({amount}) exceeds outstanding balance due ({invoice.balance_due})."
                )

            # In-line comment: Credit the payment to paid_amount
            invoice.paid_amount += amount

            # In-line comment: Transition status depending on whether full settlement has been reached
            if invoice.balance_due == Decimal('0.00'):
                invoice.status = Invoice.Status.PAID
            else:
                invoice.status = Invoice.Status.PARTIALLY_PAID

            invoice.save(update_fields=['paid_amount', 'status', 'updated_at'])

            return invoice


class ClinicalBillingTriggerService:
    """
    Automated Clinical-to-Finance Billing Engine (Phase 13).
    Translates clinical encounters, inpatient room stays, and pharmacy dispensing events
    into itemized billing charges with strict database-enforced idempotency rules
    to guarantee zero duplicate charges on retried or concurrent operations.
    """

    @staticmethod
    def get_or_create_draft_invoice(
        folio: PatientFolio,
        hospital: Hospital,
        created_by: User = None,
    ) -> Invoice:
        """
        Locate an active DRAFT invoice under the patient folio, or generate a new draft.

        Args:
            folio: The active PatientFolio.
            hospital: Healthcare facility providing care.
            created_by: Authenticated staff member or automated system user.

        Returns:
            A DRAFT Invoice instance ready to receive itemized line charges.
        """
        # In-line comment: First search for an existing editable draft invoice under this folio
        draft_invoice = folio.invoices.filter(status=Invoice.Status.DRAFT).first()
        if draft_invoice:
            return draft_invoice

        # In-line comment: If none exists, create a new draft invoice within transaction boundary
        with transaction.atomic():
            today = date.today()
            return Invoice.objects.create(
                folio=folio,
                patient=folio.patient,
                hospital=hospital,
                status=Invoice.Status.DRAFT,
                issue_date=today,
                due_date=today + timedelta(days=30),
                created_by=created_by,
                notes=f"Clinical care billing account for {folio.folio_number}",
            )

    @staticmethod
    def charge_consultation(
        encounter: Encounter,
        service: Service = None,
        unit_price: Decimal = None,
        performed_by: User = None,
        idempotency_key: str = None,
        notes: str = '',
    ) -> tuple[InvoiceItem, bool]:
        """
        Automatically accrue a professional consultation charge for a completed or active encounter (Task 13).
        Guarantees that retryable operations do not create duplicate fees.

        Args:
            encounter: The Clinical Encounter triggering the charge.
            service: Optional chargemaster Service override.
            unit_price: Optional manual rate override.
            performed_by: User executing or approving the trigger.
            idempotency_key: Optional custom idempotency token.
            notes: Operational annotations.

        Returns:
            Tuple of (InvoiceItem, created: bool).
        """
        # In-line comment: Construct deterministic idempotency key if omitted by caller
        key = idempotency_key or f"consultation:{encounter.id}"

        # In-line comment: Wrap query and charge insertion in database transaction
        with transaction.atomic():
            # In-line comment: Check if charge has already been registered using the unique idempotency key
            existing = InvoiceItem.objects.filter(idempotency_key=key).first()
            if existing:
                return existing, False

            # In-line comment: Resolve chargemaster service matching encounter type if not explicitly supplied
            if not service:
                service = Service.objects.filter(
                    service_type=Service.ServiceType.CONSULTATION,
                    is_active=True,
                ).first()

            # In-line comment: Snapshot consultation price from chargemaster tariff schedule
            if unit_price is None:
                if service:
                    unit_price = BillingService.get_service_price(
                        service=service,
                        hospital=encounter.hospital,
                        on_date=encounter.start_time.date(),
                    )
                else:
                    unit_price = Decimal('50.00')  # Default baseline consultation fee fallback

            # In-line comment: Retrieve or initialize the patient's billing folio for this encounter
            folio = BillingService.get_or_create_patient_folio(
                patient=encounter.patient,
                encounter=encounter,
                notes=f"Folio for {encounter.get_encounter_type_display()}",
            )

            # In-line comment: Obtain active draft invoice on the folio
            invoice = ClinicalBillingTriggerService.get_or_create_draft_invoice(
                folio=folio,
                hospital=encounter.hospital,
                created_by=performed_by,
            )

            desc = service.name if service else f"{encounter.get_encounter_type_display()} Fee"

            # In-line comment: Persist itemized line charge with unique idempotency token
            item = InvoiceItem.objects.create(
                invoice=invoice,
                item_type=InvoiceItem.ItemType.SERVICE,
                service=service,
                encounter=encounter,
                description=desc,
                quantity=Decimal('1.00'),
                unit_price=unit_price,
                idempotency_key=key,
                notes=notes or f"Automated billing trigger for encounter {encounter.id.hex[:8]}",
            )

            return item, True

    @staticmethod
    def charge_dispensed_medication(
        prescription_item: PrescriptionItem,
        quantity: Decimal = None,
        unit_price: Decimal = None,
        stock_movement: StockMovement = None,
        performed_by: User = None,
        idempotency_key: str = None,
        notes: str = '',
    ) -> tuple[InvoiceItem, bool]:
        """
        Automatically accrue a medication charge when a prescription item is dispensed by pharmacy (Task 13).
        Guarantees that repeat dispensing calls or webhook retries do not produce duplicate charges.

        Args:
            prescription_item: The prescribed item being dispensed.
            quantity: Quantity dispensed (defaults to prescribed quantity).
            unit_price: Unit billing price (defaults to batch selling price or tariff schedule).
            stock_movement: Optional inventory StockMovement ledger link.
            performed_by: Pharmacist or clinical user.
            idempotency_key: Optional custom idempotency key.
            notes: Clinical annotations.

        Returns:
            Tuple of (InvoiceItem, created: bool).
        """
        # In-line comment: Determine deterministic idempotency token
        if idempotency_key:
            key = idempotency_key
        elif stock_movement:
            key = f"dispense:{prescription_item.id}:{stock_movement.id}"
        else:
            key = f"dispense:{prescription_item.id}"

        with transaction.atomic():
            # In-line comment: Check for previous registration under this key to ensure idempotent execution
            existing = InvoiceItem.objects.filter(idempotency_key=key).first()
            if existing:
                return existing, False

            # In-line comment: Resolve quantity
            if quantity is None:
                quantity = Decimal(str(prescription_item.dispensed_quantity or prescription_item.quantity or 1))

            prescription = prescription_item.prescription
            patient = prescription.patient

            # In-line comment: Resolve hospital context from encounter or primary patient affiliation
            hospital = prescription.encounter.hospital if prescription.encounter else patient.primary_hospital
            if not hospital:
                from apps.organizations.models import Hospital
                hospital = Hospital.objects.filter(organization=patient.organization).first()

            # In-line comment: Snapshot unit price from stock movement or medication tariff schedule
            if unit_price is None:
                if stock_movement and stock_movement.unit_price > Decimal('0.00'):
                    unit_price = stock_movement.unit_price
                else:
                    unit_price = BillingService.get_medication_price(
                        medication=prescription_item.medication,
                        hospital=hospital,
                    )

            # In-line comment: Retrieve or create billing folio for the care episode
            folio = BillingService.get_or_create_patient_folio(
                patient=patient,
                encounter=prescription.encounter,
            )

            invoice = ClinicalBillingTriggerService.get_or_create_draft_invoice(
                folio=folio,
                hospital=hospital,
                created_by=performed_by,
            )

            med_name = prescription_item.medication.name
            desc = f"Medication: {med_name} (Qty: {quantity})"

            # In-line comment: Insert itemized charge into invoice ledger
            item = InvoiceItem.objects.create(
                invoice=invoice,
                item_type=InvoiceItem.ItemType.MEDICATION,
                medication=prescription_item.medication,
                prescription_item=prescription_item,
                stock_movement=stock_movement,
                description=desc,
                quantity=quantity,
                unit_price=unit_price,
                idempotency_key=key,
                notes=notes or f"Automated dispensing charge for RX item {prescription_item.id.hex[:8]}",
            )

            return item, True

    @staticmethod
    def charge_bed_accommodation(
        admission: Admission,
        days: Decimal = None,
        daily_rate: Decimal = None,
        service: Service = None,
        performed_by: User = None,
        idempotency_key: str = None,
        notes: str = '',
    ) -> tuple[InvoiceItem, bool]:
        """
        Accrue room and bed accommodation charges for an inpatient hospital stay (Task 13).

        Args:
            admission: The inpatient Admission instance.
            days: Number of accommodation days/nights (defaults to admission.total_stay_days).
            daily_rate: Room daily rate override (defaults to room.daily_rate).
            service: Optional chargemaster Service override.
            performed_by: Billing officer or admitting nurse.
            idempotency_key: Optional custom idempotency key.
            notes: Itemized annotations.

        Returns:
            Tuple of (InvoiceItem, created: bool).
        """
        # In-line comment: Default idempotency key to admission and current calendar date
        key = idempotency_key or f"bed_charge:{admission.id}:{date.today().strftime('%Y%m%d')}"

        with transaction.atomic():
            existing = InvoiceItem.objects.filter(idempotency_key=key).first()
            if existing:
                return existing, False

            # In-line comment: Calculate length of stay days
            if days is None:
                days = Decimal(str(admission.total_stay_days))

            # In-line comment: Resolve daily room rate
            if daily_rate is None:
                if admission.room and admission.room.daily_rate:
                    daily_rate = admission.room.daily_rate
                else:
                    daily_rate = Decimal('100.00')  # Default baseline bed rate fallback

            # In-line comment: Connect to admission billing folio
            folio = BillingService.get_or_create_patient_folio(
                patient=admission.patient,
                admission=admission,
                notes=f"Inpatient Billing Folio for {admission.admission_number}",
            )

            invoice = ClinicalBillingTriggerService.get_or_create_draft_invoice(
                folio=folio,
                hospital=admission.hospital,
                created_by=performed_by,
            )

            room_label = f"Room {admission.room.room_number}" if admission.room else "Ward Bed"
            bed_label = f"Bed {admission.bed.bed_number}" if admission.bed else ""
            desc = f"Inpatient Accommodation: {room_label} {bed_label} ({days} days)".strip()

            item = InvoiceItem.objects.create(
                invoice=invoice,
                item_type=InvoiceItem.ItemType.BED,
                service=service,
                admission=admission,
                description=desc,
                quantity=days,
                unit_price=daily_rate,
                idempotency_key=key,
                notes=notes or f"Inpatient room charge for admission {admission.admission_number}",
            )

            return item, True

    @staticmethod
    def charge_clinical_procedure(
        patient: Patient,
        service: Service,
        encounter: Encounter = None,
        admission: Admission = None,
        hospital: Hospital = None,
        quantity: Decimal = Decimal('1.00'),
        unit_price: Decimal = None,
        performed_by: User = None,
        idempotency_key: str = None,
        notes: str = '',
    ) -> tuple[InvoiceItem, bool]:
        """
        Accrue diagnostic, imaging (MRI, X-Ray), lab test, or surgical procedure charges (Task 13).

        Args:
            patient: The Patient receiving the procedure.
            service: Billable chargemaster Service.
            encounter: Optional outpatient encounter link.
            admission: Optional inpatient admission link.
            hospital: Optional Hospital override.
            quantity: Units performed.
            unit_price: Rate override (auto-resolved from catalog if None).
            performed_by: Medical staff member.
            idempotency_key: Deterministic idempotency token.
            notes: Clinical procedure notes.

        Returns:
            Tuple of (InvoiceItem, created: bool).
        """
        hosp = hospital or (encounter.hospital if encounter else (admission.hospital if admission else patient.primary_hospital))

        # In-line comment: Generate deterministic procedure idempotency key
        key = idempotency_key or f"procedure:{patient.id}:{service.id}:{date.today().strftime('%Y%m%d')}"

        with transaction.atomic():
            existing = InvoiceItem.objects.filter(idempotency_key=key).first()
            if existing:
                return existing, False

            if unit_price is None:
                unit_price = BillingService.get_service_price(service=service, hospital=hosp)

            folio = BillingService.get_or_create_patient_folio(
                patient=patient,
                encounter=encounter,
                admission=admission,
            )

            invoice = ClinicalBillingTriggerService.get_or_create_draft_invoice(
                folio=folio,
                hospital=hosp,
                created_by=performed_by,
            )

            item = InvoiceItem.objects.create(
                invoice=invoice,
                item_type=InvoiceItem.ItemType.SERVICE,
                service=service,
                encounter=encounter,
                admission=admission,
                description=service.name,
                quantity=quantity,
                unit_price=unit_price,
                idempotency_key=key,
                notes=notes or f"Clinical procedure charge: {service.name}",
            )

            return item, True
