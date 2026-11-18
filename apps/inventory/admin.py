from django.contrib import admin
from .models import (
    ProductCategory,
    Manufacturer,
    Supplier,
    Product,
    Warehouse,
    StorageLocation,
    InventoryBatch,
    StockMovement,
    TemperatureLog,
)


@admin.register(ProductCategory)
class ProductCategoryAdmin(admin.ModelAdmin):
    """Admin configuration for Product Categories."""
    list_display = ('name', 'code', 'parent', 'is_active', 'created_at')
    list_filter = ('is_active', 'parent')
    search_fields = ('name', 'code', 'description')
    ordering = ('name',)


@admin.register(Manufacturer)
class ManufacturerAdmin(admin.ModelAdmin):
    """Admin configuration for Manufacturers."""
    list_display = ('name', 'code', 'country', 'contact_email', 'contact_phone', 'is_active')
    list_filter = ('is_active', 'country')
    search_fields = ('name', 'code', 'country')
    ordering = ('name',)


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    """Admin configuration for Suppliers/Distributors."""
    list_display = ('name', 'code', 'contact_person', 'email', 'phone', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('name', 'code', 'contact_person', 'tax_id')
    ordering = ('name',)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    """Admin configuration for Catalog Products."""
    list_display = (
        'name',
        'sku',
        'product_type',
        'category',
        'unit_of_measure',
        'requires_prescription',
        'is_temperature_sensitive',
        'reorder_level',
        'is_active',
    )
    list_filter = (
        'product_type',
        'category',
        'requires_prescription',
        'is_controlled_substance',
        'is_temperature_sensitive',
        'is_active',
        'hospital',
    )
    search_fields = ('name', 'sku', 'barcode', 'description')
    ordering = ('name',)


@admin.register(Warehouse)
class WarehouseAdmin(admin.ModelAdmin):
    """Admin configuration for Warehouses and Pharmacies."""
    list_display = ('name', 'code', 'warehouse_type', 'hospital', 'department', 'is_temperature_controlled', 'is_active')
    list_filter = ('warehouse_type', 'hospital', 'is_temperature_controlled', 'is_active')
    search_fields = ('name', 'code')
    ordering = ('hospital', 'name')


@admin.register(StorageLocation)
class StorageLocationAdmin(admin.ModelAdmin):
    """Admin configuration for Storage Locations."""
    list_display = ('code', 'name', 'warehouse', 'aisle', 'shelf', 'bin', 'is_temperature_controlled', 'is_active')
    list_filter = ('warehouse', 'is_temperature_controlled', 'is_active')
    search_fields = ('code', 'name', 'aisle', 'shelf', 'bin')
    ordering = ('warehouse', 'code')


@admin.register(InventoryBatch)
class InventoryBatchAdmin(admin.ModelAdmin):
    """Admin configuration for Inventory Batches."""
    list_display = (
        'batch_number',
        'product',
        'warehouse',
        'expiration_date',
        'quantity',
        'reserved_quantity',
        'purchase_price',
        'selling_price',
        'status',
    )
    list_filter = ('status', 'warehouse', 'expiration_date')
    search_fields = ('batch_number', 'product__name', 'product__sku')
    ordering = ('expiration_date', 'received_at')


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    """
    Admin configuration for the immutable Stock Movement Ledger.
    Records are strictly append-only and cannot be altered or removed from admin.
    """
    list_display = (
        'movement_type',
        'product',
        'batch',
        'quantity',
        'quantity_before',
        'quantity_after',
        'reference_number',
        'performed_by',
        'timestamp',
    )
    list_filter = ('movement_type', 'source_warehouse', 'destination_warehouse', 'timestamp')
    search_fields = ('reference_number', 'product__name', 'product__sku', 'batch__batch_number')
    ordering = ('-timestamp',)

    def has_add_permission(self, request):
        """Disallow direct manual insertion without domain service validation."""
        return False

    def has_delete_permission(self, request, obj=None):
        """Protect ledger immutability against deletion."""
        return False

    def has_change_permission(self, request, obj=None):
        """Protect ledger immutability against modification."""
        return False


@admin.register(TemperatureLog)
class TemperatureLogAdmin(admin.ModelAdmin):
    """Admin configuration for Cold-Chain Temperature Logs."""
    list_display = (
        'warehouse',
        'storage_location',
        'temperature',
        'humidity',
        'is_out_of_range',
        'recorded_at',
        'recorded_by',
    )
    list_filter = ('is_out_of_range', 'warehouse', 'recorded_at')
    search_fields = ('warehouse__name', 'storage_location__name', 'notes')
    ordering = ('-recorded_at',)
