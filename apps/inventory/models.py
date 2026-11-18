import uuid
from datetime import date
from decimal import Decimal
from django.db import models
from django.utils import timezone
from django.core.exceptions import ValidationError

from apps.accounts.models import User
from apps.commons.mixins import AuditableModelMixin
from apps.organizations.models import Organization, Hospital, Department


class ProductCategory(AuditableModelMixin, models.Model):
    """
    Hierarchical product categories for inventory items (Task 9.1).
    Groups pharmaceutical drugs, surgical consumables, lab reagents, etc.
    """
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    name = models.CharField(max_length=150, unique=True, help_text="Human-readable category name, e.g. Antibiotics, Surgical Consumables")
    code = models.CharField(max_length=50, unique=True, help_text="Unique category identifier or code, e.g. CAT-ANTIBIOTICS")
    description = models.TextField(blank=True, help_text="Detailed category description and usage guidelines")
    parent = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='subcategories',
        help_text="Optional parent category for hierarchical taxonomy",
    )
    is_active = models.BooleanField(default=True, help_text="Soft-state flag for active categorization")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Product Category'
        verbose_name_plural = 'Product Categories'
        ordering = ['name']

    def __str__(self):
        """
        Return the category name prefixed with parent if nested.
        """
        if self.parent:
            return f"{self.parent.name} -> {self.name}"
        return self.name

    def clean(self):
        """
        Validate category hierarchy to prevent self-referential circular inheritance.
        """
        # In-line comment: Prevent circular self-referencing hierarchy
        if self.parent_id and self.parent_id == self.pk:
            raise ValidationError({'parent': "A category cannot be its own parent."})


class Manufacturer(AuditableModelMixin, models.Model):
    """
    Pharmaceutical and medical supply manufacturer directory (Task 9.1).
    Captures manufacturing origins, regulatory certifications, and corporate contacts.
    """
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    name = models.CharField(max_length=255, unique=True, help_text="Official corporate manufacturer name, e.g. Pfizer, Novartis")
    code = models.CharField(max_length=50, unique=True, blank=True, help_text="Short unique manufacturer identifier, e.g. MFR-PFZ")
    country = models.CharField(max_length=100, blank=True, help_text="Country of corporate headquarters or manufacturing site")
    contact_email = models.EmailField(blank=True, help_text="Official representative email address")
    contact_phone = models.CharField(max_length=30, blank=True, help_text="Official representative telephone number")
    website = models.URLField(blank=True, help_text="Corporate official website URL")
    address = models.TextField(blank=True, help_text="Corporate registered address")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Manufacturer'
        verbose_name_plural = 'Manufacturers'
        ordering = ['name']

    def __str__(self):
        """Return the manufacturer official name."""
        return self.name

    def save(self, *args, **kwargs):
        """
        Auto-generate unique code if omitted, then persist.
        """
        if not self.code:
            # In-line comment: Normalize corporate name into an uppercase alphanumeric code prefix
            clean_name = ''.join(c for c in self.name if c.isalnum()).upper()[:8]
            self.code = f"MFR-{clean_name}-{uuid.uuid4().hex[:4].upper()}"
        super().save(*args, **kwargs)


class Supplier(AuditableModelMixin, models.Model):
    """
    Vendor and distribution partner directory for inventory procurement (Task 9.1).
    Manages distributor contacts, corporate tax numbers, and procurement terms.
    """
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    name = models.CharField(max_length=255, help_text="Commercial distributor or vendor name")
    code = models.CharField(max_length=50, unique=True, help_text="Unique vendor registration code, e.g. SUP-MEDPHARM")
    tax_id = models.CharField(max_length=50, blank=True, help_text="Official corporate tax registration number / TIN")
    contact_person = models.CharField(max_length=150, blank=True, help_text="Primary sales or operations account manager")
    email = models.EmailField(blank=True, help_text="Procurement order email address")
    phone = models.CharField(max_length=30, blank=True, help_text="Contact phone number")
    address = models.TextField(blank=True, help_text="Physical distribution center or warehouse address")
    payment_terms = models.CharField(max_length=100, blank=True, help_text="e.g. Net 30, Net 60, Advance Payment")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Supplier'
        verbose_name_plural = 'Suppliers'
        ordering = ['name']

    def __str__(self):
        """Return vendor name and unique code."""
        return f"{self.name} ({self.code})"


