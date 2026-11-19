from django.contrib import admin
from .models import (
    ServiceCategory,
    Service,
    ServicePrice,
    MedicationPrice,
    PatientFolio,
    Invoice,
    InvoiceItem,
)


@admin.register(ServiceCategory)
class ServiceCategoryAdmin(admin.ModelAdmin):
    """Admin configuration for Medical Service Categories."""
    list_display = ('name', 'code', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('name', 'code', 'description')
    ordering = ('name',)


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    """Admin configuration for Billable Chargemaster Services."""
    list_display = ('name', 'code', 'service_type', 'category', 'department', 'is_active')
    list_filter = ('service_type', 'category', 'is_active')
    search_fields = ('name', 'code', 'description')
    ordering = ('name',)


@admin.register(ServicePrice)
class ServicePriceAdmin(admin.ModelAdmin):
    """Admin configuration for Service Price Tariffs."""
    list_display = ('service', 'hospital', 'price', 'currency', 'effective_from', 'effective_to', 'is_active')
    list_filter = ('is_active', 'currency', 'hospital')
    search_fields = ('service__name', 'service__code', 'hospital__name')
    ordering = ('-effective_from',)


@admin.register(MedicationPrice)
class MedicationPriceAdmin(admin.ModelAdmin):
    """Admin configuration for Medication Price Tariffs."""
    list_display = ('medication', 'hospital', 'price', 'currency', 'effective_from', 'effective_to', 'is_active')
    list_filter = ('is_active', 'currency', 'hospital')
    search_fields = ('medication__name', 'medication__generic_name', 'hospital__name')
    ordering = ('-effective_from',)


class InvoiceItemInline(admin.TabularInline):
    """Inline view for line items within an invoice."""
    model = InvoiceItem
    extra = 0
    fields = ('item_type', 'description', 'quantity', 'unit_price', 'discount_amount', 'total_price')
    readonly_fields = ('total_price',)


@admin.register(PatientFolio)
class PatientFolioAdmin(admin.ModelAdmin):
    """Admin configuration for Patient Billing Folios."""
    list_display = ('folio_number', 'patient', 'status', 'opened_at', 'closed_at')
    list_filter = ('status', 'opened_at')
    search_fields = ('folio_number', 'patient__first_name', 'patient__last_name')
    ordering = ('-opened_at',)


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    """Admin configuration for Patient Invoices."""
    list_display = (
        'invoice_number',
        'patient',
        'hospital',
        'status',
        'issue_date',
        'due_date',
        'subtotal',
        'tax_amount',
        'discount_amount',
        'total_amount',
        'paid_amount',
    )
    list_filter = ('status', 'hospital', 'issue_date')
    search_fields = ('invoice_number', 'patient__first_name', 'patient__last_name')
    ordering = ('-issue_date', '-created_at')
    inlines = [InvoiceItemInline]
    readonly_fields = ('invoice_number', 'created_at', 'updated_at', 'finalized_at', 'cancelled_at')


@admin.register(InvoiceItem)
class InvoiceItemAdmin(admin.ModelAdmin):
    """Admin configuration for Individual Line Items."""
    list_display = ('invoice', 'item_type', 'description', 'quantity', 'unit_price', 'total_price', 'idempotency_key')
    list_filter = ('item_type',)
    search_fields = ('description', 'invoice__invoice_number', 'idempotency_key')
    ordering = ('-created_at',)
    readonly_fields = ('idempotency_key',)
