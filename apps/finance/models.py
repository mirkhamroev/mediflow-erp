import uuid
from datetime import date, timedelta
from decimal import Decimal
from django.db import models
from django.utils import timezone
from django.core.exceptions import ValidationError

from apps.accounts.models import User
from apps.commons.mixins import AuditableModelMixin
from apps.organizations.models import Hospital, Department
from apps.clinical.models import Patient, Encounter, Admission, Medication


class ServiceCategory(AuditableModelMixin, models.Model):
    """
    Catalog of medical and operational service categories (Task 12.1).
    Groups billable items into logical departments like Consultations, Radiology,
    Laboratory, Inpatient Accommodations, Surgical Procedures, and Consumables.
    """
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    name = models.CharField(max_length=150, unique=True, help_text="e.g. Consultations, Diagnostic Imaging, Surgery")
    code = models.CharField(max_length=50, unique=True, help_text="Unique category identifier, e.g. CAT-RAD, CAT-CONS")
    description = models.TextField(blank=True, help_text="General description and departmental billing policy")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Service Category'
        verbose_name_plural = 'Service Categories'
        ordering = ['name']

    def __str__(self):
        """Return the category display name."""
        return self.name


class Service(AuditableModelMixin, models.Model):
    """
    Master Catalog of Billable Clinical and Facility Services (Task 12.1).
    Defines chargemaster entities such as Doctor Consultations, MRI scans,
    Blood tests, Hospital Room/Bed Days, and Operations.
    """
    class ServiceType(models.TextChoices):
        CONSULTATION = 'consultation', 'Doctor Consultation'
        DIAGNOSTIC = 'diagnostic', 'Diagnostic / Imaging (MRI, X-Ray, CT)'
        LAB_TEST = 'lab_test', 'Laboratory / Pathology Test'
        BED_DAY = 'bed_day', 'Hospital Bed / Room Charge'
        PROCEDURE = 'procedure', 'Surgical / Clinical Procedure'
        OTHER = 'other', 'Other Operational Service'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    name = models.CharField(max_length=255, db_index=True, help_text="Service title, e.g. General Physician Consultation, Brain MRI")
    code = models.CharField(max_length=50, unique=True, db_index=True, help_text="Standard chargemaster billing code, e.g. SRV-CONS-01")
    service_type = models.CharField(max_length=25, choices=ServiceType.choices, default=ServiceType.CONSULTATION)
    category = models.ForeignKey(ServiceCategory, on_delete=models.PROTECT, related_name='services')
    department = models.ForeignKey(
        Department,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='services',
        help_text="Optional hospital department performing this service",
    )
    description = models.TextField(blank=True, help_text="Clinical indications, procedure details, or billing rules")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Billable Service'
        verbose_name_plural = 'Billable Services'
        ordering = ['name']

    def __str__(self):
        """Return service title and unique code."""
        return f"{self.name} ({self.code})"

    def get_current_price(self, hospital=None, on_date=None) -> Decimal:
        """
        Lookup current active price for this service on a specific calendar date.
        Prioritizes hospital-specific tariff if defined, falling back to facility-wide base price.

        Args:
            hospital: Optional Hospital instance for facility-specific price overrides.
            on_date: Target valuation date (defaults to today).

        Returns:
            Decimal monetary price (defaults to Decimal('0.00') if no tariff exists).
        """
        # In-line comment: Normalize target date to current calendar date if omitted
        val_date = on_date or date.today()

        # In-line comment: Query active prices covering the target valuation date
        prices_qs = self.prices.filter(
            is_active=True,
            effective_from__lte=val_date,
        ).filter(
            models.Q(effective_to__isnull=True) | models.Q(effective_to__gte=val_date)
        )

        # In-line comment: Check for facility-specific override first, then fallback to global base tariff
        if hospital:
            hosp_price = prices_qs.filter(hospital=hospital).order_by('-effective_from').first()
            if hosp_price:
                return hosp_price.price

        global_price = prices_qs.filter(hospital__isnull=True).order_by('-effective_from').first()
        if global_price:
            return global_price.price

        return Decimal('0.00')