class Product(AuditableModelMixin, models.Model):
    """
    Stockable Product Master Catalog (Task 9.1).
    Unifies pharmaceutical medications (linked to clinical Medication) and medical consumables,
    tracking inventory parameters, safety thresholds, and cold-chain constraints.
    """
    class ProductType(models.TextChoices):
        MEDICATION = 'medication', 'Medication / Pharmaceutical'
        MEDICAL_SUPPLY = 'medical_supply', 'Medical Supply / Consumable'
        EQUIPMENT = 'equipment', 'Medical Equipment / Device'
        REAGENT = 'reagent', 'Laboratory Reagent'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    name = models.CharField(max_length=255, db_index=True, help_text="Commercial product display name")
    sku = models.CharField(max_length=100, unique=True, db_index=True, help_text="Stock Keeping Unit / internal product code")
    barcode = models.CharField(max_length=100, blank=True, db_index=True, help_text="EAN / UPC / GS1 standardized barcode string")
    product_type = models.CharField(max_length=20, choices=ProductType.choices, default=ProductType.MEDICATION)
    category = models.ForeignKey(ProductCategory, on_delete=models.PROTECT, related_name='products')
    manufacturer = models.ForeignKey(Manufacturer, null=True, blank=True, on_delete=models.SET_NULL, related_name='products')
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.SET_NULL, related_name='products')

    # Linkage to clinical Medication (bridges pharmacy inventory to clinical prescribing)
    medication = models.ForeignKey(
        'clinical.Medication',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='inventory_products',
        help_text="Clinical master drug definition if this product is a pharmaceutical medication",
    )

    unit_of_measure = models.CharField(
        max_length=50,
        default='unit',
        help_text="Standard unit of dispensing/packaging, e.g. vial, tablet, box, ampoule, kit",
    )
    description = models.TextField(blank=True, help_text="Product technical specifications, indications, or handling notes")
    requires_prescription = models.BooleanField(
        default=False,
        help_text="Flag indicating this item cannot be dispensed without an issued clinical prescription",
    )
    is_controlled_substance = models.BooleanField(
        default=False,
        help_text="Flag for narcotics or scheduled substances requiring dual authorization and strict audit trails",
    )

    # Temperature and cold-chain management (Phase 9 & 10)
    is_temperature_sensitive = models.BooleanField(
        default=False,
        help_text="Flag indicating strict cold-chain or climate control requirement",
    )
    min_temperature = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Minimum allowed storage temperature in Celsius (e.g. 2.00 for cold chain)",
    )
    max_temperature = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Maximum allowed storage temperature in Celsius (e.g. 8.00 for cold chain)",
    )

    # Inventory safety levels
    reorder_level = models.PositiveIntegerField(
        default=10,
        help_text="Threshold quantity triggering replenishment alerts",
    )
    target_stock = models.PositiveIntegerField(
        default=100,
        help_text="Target optimal stock inventory level",
    )

    is_active = models.BooleanField(default=True)
    organization = models.ForeignKey(
        Organization,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='inventory_products',
    )
    hospital = models.ForeignKey(
        Hospital,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='inventory_products',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Product'
        verbose_name_plural = 'Products'
        ordering = ['name']

    def __str__(self):
        """Return product name and SKU."""
        return f"{self.name} [{self.sku}]"

    def clean(self):
        """
        Validate model integrity:
        - If temperature sensitive, min and max temperatures must be specified and valid.
        - If product is of type MEDICATION, ensure unit_of_measure is specified.
        """
        # In-line comment: Verify cold chain bounds consistency (min temperature cannot exceed max temperature)
        if self.is_temperature_sensitive:
            if self.min_temperature is None or self.max_temperature is None:
                raise ValidationError({
                    'is_temperature_sensitive': "Temperature-sensitive products must define both min_temperature and max_temperature."
                })
            if self.min_temperature > self.max_temperature:
                raise ValidationError({
                    'min_temperature': f"Minimum temperature ({self.min_temperature}°C) cannot exceed maximum temperature ({self.max_temperature}°C)."
                })

    @property
    def total_on_hand(self):
        """
        Calculate total unreserved available quantity across all non-expired batches.
        """
        # In-line comment: Query active batches and aggregate remaining quantity
        today = date.today()
        # Sum quantities for batches that are active and not expired
        active_batches = self.batches.filter(
            status=InventoryBatch.Status.AVAILABLE,
            expiration_date__gt=today,
        )
        total = sum(batch.available_for_dispensing for batch in active_batches)
        return total

    @property
    def is_low_stock(self):
        """
        Return True if available stock is at or below the reorder threshold.
        """
        return self.total_on_hand <= self.reorder_level


class Warehouse(AuditableModelMixin, models.Model):
    """
    Physical storage facility or hospital pharmacy depot (Task 9.3).
    Differentiates central warehouse, inpatient pharmacies, emergency department stocks, etc.
    """
    class WarehouseType(models.TextChoices):
        CENTRAL = 'central', 'Central Warehouse'
        PHARMACY = 'pharmacy', 'Main Hospital Pharmacy'
        EMERGENCY = 'emergency', 'Emergency Room Sub-Pharmacy'
        WARD_STOCK = 'ward_stock', 'Ward / Department Stock'
        OR_STOCK = 'or_stock', 'Operating Room Stock'
        QUARANTINE = 'quarantine', 'Quarantine / Damaged Stock'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    name = models.CharField(max_length=200, help_text="Warehouse / pharmacy depot name")
    code = models.CharField(max_length=50, unique=True, help_text="Unique facility code, e.g. WH-MAIN-01")
    warehouse_type = models.CharField(max_length=20, choices=WarehouseType.choices, default=WarehouseType.PHARMACY)
    hospital = models.ForeignKey(Hospital, on_delete=models.CASCADE, related_name='warehouses')
    department = models.ForeignKey(
        Department,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='warehouses',
        help_text="Optional hospital department owning this stock location",
    )
    manager = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='managed_warehouses',
        help_text="Chief pharmacist or inventory supervisor responsible for facility",
    )
    is_temperature_controlled = models.BooleanField(
        default=False,
        help_text="Flag indicating entire facility operates under monitored climate control",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Warehouse'
        verbose_name_plural = 'Warehouses'
        ordering = ['hospital', 'name']

    def __str__(self):
        """Return warehouse name with hospital context."""
        return f"{self.name} ({self.code}) - {self.hospital.name}"


class StorageLocation(AuditableModelMixin, models.Model):
    """
    Granular physical location within a warehouse (Task 9.3).
    Tracks exact aisle, shelf, and bin coordinates, plus specialized climate compartments.
    """
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.CASCADE, related_name='locations')
    name = models.CharField(max_length=150, help_text="Human-readable location label, e.g. Shelf A-01, Refrigerator R-02")
    code = models.CharField(max_length=50, help_text="Unique location code within the warehouse, e.g. LOC-R02-B14")
    aisle = models.CharField(max_length=50, blank=True, help_text="Aisle identifier or corridor number")
    shelf = models.CharField(max_length=50, blank=True, help_text="Shelf tier or row coordinate")
    bin = models.CharField(max_length=50, blank=True, help_text="Bin or box slot coordinate")
    is_temperature_controlled = models.BooleanField(
        default=False,
        help_text="Flag indicating specialized climate storage (e.g. cold-chain vaccine refrigerator)",
    )
    target_min_temperature = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Minimum target temperature in Celsius (e.g. 2.00)",
    )
    target_max_temperature = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Maximum target temperature in Celsius (e.g. 8.00)",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Storage Location'
        verbose_name_plural = 'Storage Locations'
        ordering = ['warehouse', 'code']
        constraints = [
            models.UniqueConstraint(
                fields=['warehouse', 'code'],
                name='unique_warehouse_location_code',
            )
        ]

    def __str__(self):
        """Return location code and parent warehouse."""
        return f"{self.warehouse.name} -> {self.name} [{self.code}]"

    def clean(self):
        """
        Validate storage location temperature bounds if marked temperature controlled.
        """
        # In-line comment: Ensure target temperature boundaries are coherent when climate control is enabled
        if self.is_temperature_controlled:
            if self.target_min_temperature is not None and self.target_max_temperature is not None:
                if self.target_min_temperature > self.target_max_temperature:
                    raise ValidationError({
                        'target_min_temperature': f"Target min temperature ({self.target_min_temperature}°C) cannot exceed max temperature ({self.target_max_temperature}°C)."
                    })


