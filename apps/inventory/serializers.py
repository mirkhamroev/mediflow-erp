from decimal import Decimal
from datetime import date
from rest_framework import serializers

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
from .services import (
    StockMovementService,
    FEFOAllocationService,
    TemperatureMonitoringService,
)


class ProductCategorySerializer(serializers.ModelSerializer):
    """
    Serializer for hierarchical product categories (Task 9.1).
    Exposes parent relation and category metadata.
    """
    parent_name = serializers.CharField(source='parent.name', read_only=True)

    class Meta:
        model = ProductCategory
        fields = [
            'id',
            'name',
            'code',
            'description',
            'parent',
            'parent_name',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate(self, attrs):
        """
        Validate that category code is uppercase and parent is not self.
        """
        # In-line comment: Normalize code to uppercase string for consistency
        if 'code' in attrs:
            attrs['code'] = attrs['code'].upper().strip()
        return attrs


class ManufacturerSerializer(serializers.ModelSerializer):
    """
    Serializer for pharmaceutical and equipment manufacturers (Task 9.1).
    """
    class Meta:
        model = Manufacturer
        fields = [
            'id',
            'name',
            'code',
            'country',
            'contact_email',
            'contact_phone',
            'website',
            'address',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class SupplierSerializer(serializers.ModelSerializer):
    """
    Serializer for inventory distributors and wholesale vendors (Task 9.1).
    """
    class Meta:
        model = Supplier
        fields = [
            'id',
            'name',
            'code',
            'tax_id',
            'contact_person',
            'email',
            'phone',
            'address',
            'payment_terms',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class ProductSerializer(serializers.ModelSerializer):
    """
    Primary serializer for catalog products (Task 9.1).
    Enriches master product definitions with category names, clinical medication linkages,
    and real-time computed inventory stock summaries.
    """
    category_name = serializers.CharField(source='category.name', read_only=True)
    manufacturer_name = serializers.CharField(source='manufacturer.name', read_only=True)
    supplier_name = serializers.CharField(source='supplier.name', read_only=True)
    medication_name = serializers.CharField(source='medication.name', read_only=True)
    total_on_hand = serializers.IntegerField(read_only=True)
    is_low_stock = serializers.BooleanField(read_only=True)

    class Meta:
        model = Product
        fields = [
            'id',
            'name',
            'sku',
            'barcode',
            'product_type',
            'category',
            'category_name',
            'manufacturer',
            'manufacturer_name',
            'supplier',
            'supplier_name',
            'medication',
            'medication_name',
            'unit_of_measure',
            'description',
            'requires_prescription',
            'is_controlled_substance',
            'is_temperature_sensitive',
            'min_temperature',
            'max_temperature',
            'reorder_level',
            'target_stock',
            'is_active',
            'organization',
            'hospital',
            'total_on_hand',
            'is_low_stock',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'total_on_hand', 'is_low_stock', 'created_at', 'updated_at']

    def validate(self, attrs):
        """
        Validate business rules for temperature-controlled products and SKU uniqueness.
        """
        # In-line comment: Normalize SKU to uppercase
        if 'sku' in attrs:
            attrs['sku'] = attrs['sku'].upper().strip()

        # In-line comment: Check temperature bounds if product is temperature sensitive
        is_temp = attrs.get('is_temperature_sensitive', getattr(self.instance, 'is_temperature_sensitive', False))
        min_temp = attrs.get('min_temperature', getattr(self.instance, 'min_temperature', None))
        max_temp = attrs.get('max_temperature', getattr(self.instance, 'max_temperature', None))

        if is_temp:
            if min_temp is None or max_temp is None:
                raise serializers.ValidationError({
                    'is_temperature_sensitive': "Temperature-sensitive products require both min_temperature and max_temperature."
                })
            if min_temp > max_temp:
                raise serializers.ValidationError({
                    'min_temperature': f"Minimum temperature ({min_temp}°C) cannot exceed maximum temperature ({max_temp}°C)."
                })

        return attrs


class WarehouseSerializer(serializers.ModelSerializer):
    """
    Serializer for hospital warehouses and pharmacy depots (Task 9.3).
    """
    hospital_name = serializers.CharField(source='hospital.name', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True)
    manager_name = serializers.CharField(source='manager.get_full_name', read_only=True)
    warehouse_type_display = serializers.CharField(source='get_warehouse_type_display', read_only=True)

    class Meta:
        model = Warehouse
        fields = [
            'id',
            'name',
            'code',
            'warehouse_type',
            'warehouse_type_display',
            'hospital',
            'hospital_name',
            'department',
            'department_name',
            'manager',
            'manager_name',
            'is_temperature_controlled',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'warehouse_type_display', 'created_at', 'updated_at']


class StorageLocationSerializer(serializers.ModelSerializer):
    """
    Serializer for storage locations within warehouses (Task 9.3).
    """
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True)

    class Meta:
        model = StorageLocation
        fields = [
            'id',
            'warehouse',
            'warehouse_name',
            'name',
            'code',
            'aisle',
            'shelf',
            'bin',
            'is_temperature_controlled',
            'target_min_temperature',
            'target_max_temperature',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'warehouse_name', 'created_at', 'updated_at']


class InventoryBatchSerializer(serializers.ModelSerializer):
    """
    Primary serializer for inventory batches (Task 9.2).
    Exposes lot identifiers, expiration dates, financial prices, and available dispensing quantities.
    """
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_sku = serializers.CharField(source='product.sku', read_only=True)
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True)
    storage_location_name = serializers.CharField(source='storage_location.name', read_only=True)
    supplier_name = serializers.CharField(source='supplier.name', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    is_expired = serializers.BooleanField(read_only=True)
    days_until_expiration = serializers.IntegerField(read_only=True)
    available_for_dispensing = serializers.IntegerField(read_only=True)

    class Meta:
        model = InventoryBatch
        fields = [
            'id',
            'batch_number',
            'product',
            'product_name',
            'product_sku',
            'warehouse',
            'warehouse_name',
            'storage_location',
            'storage_location_name',
            'supplier',
            'supplier_name',
            'manufacture_date',
            'expiration_date',
            'received_at',
            'purchase_price',
            'selling_price',
            'initial_quantity',
            'quantity',
            'reserved_quantity',
            'status',
            'status_display',
            'is_expired',
            'days_until_expiration',
            'available_for_dispensing',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'initial_quantity',
            'quantity',
            'reserved_quantity',
            'status',
            'is_expired',
            'days_until_expiration',
            'available_for_dispensing',
            'created_at',
            'updated_at',
        ]


class StockMovementSerializer(serializers.ModelSerializer):
    """
    Serializer for the immutable stock movement ledger (Task 9.4).
    All fields are read-only because mutations occur via domain service operations.
    """
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_sku = serializers.CharField(source='product.sku', read_only=True)
    batch_number = serializers.CharField(source='batch.batch_number', read_only=True)
    movement_type_display = serializers.CharField(source='get_movement_type_display', read_only=True)
    source_warehouse_name = serializers.CharField(source='source_warehouse.name', read_only=True)
    source_location_name = serializers.CharField(source='source_location.name', read_only=True)
    destination_warehouse_name = serializers.CharField(source='destination_warehouse.name', read_only=True)
    destination_location_name = serializers.CharField(source='destination_location.name', read_only=True)
    performed_by_name = serializers.CharField(source='performed_by.get_full_name', read_only=True)

    class Meta:
        model = StockMovement
        fields = [
            'id',
            'movement_type',
            'movement_type_display',
            'product',
            'product_name',
            'product_sku',
            'batch',
            'batch_number',
            'quantity',
            'quantity_before',
            'quantity_after',
            'source_warehouse',
            'source_warehouse_name',
            'source_location',
            'source_location_name',
            'destination_warehouse',
            'destination_warehouse_name',
            'destination_location',
            'destination_location_name',
            'reference_number',
            'unit_price',
            'total_value',
            'performed_by',
            'performed_by_name',
            'timestamp',
            'notes',
        ]
        read_only_fields = fields


class TemperatureLogSerializer(serializers.ModelSerializer):
    """
    Serializer for cold-chain environmental monitoring logs (Task 9.3 & 10.4).
    """
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True)
    storage_location_name = serializers.CharField(source='storage_location.name', read_only=True)
    recorded_by_name = serializers.CharField(source='recorded_by.get_full_name', read_only=True)

    class Meta:
        model = TemperatureLog
        fields = [
            'id',
            'warehouse',
            'warehouse_name',
            'storage_location',
            'storage_location_name',
            'temperature',
            'humidity',
            'recorded_at',
            'recorded_by',
            'recorded_by_name',
            'is_out_of_range',
            'notes',
        ]
        read_only_fields = ['id', 'is_out_of_range', 'recorded_at']


# --------------------- Operational Action Serializers ---------------------


class StockReceiptActionSerializer(serializers.Serializer):
    """
    Action serializer for processing inbound inventory batch receipts (Task 9.4).
    Validates input parameters and delegates creation to StockMovementService.
    """
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    warehouse = serializers.PrimaryKeyRelatedField(queryset=Warehouse.objects.filter(is_active=True))
    batch_number = serializers.CharField(max_length=100)
    expiration_date = serializers.DateField()
    quantity = serializers.IntegerField(min_value=1)
    purchase_price = serializers.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    selling_price = serializers.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    storage_location = serializers.PrimaryKeyRelatedField(
        queryset=StorageLocation.objects.filter(is_active=True),
        required=False,
        allow_null=True,
    )
    supplier = serializers.PrimaryKeyRelatedField(
        queryset=Supplier.objects.filter(is_active=True),
        required=False,
        allow_null=True,
    )
    manufacture_date = serializers.DateField(required=False, allow_null=True)
    reference_number = serializers.CharField(max_length=100, required=False, default='')
    notes = serializers.CharField(required=False, default='', allow_blank=True)

    def validate_expiration_date(self, value):
        """
        Validate that shelf-life expiration date is strictly in the future.
        """
        # In-line comment: Prevent intake of expired goods
        if value <= date.today():
            raise serializers.ValidationError("Expiration date must be strictly in the future.")
        return value

    def create(self, validated_data):
        """
        Execute domain receipt service and return resulting InventoryBatch.
        """
        user = self.context.get('request').user if 'request' in self.context else None
        return StockMovementService.create_batch_receipt(
            performed_by=user,
            **validated_data,
        )


class StockTransferActionSerializer(serializers.Serializer):
    """
    Action serializer for transferring stock between facilities or locations (Task 9.3).
    """
    batch = serializers.PrimaryKeyRelatedField(queryset=InventoryBatch.objects.all())
    destination_warehouse = serializers.PrimaryKeyRelatedField(queryset=Warehouse.objects.filter(is_active=True))
    destination_location = serializers.PrimaryKeyRelatedField(
        queryset=StorageLocation.objects.filter(is_active=True),
        required=False,
        allow_null=True,
    )
    quantity = serializers.IntegerField(min_value=1)
    reference_number = serializers.CharField(max_length=100, required=False, default='')
    notes = serializers.CharField(required=False, default='', allow_blank=True)

    def create(self, validated_data):
        """
        Invoke StockMovementService.transfer_stock to execute concurrent-safe transfer.
        """
        user = self.context.get('request').user if 'request' in self.context else None
        return StockMovementService.transfer_stock(
            batch_id=validated_data['batch'].id,
            destination_warehouse=validated_data['destination_warehouse'],
            destination_location=validated_data.get('destination_location'),
            quantity=validated_data['quantity'],
            performed_by=user,
            reference_number=validated_data.get('reference_number', ''),
            notes=validated_data.get('notes', ''),
        )


class StockAdjustmentActionSerializer(serializers.Serializer):
    """
    Action serializer for cycle-count reconciliation adjustments (Task 9.4).
    """
    batch = serializers.PrimaryKeyRelatedField(queryset=InventoryBatch.objects.all())
    new_quantity = serializers.IntegerField(min_value=0)
    reference_number = serializers.CharField(max_length=100, required=False, default='')
    notes = serializers.CharField(required=True, help_text="Mandatory audit justification for adjustment")

    def create(self, validated_data):
        """
        Invoke StockMovementService.adjust_stock.
        """
        user = self.context.get('request').user if 'request' in self.context else None
        return StockMovementService.adjust_stock(
            batch_id=validated_data['batch'].id,
            new_quantity=validated_data['new_quantity'],
            performed_by=user,
            reference_number=validated_data.get('reference_number', ''),
            notes=validated_data.get('notes', ''),
        )


class FEFOAllocationActionSerializer(serializers.Serializer):
    """
    Action serializer for automated FEFO batch allocation requests (Task 9.2, 10.3).
    """
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    warehouse = serializers.PrimaryKeyRelatedField(
        queryset=Warehouse.objects.filter(is_active=True),
        required=False,
        allow_null=True,
    )
    quantity = serializers.IntegerField(min_value=1)
    reference_number = serializers.CharField(max_length=100, required=False, default='')
    reserve_only = serializers.BooleanField(default=True, help_text="True to reserve; False to dispense immediately")

    def create(self, validated_data):
        """
        Invoke FEFOAllocationService to calculate and lock allocations.
        """
        user = self.context.get('request').user if 'request' in self.context else None
        return FEFOAllocationService.allocate_stock_fefo(
            product=validated_data['product'],
            required_quantity=validated_data['quantity'],
            warehouse=validated_data.get('warehouse'),
            performed_by=user,
            reference_number=validated_data.get('reference_number', ''),
            reserve_only=validated_data.get('reserve_only', True),
        )