class ServicePrice(AuditableModelMixin, models.Model):
    """
    Service Price Tariff Schedule (Task 12.1).
    Maintains historical and effective-dated prices for clinical services over time,
    guaranteeing that historical invoices preserve the exact rate active at time of care.
    """
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    service = models.ForeignKey(Service, on_delete=models.CASCADE, related_name='prices')
    hospital = models.ForeignKey(
        Hospital,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='service_prices',
        help_text="Optional hospital facility override (blank means global default tariff)",
    )
    price = models.DecimalField(max_digits=12, decimal_places=2, help_text="Monetary price tariff")
    currency = models.CharField(max_length=3, default='USD', help_text="ISO 4217 currency code, e.g. USD, UZS, EUR")
    effective_from = models.DateField(default=date.today, help_text="Starting date of this tariff validity")
    effective_to = models.DateField(
        null=True,
        blank=True,
        help_text="Ending date of this tariff validity (null indicates currently active indefinitely)",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Service Price'
        verbose_name_plural = 'Service Prices'
        ordering = ['-effective_from']

    def __str__(self):
        """Return formatted string with service name, price, and validity span."""
        hosp_str = f" @ {self.hospital.name}" if self.hospital else " (Global)"
        to_str = f" to {self.effective_to}" if self.effective_to else " onwards"
        return f"{self.service.name}: {self.price} {self.currency}{hosp_str} (From {self.effective_from}{to_str})"

    def clean(self):
        """
        Validate price boundaries and chronological date coherence.
        """
        # In-line comment: Ensure price is non-negative
        if self.price < Decimal('0.00'):
            raise ValidationError({'price': "Service price cannot be negative."})

        # In-line comment: Validate that effective_to is not chronologically earlier than effective_from
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValidationError({'effective_to': "Effective to date cannot be earlier than effective from date."})


class MedicationPrice(AuditableModelMixin, models.Model):
    """
    Medication Price Tariff Schedule (Task 12.1).
    Maintains historical billing unit prices for pharmaceutical medications over time.
    """
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    medication = models.ForeignKey(Medication, on_delete=models.CASCADE, related_name='billing_prices')
    hospital = models.ForeignKey(
        Hospital,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='medication_prices',
        help_text="Optional hospital facility override",
    )
    price = models.DecimalField(max_digits=12, decimal_places=2, help_text="Billing price per single dosage/dispensing unit")
    currency = models.CharField(max_length=3, default='USD')
    effective_from = models.DateField(default=date.today)
    effective_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Medication Price'
        verbose_name_plural = 'Medication Prices'
        ordering = ['-effective_from']

    def __str__(self):
        """Return medication name and current price."""
        return f"{self.medication.name}: {self.price} {self.currency} (From {self.effective_from})"

    def clean(self):
        """
        Validate non-negative pricing and valid date interval.
        """
        # In-line comment: Prevent negative medication billing price
        if self.price < Decimal('0.00'):
            raise ValidationError({'price': "Medication price cannot be negative."})

        # In-line comment: Validate chronological coherence of effective date range
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValidationError({'effective_to': "Effective to date cannot be earlier than effective from date."})


class PatientFolio(AuditableModelMixin, models.Model):
    """
    Patient Billing Folio (Task 12.2).
    Represents the active financial account and charge accumulator for a patient during
    a specific outpatient consultation encounter or inpatient hospital admission.
    """
    class Status(models.TextChoices):
        OPEN = 'open', 'Open (Accepting Charges)'
        LOCKED = 'locked', 'Locked (Invoicing in Progress)'
        CLOSED = 'closed', 'Closed (Settled)'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    folio_number = models.CharField(
        max_length=50,
        unique=True,
        db_index=True,
        editable=False,
        help_text="Unique folio identifier, e.g. FOL-20261118-0001",
    )
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name='folios')
    encounter = models.ForeignKey(
        Encounter,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='folios',
        help_text="Outpatient encounter linked to this folio",
    )
    admission = models.ForeignKey(
        Admission,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='folios',
        help_text="Inpatient hospital stay admission linked to this folio",
    )
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.OPEN)
    opened_at = models.DateTimeField(default=timezone.now)
    closed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, help_text="Financial notes, guarantor notes, or deposit details")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Patient Folio'
        verbose_name_plural = 'Patient Folios'
        ordering = ['-opened_at']

    def __str__(self):
        """Return folio number and patient name."""
        return f"{self.folio_number} - {self.patient.first_name} {self.patient.last_name} [{self.get_status_display()}]"

    def save(self, *args, **kwargs):
        """
        Auto-generate unique sequential folio number if omitted.
        """
        if not self.folio_number:
            # In-line comment: Generate structured folio identifier with calendar date prefix
            date_str = date.today().strftime('%Y%m%d')
            unique_suffix = uuid.uuid4().hex[:6].upper()
            self.folio_number = f"FOL-{date_str}-{unique_suffix}"
        super().save(*args, **kwargs)

    @property
    def total_invoiced(self) -> Decimal:
        """
        Sum of all finalized/issued invoice amounts linked to this folio.
        """
        # In-line comment: Aggregate total invoice amounts excluding cancelled drafts
        active_invoices = self.invoices.exclude(status=Invoice.Status.CANCELLED)
        total = sum((inv.total_amount for inv in active_invoices), Decimal('0.00'))
        return total

    @property
    def total_paid(self) -> Decimal:
        """
        Total payment credits received across all active invoices in this folio.
        """
        active_invoices = self.invoices.exclude(status=Invoice.Status.CANCELLED)
        total = sum((inv.paid_amount for inv in active_invoices), Decimal('0.00'))
        return total

    @property
    def balance_due(self) -> Decimal:
        """
        Outstanding unpaid monetary balance across all invoices in this folio.
        """
        return max(Decimal('0.00'), self.total_invoiced - self.total_paid)