class InventoryBatch(AuditableModelMixin, models.Model):
    """
    Inventory Batch Tracking (Task 9.2).
    Tracks specific manufactured lots with manufacture/expiration dates, procurement costs,
    and granular physical and reserved quantities for First-Expire, First-Out (FEFO) dispensing.
    """
    class Status(models.TextChoices):
        AVAILABLE = 'available', 'Available'
        RESERVED = 'reserved', 'Fully Reserved'
        QUARANTINED = 'quarantined', 'Quarantined / On Hold'
        EXPIRED = 'expired', 'Expired'
        DEPLETED = 'depleted', 'Depleted / Out of Stock'
        RECALLED = 'recalled', 'Recalled'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    batch_number = models.CharField(max_length=100, db_index=True, help_text="Manufacturer or lot identifier, e.g. LOT-2026-X99")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='batches')
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name='batches')
    storage_location = models.ForeignKey(
        StorageLocation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='batches',
        help_text="Specific storage bin or shelf holding this batch",
    )
    supplier = models.ForeignKey(
        Supplier,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='batches',
        help_text="Supplier from whom this lot was received",
    )
    manufacture_date = models.DateField(null=True, blank=True, help_text="Date of production / synthesis")
    expiration_date = models.DateField(db_index=True, help_text="Mandatory product shelf-life expiration date")
    received_at = models.DateTimeField(default=timezone.now, help_text="Timestamp when batch arrived at facility")

    purchase_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Unit procurement cost price paid to vendor",
    )
    selling_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Unit baseline billing/dispensing price charged to patient",
    )

    initial_quantity = models.PositiveIntegerField(
        help_text="Initial quantity received in this lot batch",
    )
    quantity = models.PositiveIntegerField(
        default=0,
        help_text="Current total physical stock in this batch on hand",
    )
    reserved_quantity = models.PositiveIntegerField(
        default=0,
        help_text="Quantity allocated to pending prescriptions or internal transfers",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.AVAILABLE)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Inventory Batch'
        verbose_name_plural = 'Inventory Batches'
        ordering = ['expiration_date', 'received_at']
        constraints = [
            models.UniqueConstraint(
                fields=['product', 'warehouse', 'batch_number'],
                name='unique_product_warehouse_batch_number',
            )
        ]

    def __str__(self):
        """Return product name, batch number and remaining available stock."""
        return f"{self.product.name} (Lot: {self.batch_number}) - Avail: {self.available_for_dispensing}/{self.quantity}"

    @property
    def is_expired(self):
        """
        Check whether this batch has reached or passed its expiration date.
        """
        # In-line comment: Compare expiration_date directly against current local calendar date
        return date.today() >= self.expiration_date

    @property
    def days_until_expiration(self):
        """
        Calculate signed integer days remaining before expiration.
        Negative values signify that the batch is already expired.
        """
        # In-line comment: Compute exact delta in days between expiration date and today
        return (self.expiration_date - date.today()).days

    def is_near_expiration(self, threshold_days=30):
        """
        Determine if the batch is approaching expiry within the specified threshold.
        """
        days_left = self.days_until_expiration
        return 0 <= days_left <= threshold_days

    @property
    def available_for_dispensing(self):
        """
        Calculate remaining stock available for new reservations or immediate dispensing.
        Batches that are expired, quarantined, recalled, or depleted return 0.
        """
        if self.status in [self.Status.EXPIRED, self.Status.QUARANTINED, self.Status.RECALLED, self.Status.DEPLETED]:
            return 0
        if self.is_expired:
            return 0
        # In-line comment: Safe subtraction ensuring available quantity never yields negative numbers
        return max(0, self.quantity - self.reserved_quantity)

    def clean(self):
        """
        Model-level validation for batch lifecycle and quantity constraints:
        1. Reserved quantity cannot exceed physical quantity on hand.
        2. Manufacture date cannot be after expiration date.
        3. Storage location must belong to the selected warehouse if specified.
        """
        # In-line comment: Verify that reserved stock is physically supported by current batch inventory
        if self.reserved_quantity > self.quantity:
            raise ValidationError({
                'reserved_quantity': f"Reserved quantity ({self.reserved_quantity}) cannot exceed on-hand quantity ({self.quantity})."
            })

        # In-line comment: Verify chronological consistency between manufacture and expiration dates
        if self.manufacture_date and self.expiration_date:
            if self.manufacture_date > self.expiration_date:
                raise ValidationError({
                    'manufacture_date': f"Manufacture date ({self.manufacture_date}) cannot be after expiration date ({self.expiration_date})."
                })

        # In-line comment: Ensure foreign key consistency between warehouse and storage location
        if self.storage_location and self.storage_location.warehouse_id != self.warehouse_id:
            raise ValidationError({
                'storage_location': f"Location '{self.storage_location.name}' belongs to a different warehouse."
            })

    def save(self, *args, **kwargs):
        """
        Save override to enforce automatic status state transitions:
        - If physical quantity reaches 0, mark as DEPLETED.
        - If past expiration date, mark as EXPIRED.
        - If available stock is 0 but reserved stock > 0, mark as RESERVED.
        - Otherwise, retain AVAILABLE unless manually QUARANTINED or RECALLED.
        """
        # In-line comment: Evaluate expiration condition before database commit
        if self.is_expired:
            if self.status != self.Status.RECALLED:
                self.status = self.Status.EXPIRED
        elif self.status in [self.Status.EXPIRED, self.Status.RECALLED, self.Status.QUARANTINED]:
            # Retain manually flagged terminal or hold statuses
            pass
        elif self.quantity == 0:
            self.status = self.Status.DEPLETED
        elif self.available_for_dispensing == 0 and self.reserved_quantity > 0:
            self.status = self.Status.RESERVED
        else:
            self.status = self.Status.AVAILABLE

        self.full_clean()
        super().save(*args, **kwargs)