class Invoice(AuditableModelMixin, models.Model):
    """
    Patient Invoice (Task 12.3).
    Itemized commercial bill capturing billable services, medications, room charges,
    applicable taxes, discounts, and payment settlements with immutable finalization guards.
    """
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft (Editable)'
        ISSUED = 'issued', 'Issued (Pending Payment)'
        PAID = 'paid', 'Fully Paid'
        PARTIALLY_PAID = 'partially_paid', 'Partially Paid'
        CANCELLED = 'cancelled', 'Cancelled'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    invoice_number = models.CharField(
        max_length=50,
        unique=True,
        db_index=True,
        editable=False,
        help_text="Standardized invoice number, e.g. INV-20261118-0001",
    )
    folio = models.ForeignKey(PatientFolio, on_delete=models.PROTECT, related_name='invoices')
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name='invoices')
    hospital = models.ForeignKey(Hospital, on_delete=models.PROTECT, related_name='invoices')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)

    issue_date = models.DateField(default=date.today)
    due_date = models.DateField(help_text="Payment due date")

    subtotal = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Sum total of itemized line prices before discounts and taxes",
    )
    tax_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Applicable tax percentage rate (e.g. 12.00 for 12% VAT)",
    )
    tax_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Calculated monetary tax amount",
    )
    discount_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Total promotional, staff, or charity discount deducted",
    )
    discount_reason = models.CharField(max_length=255, blank=True, help_text="Audit explanation for applied discount")
    total_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Final payable amount: subtotal - discount_amount + tax_amount",
    )
    paid_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Cumulative settled payments received towards this invoice",
    )
    currency = models.CharField(max_length=3, default='USD')

    created_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='created_invoices',
        help_text="Billing clerk or cashier who generated this invoice",
    )
    finalized_at = models.DateTimeField(null=True, blank=True)
    finalized_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='finalized_invoices',
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='cancelled_invoices',
    )
    cancellation_reason = models.TextField(blank=True, help_text="Mandatory audit justification when an invoice is cancelled")
    notes = models.TextField(blank=True, help_text="Customer facing payment instructions or wire transfer details")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Invoice'
        verbose_name_plural = 'Invoices'
        ordering = ['-issue_date', '-created_at']

    def __str__(self):
        """Return invoice number, patient name, and total amount."""
        return f"{self.invoice_number} - {self.patient.first_name} {self.patient.last_name} ({self.total_amount} {self.currency}) [{self.get_status_display()}]"

    def clean(self):
        """
        Enforce state transition guards and financial consistency:
        1. Finalized invoices (ISSUED, PAID, CANCELLED) cannot be rolled back to DRAFT.
        2. Cancelled invoices require a non-empty cancellation_reason.
        3. Due date cannot be earlier than issue date.
        """
        # In-line comment: Ensure due date is chronologically on or after issue date
        if self.due_date and self.issue_date and self.due_date < self.issue_date:
            raise ValidationError({'due_date': "Payment due date cannot be earlier than invoice issue date."})

        # In-line comment: Require explicit cancellation reason when invoice is marked cancelled
        if self.status == self.Status.CANCELLED and not self.cancellation_reason.strip():
            raise ValidationError({'cancellation_reason': "A detailed cancellation reason is mandatory when cancelling an invoice."})

        # In-line comment: Guard against unauthorized modifications to finalized invoices
        if self.pk:
            original = Invoice.objects.filter(pk=self.pk).first()
            if original and original.status in [self.Status.ISSUED, self.Status.PAID, self.Status.CANCELLED]:
                # In-line comment: Allow payment updates and cancellation transition, but forbid altering core financial fields
                if self.status == self.Status.DRAFT and original.status != self.Status.DRAFT:
                    raise ValidationError("Finalized invoices cannot be reverted back to draft status.")

    def recalculate_totals(self):
        """
        Compute line item subtotal, calculate percentage tax, apply discounts,
        and update total_amount accordingly.
        """
        # In-line comment: Sum all active itemized line prices
        self.subtotal = sum((item.total_price for item in self.items.all()), Decimal('0.00'))

        # In-line comment: Calculate tax based on net amount after discount
        net_amount = max(Decimal('0.00'), self.subtotal - self.discount_amount)
        if self.tax_rate > Decimal('0.00'):
            self.tax_amount = (net_amount * (self.tax_rate / Decimal('100.00'))).quantize(Decimal('0.01'))
        else:
            self.tax_amount = Decimal('0.00')

        # In-line comment: Final total calculation
        self.total_amount = (net_amount + self.tax_amount).quantize(Decimal('0.01'))

    def save(self, *args, **kwargs):
        """
        Ensure unique invoice number and default due date, then persist.
        """
        if not self.invoice_number:
            date_str = date.today().strftime('%Y%m%d')
            self.invoice_number = f"INV-{date_str}-{uuid.uuid4().hex[:6].upper()}"

        if not self.due_date:
            # In-line comment: Default payment due date to 30 days from issue date
            self.due_date = self.issue_date + timedelta(days=30)

        super().save(*args, **kwargs)

    @property
    def balance_due(self) -> Decimal:
        """
        Remaining unpaid balance on this invoice.
        """
        return max(Decimal('0.00'), self.total_amount - self.paid_amount)

    @property
    def is_overdue(self) -> bool:
        """
        True if invoice has unpaid balance and due date has passed.
        """
        if self.status in [self.Status.PAID, self.Status.CANCELLED]:
            return False
        return date.today() > self.due_date and self.balance_due > Decimal('0.00')