class StockMovement(AuditableModelMixin, models.Model):
    """
    Immutable Stock Movement Ledger (Task 9.4).
    Every stock adjustment, receipt, transfer, dispensing, or disposal is recorded as an immutable
    audit entry. Quantity adjustments rely on this journal to preserve complete financial & physical traceability.
    """
    class MovementType(models.TextChoices):
        RECEIPT = 'receipt', 'Stock Receipt (Purchase / Initial Inflow)'
        TRANSFER = 'transfer', 'Internal Warehouse Transfer'
        ADJUSTMENT = 'adjustment', 'Stock Adjustment (Physical Audit / Count)'
        RESERVATION = 'reservation', 'Stock Reservation (Prescription / Order Hold)'
        RELEASE_RESERVATION = 'release_reservation', 'Stock Reservation Released'
        DISPENSING = 'dispensing', 'Patient Dispensing'
        RETURN = 'return', 'Stock Return (Patient / Vendor Return)'
        EXPIRATION = 'expiration', 'Expired Stock Disposal'
        DAMAGE = 'damage', 'Damaged or Spoilage Disposal'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    movement_type = models.CharField(max_length=25, choices=MovementType.choices, help_text="Categorization of stock action")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='stock_movements')
    batch = models.ForeignKey(InventoryBatch, on_delete=models.PROTECT, related_name='stock_movements')

    quantity = models.IntegerField(
        help_text="Signed quantity delta: positive for incoming inventory, negative for deductions or disposals",
    )
    quantity_before = models.PositiveIntegerField(
        help_text="Snapshot of physical batch quantity prior to this movement event",
    )
    quantity_after = models.PositiveIntegerField(
        help_text="Snapshot of physical batch quantity following this movement event",
    )

    # Warehouse routing
    source_warehouse = models.ForeignKey(
        Warehouse,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='outbound_movements',
        help_text="Origin warehouse for transfers or disposals",
    )
    source_location = models.ForeignKey(
        StorageLocation,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='outbound_movements',
        help_text="Origin shelf/bin location",
    )
    destination_warehouse = models.ForeignKey(
        Warehouse,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='inbound_movements',
        help_text="Destination warehouse for receipts or transfers",
    )
    destination_location = models.ForeignKey(
        StorageLocation,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='inbound_movements',
        help_text="Destination shelf/bin location",
    )

    reference_number = models.CharField(
        max_length=100,
        blank=True,
        db_index=True,
        help_text="Traceable external reference identifier (e.g. Purchase Order PO-102, Prescription RX-009, Transfer TR-501)",
    )
    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Unit monetary price associated with this stock change",
    )
    total_value = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Total financial valuation (abs(quantity) * unit_price)",
    )
    performed_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='stock_movements',
        help_text="Authenticated user/staff member who initiated this operation",
    )
    timestamp = models.DateTimeField(default=timezone.now, db_index=True, help_text="Exact ledger posting timestamp")
    notes = models.TextField(blank=True, help_text="Operational notes or clinical rationale for this transaction")

    class Meta:
        verbose_name = 'Stock Movement'
        verbose_name_plural = 'Stock Movements'
        ordering = ['-timestamp']

    def __str__(self):
        """Return human-readable summary of movement action."""
        sign = "+" if self.quantity > 0 else ""
        return f"[{self.get_movement_type_display()}] {self.product.name} ({sign}{self.quantity}) on {self.timestamp.strftime('%Y-%m-%d %H:%M')}"

    def clean(self):
        """
        Enforce strict ledger integrity:
        - Ledger records are immutable once persisted. Updates or deletions are forbidden.
        - quantity_after must equal quantity_before + quantity (for physical stock operations).
        """
        # In-line comment: Reject edits to existing rows to preserve append-only ledger immutability
        if self.pk:
            original = StockMovement.objects.filter(pk=self.pk).first()
            if original:
                raise ValidationError("Stock movement ledger entries are strictly immutable and cannot be updated.")

        # In-line comment: For reservations and release of reservations, physical quantity does not change
        if self.movement_type not in [self.MovementType.RESERVATION, self.MovementType.RELEASE_RESERVATION]:
            expected_after = self.quantity_before + self.quantity
            if expected_after != self.quantity_after:
                raise ValidationError({
                    'quantity_after': f"Arithmetic mismatch: quantity_before ({self.quantity_before}) + quantity ({self.quantity}) != quantity_after ({self.quantity_after})."
                })

    def save(self, *args, **kwargs):
        """
        Calculate total_value and enforce immutability before insertion.
        """
        if not self.total_value and self.unit_price:
            # In-line comment: Compute absolute total valuation of goods involved in this movement
            self.total_value = abs(self.quantity) * self.unit_price

        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """
        Block deletion of stock ledger entries to preserve regulatory audit compliance.
        """
        # In-line comment: Prevent deletion to safeguard the legal and financial ledger integrity
        raise ValidationError("Stock movement ledger entries are permanent and cannot be deleted.")