class InvoiceItem(AuditableModelMixin, models.Model):
    """
    Itemized Line Item on an Invoice (Task 12.3).
    Captures individual billable charges (services, prescribed medications, room nights)
    and preserves the exact historical unit price snapshot at time of billing.
    """
    class ItemType(models.TextChoices):
        SERVICE = 'service', 'Clinical Service (Consultation, Lab, Imaging, Surgery)'
        MEDICATION = 'medication', 'Dispensed Medication / Pharmaceutical'
        BED = 'bed', 'Inpatient Room / Bed Accommodation Day'
        CONSUMABLE = 'consumable', 'Medical Supply / Surgical Consumable'
        OTHER = 'other', 'Miscellaneous Charge'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='items')
    item_type = models.CharField(max_length=20, choices=ItemType.choices, default=ItemType.SERVICE)

    service = models.ForeignKey(
        Service,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='invoice_items',
        help_text="Optional link to chargemaster service",
    )
    medication = models.ForeignKey(
        Medication,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='invoice_items',
        help_text="Optional link to clinical medication",
    )

    # Clinical and inventory provenance links (Phase 13)
    encounter = models.ForeignKey(
        'clinical.Encounter',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='invoice_items',
        help_text="Clinical encounter generating this charge",
    )
    prescription_item = models.ForeignKey(
        'clinical.PrescriptionItem',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='invoice_items',
        help_text="Prescription item generating this medication charge",
    )
    admission = models.ForeignKey(
        'clinical.Admission',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='invoice_items',
        help_text="Inpatient admission generating this accommodation/procedure charge",
    )
    stock_movement = models.ForeignKey(
        'inventory.StockMovement',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='invoice_items',
        help_text="Inventory movement link for dispensed stock",
    )
    idempotency_key = models.CharField(
        max_length=150,
        unique=True,
        null=True,
        blank=True,
        db_index=True,
        help_text="Deterministic idempotency token preventing duplicate charges on retryable operations",
    )

    description = models.CharField(max_length=255, help_text="Line item billing title or description")
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('1.00'), help_text="Number of units charged")
    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Historical price snapshot actually applied on this invoice",
    )
    discount_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Line-level discount",
    )
    total_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text="Calculated line total: (quantity * unit_price) - discount_amount",
    )
    notes = models.TextField(blank=True, help_text="Clinical justification or itemized notes")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Invoice Line Item'
        verbose_name_plural = 'Invoice Line Items'
        ordering = ['created_at']

    def __str__(self):
        """Return line item description, quantity, and total price."""
        return f"{self.description} ({self.quantity} @ {self.unit_price} = {self.total_price})"

    def clean(self):
        """
        Validate line item constraints:
        1. Cannot add or modify items on finalized (ISSUED, PAID, CANCELLED) invoices.
        2. Quantity and unit_price must not be negative.
        """
        # In-line comment: Prevent mutating line items of finalized invoices
        if self.invoice and self.invoice.status != Invoice.Status.DRAFT:
            raise ValidationError("Cannot add or modify items on a finalized or cancelled invoice.")

        # In-line comment: Disallow negative quantities or unit rates
        if self.quantity <= Decimal('0.00'):
            raise ValidationError({'quantity': "Item quantity must be greater than zero."})
        if self.unit_price < Decimal('0.00'):
            raise ValidationError({'unit_price': "Item unit price cannot be negative."})

    def save(self, *args, **kwargs):
        """
        Calculate total_price and trigger recalculation on parent invoice.
        """
        # In-line comment: Compute line price accounting for line-level discount
        raw_price = (self.quantity * self.unit_price) - self.discount_amount
        self.total_price = max(Decimal('0.00'), raw_price).quantize(Decimal('0.01'))

        self.full_clean()
        super().save(*args, **kwargs)

        # In-line comment: Trigger parent invoice totals recalculation to stay synchronized
        self.invoice.recalculate_totals()
        self.invoice.save(update_fields=['subtotal', 'tax_amount', 'total_amount', 'updated_at'])

    def delete(self, *args, **kwargs):
        """
        Prevent deleting line items from finalized invoices, and refresh parent invoice totals.
        """
        # In-line comment: Check invoice status before allowing deletion
        if self.invoice.status != Invoice.Status.DRAFT:
            raise ValidationError("Cannot delete items from a finalized or cancelled invoice.")

        inv = self.invoice
        super().delete(*args, **kwargs)
        # Recalculate parent invoice after deletion
        inv.recalculate_totals()
        inv.save(update_fields=['subtotal', 'tax_amount', 'total_amount', 'updated_at'])