class TemperatureLog(AuditableModelMixin, models.Model):
    """
    Cold-Chain Temperature and Humidity Monitoring Log (Task 9.3 & 10.4).
    Captures periodic environmental sensor readings for cold-storage facilities,
    automatically flagging out-of-range deviations to protect sensitive pharmaceuticals.
    """
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.CASCADE, related_name='temperature_logs')
    storage_location = models.ForeignKey(
        StorageLocation,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='temperature_logs',
        help_text="Optional specific cold-storage compartment or refrigerator unit",
    )
    temperature = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        help_text="Observed ambient or compartment temperature in Celsius",
    )
    humidity = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Relative humidity percentage (0.00% to 100.00%)",
    )
    recorded_at = models.DateTimeField(default=timezone.now, db_index=True)
    recorded_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='temperature_logs',
        help_text="User or automated IoT telemetry device that captured this measurement",
    )
    is_out_of_range = models.BooleanField(
        default=False,
        help_text="Flag indicating temperature exceeded acceptable safety thresholds",
    )
    notes = models.TextField(blank=True, help_text="Observations, sensor calibration notes, or corrective actions taken")

    class Meta:
        verbose_name = 'Temperature Log'
        verbose_name_plural = 'Temperature Logs'
        ordering = ['-recorded_at']

    def __str__(self):
        """Return formatted string with temperature and target location."""
        loc = self.storage_location.name if self.storage_location else self.warehouse.name
        status = " [BREACH ALERT]" if self.is_out_of_range else ""
        return f"{loc}: {self.temperature}°C at {self.recorded_at.strftime('%Y-%m-%d %H:%M')}{status}"

    def check_out_of_range(self):
        """
        Evaluate recorded temperature against defined target range of storage location.
        Returns True if reading is outside allowable boundaries.
        """
        # In-line comment: Check location-specific boundaries first if available
        if self.storage_location and self.storage_location.is_temperature_controlled:
            min_temp = self.storage_location.target_min_temperature
            max_temp = self.storage_location.target_max_temperature
            if min_temp is not None and self.temperature < min_temp:
                return True
            if max_temp is not None and self.temperature > max_temp:
                return True
        return False

    def save(self, *args, **kwargs):
        """
        Auto-evaluate out-of-range flag before persisting.
        """
        # In-line comment: Trigger threshold analysis on save
        self.is_out_of_range = self.check_out_of_range()
        super().save(*args, **kwargs)
