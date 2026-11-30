from datetime import date, timedelta
from django.db import transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend

from apps.commons.mixins import AuditRetrieveMixin
from apps.commons.permissions import (
    IsAdminOrReadOnly,
    IsPharmacist,
    IsStaff,
    IsHospitalAdmin,
)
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
from .serializers import (
    ProductCategorySerializer,
    ManufacturerSerializer,
    SupplierSerializer,
    ProductSerializer,
    WarehouseSerializer,
    StorageLocationSerializer,
    InventoryBatchSerializer,
    StockMovementSerializer,
    TemperatureLogSerializer,
    StockReceiptActionSerializer,
    StockTransferActionSerializer,
    StockAdjustmentActionSerializer,
    FEFOAllocationActionSerializer,
)
from .services import (
    StockMovementService,
    FEFOAllocationService,
    TemperatureMonitoringService,
)


class BaseInventoryViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Base viewset for inventory operations, enforcing authentication,
    audit retrieve logging, and standard filtering/ordering backends.
    """
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]


class ProductCategoryViewSet(BaseInventoryViewSet):
    """
    CRUD ViewSet for hierarchical product categories (Task 9.1).
    Allows pharmacists and hospital administrators to manage categorization.
    """
    queryset = ProductCategory.objects.all()
    serializer_class = ProductCategorySerializer
    filterset_fields = ['is_active', 'parent']
    search_fields = ['name', 'code', 'description']
    ordering_fields = ['name', 'created_at']
    ordering = ['name']


class ManufacturerViewSet(BaseInventoryViewSet):
    """
    CRUD ViewSet for pharmaceutical and equipment manufacturers (Task 9.1).
    """
    queryset = Manufacturer.objects.all()
    serializer_class = ManufacturerSerializer
    filterset_fields = ['is_active', 'country']
    search_fields = ['name', 'code', 'country']
    ordering_fields = ['name', 'created_at']
    ordering = ['name']


class SupplierViewSet(BaseInventoryViewSet):
    """
    CRUD ViewSet for wholesale vendors and distributors (Task 9.1).
    """
    queryset = Supplier.objects.all()
    serializer_class = SupplierSerializer
    filterset_fields = ['is_active']
    search_fields = ['name', 'code', 'contact_person', 'tax_id']
    ordering_fields = ['name', 'created_at']
    ordering = ['name']


class ProductViewSet(BaseInventoryViewSet):
    """
    Master Product Catalog ViewSet (Task 9.1).
    Exposes stock levels, clinical medication links, and low-stock replenishment filters.
    """
    queryset = Product.objects.select_related(
        'category',
        'manufacturer',
        'supplier',
        'medication',
        'hospital',
    ).prefetch_related('batches').all()
    serializer_class = ProductSerializer
    filterset_fields = [
        'product_type',
        'category',
        'manufacturer',
        'supplier',
        'requires_prescription',
        'is_controlled_substance',
        'is_temperature_sensitive',
        'is_active',
        'hospital',
    ]
    search_fields = ['name', 'sku', 'barcode', 'description']
    ordering_fields = ['name', 'sku', 'created_at']
    ordering = ['name']

    @action(detail=True, methods=['get'])
    def batches(self, request, pk=None):
        """
        List all active and available inventory batches for this specific product.
        """
        product = self.get_object()
        # In-line comment: Retrieve available batches ordered by expiration date (FEFO)
        batches = product.batches.select_related('warehouse', 'storage_location').order_by('expiration_date')
        serializer = InventoryBatchSerializer(batches, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'])
    def stock_summary(self, request, pk=None):
        """
        Compute an aggregated stock summary across all hospital warehouses for this product.
        """
        product = self.get_object()
        today = date.today()

        # In-line comment: Compute aggregated numbers across valid batches
        active_batches = product.batches.filter(
            status=InventoryBatch.Status.AVAILABLE,
            expiration_date__gt=today,
        )
        total_physical = sum(b.quantity for b in active_batches)
        total_reserved = sum(b.reserved_quantity for b in active_batches)
        total_available = sum(b.available_for_dispensing for b in active_batches)

        # In-line comment: Group available quantities by warehouse facility
        warehouse_breakdown = {}
        for b in active_batches:
            w_name = b.warehouse.name
            warehouse_breakdown[w_name] = warehouse_breakdown.get(w_name, 0) + b.available_for_dispensing

        return Response({
            'product_id': product.id,
            'product_name': product.name,
            'sku': product.sku,
            'total_physical_quantity': total_physical,
            'total_reserved_quantity': total_reserved,
            'total_available_quantity': total_available,
            'reorder_level': product.reorder_level,
            'is_low_stock': total_available <= product.reorder_level,
            'warehouses': warehouse_breakdown,
        }, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'])
    def low_stock(self, request):
        """
        Filter products currently at or below their configured safety reorder threshold.
        """
        products = self.get_queryset().filter(is_active=True)
        # In-line comment: Evaluate is_low_stock property for each active catalog product
        low_stock_products = [p for p in products if p.is_low_stock]
        serializer = self.get_serializer(low_stock_products, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class WarehouseViewSet(BaseInventoryViewSet):
    """
    CRUD ViewSet for hospital storage depots and pharmacies (Task 9.3).
    """
    queryset = Warehouse.objects.select_related('hospital', 'department', 'manager').all()
    serializer_class = WarehouseSerializer
    filterset_fields = ['warehouse_type', 'hospital', 'department', 'is_temperature_controlled', 'is_active']
    search_fields = ['name', 'code']
    ordering_fields = ['name', 'code', 'created_at']
    ordering = ['name']

    @action(detail=True, methods=['get'])
    def inventory(self, request, pk=None):
        """
        List all inventory batches currently stocked in this specific warehouse.
        """
        warehouse = self.get_object()
        # In-line comment: Query active batches present in this facility
        batches = warehouse.batches.select_related('product', 'storage_location').filter(
            quantity__gt=0,
        ).order_by('expiration_date')
        serializer = InventoryBatchSerializer(batches, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class StorageLocationViewSet(BaseInventoryViewSet):
    """
    CRUD ViewSet for shelf, bin, and climate compartment locations (Task 9.3).
    """
    queryset = StorageLocation.objects.select_related('warehouse').all()
    serializer_class = StorageLocationSerializer
    filterset_fields = ['warehouse', 'is_temperature_controlled', 'is_active']
    search_fields = ['name', 'code', 'aisle', 'shelf', 'bin']
    ordering_fields = ['code', 'name']
    ordering = ['code']


class InventoryBatchViewSet(BaseInventoryViewSet):
    """
    ViewSet for inventory lot batches (Task 9.2).
    Includes FEFO queries, expiration filtering, and formal disposal actions.
    """
    queryset = InventoryBatch.objects.select_related(
        'product',
        'warehouse',
        'storage_location',
        'supplier',
    ).all()
    serializer_class = InventoryBatchSerializer
    filterset_fields = ['product', 'warehouse', 'status', 'expiration_date']
    search_fields = ['batch_number', 'product__name', 'product__sku']
    ordering_fields = ['expiration_date', 'received_at', 'quantity']
    ordering = ['expiration_date', 'received_at']

    @action(detail=False, methods=['get'])
    def fefo(self, request):
        """
        List batches sorted strictly according to First-Expire, First-Out (FEFO) rules.
        """
        product_id = request.query_params.get('product')
        warehouse_id = request.query_params.get('warehouse')

        if not product_id:
            return Response(
                {'error': "Query parameter 'product' is required for FEFO batch sequencing."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        product = Product.objects.filter(pk=product_id).first()
        if not product:
            return Response({'error': "Product not found."}, status=status.HTTP_404_NOT_FOUND)

        warehouse = Warehouse.objects.filter(pk=warehouse_id).first() if warehouse_id else None

        # In-line comment: Delegate to FEFOAllocationService to obtain prioritized candidate batches
        batches = FEFOAllocationService.get_eligible_batches(product=product, warehouse=warehouse)
        serializer = self.get_serializer(batches, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'])
    def expired(self, request):
        """
        List all batches that have passed their shelf-life expiration date.
        """
        today = date.today()
        # In-line comment: Filter batches where expiration date is on or before today
        expired_batches = self.get_queryset().filter(expiration_date__lte=today)
        serializer = self.get_serializer(expired_batches, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'])
    def near_expiration(self, request):
        """
        List batches approaching expiry within a window (default: 30 days).
        """
        try:
            days = int(request.query_params.get('days', 30))
        except ValueError:
            days = 30

        today = date.today()
        horizon = today + timedelta(days=days)

        # In-line comment: Filter batches expiring between tomorrow and horizon threshold
        near_batches = self.get_queryset().filter(
            expiration_date__gt=today,
            expiration_date__lte=horizon,
            quantity__gt=0,
            status=InventoryBatch.Status.AVAILABLE,
        )
        serializer = self.get_serializer(near_batches, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'])
    def write_off_expiration(self, request, pk=None):
        """
        Formally dispose of an expired batch, deducting remaining inventory and recording EXPIRATION in the ledger.
        """
        batch = self.get_object()
        notes = request.data.get('notes', 'Routine expiration write-off and medical waste disposal')
        ref = request.data.get('reference_number', '')

        try:
            # In-line comment: Invoke domain service to record disposal in the stock ledger
            updated_batch = StockMovementService.record_expiration(
                batch_id=batch.id,
                performed_by=request.user,
                reference_number=ref,
                notes=notes,
            )
            serializer = self.get_serializer(updated_batch)
            return Response(serializer.data, status=status.HTTP_200_OK)
        except DjangoValidationError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


class StockMovementViewSet(AuditRetrieveMixin, viewsets.ReadOnlyModelViewSet):
    """
    Immutable Stock Movement Ledger ViewSet (Task 9.4).
    Standard endpoints (list/retrieve) are strictly read-only to preserve audit integrity.
    Operational actions (receipt, transfer, adjust, allocate_fefo) are exposed as custom POST endpoints.
    """
    queryset = StockMovement.objects.select_related(
        'product',
        'batch',
        'source_warehouse',
        'source_location',
        'destination_warehouse',
        'destination_location',
        'performed_by',
    ).all()
    serializer_class = StockMovementSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = [
        'movement_type',
        'product',
        'batch',
        'source_warehouse',
        'destination_warehouse',
        'reference_number',
    ]
    search_fields = ['reference_number', 'product__name', 'product__sku', 'batch__batch_number', 'notes']
    ordering_fields = ['timestamp', 'quantity', 'total_value']
    ordering = ['-timestamp']

    @action(detail=False, methods=['post'])
    def receipt(self, request):
        """
        Record receipt of a new inventory batch from a supplier (Task 9.4).
        """
        serializer = StockReceiptActionSerializer(data=request.data, context={'request': request})
        # In-line comment: Trigger validation; returns 400 on bad parameters
        serializer.is_valid(raise_exception=True)

        try:
            batch = serializer.save()
            return Response(
                InventoryBatchSerializer(batch).data,
                status=status.HTTP_201_CREATED,
            )
        except DjangoValidationError as e:
            # In-line comment: Surface domain service validation errors cleanly
            return Response({'error': e.messages if hasattr(e, 'messages') else str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'])
    def transfer(self, request):
        """
        Transfer stock between warehouses or locations with concurrency locking (Task 9.3).
        """
        serializer = StockTransferActionSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        try:
            dest_batch = serializer.save()
            return Response(
                InventoryBatchSerializer(dest_batch).data,
                status=status.HTTP_200_OK,
            )
        except DjangoValidationError as e:
            return Response({'error': e.messages if hasattr(e, 'messages') else str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'])
    def adjust(self, request):
        """
        Perform inventory cycle count adjustment with audit justification (Task 9.4).
        """
        serializer = StockAdjustmentActionSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        try:
            batch = serializer.save()
            return Response(
                InventoryBatchSerializer(batch).data,
                status=status.HTTP_200_OK,
            )
        except DjangoValidationError as e:
            return Response({'error': e.messages if hasattr(e, 'messages') else str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'])
    def allocate_fefo(self, request):
        """
        Automated multi-batch FEFO stock allocation endpoint (Task 9.2, 10.3).
        """
        serializer = FEFOAllocationActionSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        try:
            allocations = serializer.save()
            # In-line comment: Serialize result containing batch allocations
            response_data = [
                {
                    'batch_id': str(item['batch'].id),
                    'batch_number': item['batch_number'],
                    'expiration_date': str(item['expiration_date']),
                    'allocated_quantity': item['quantity'],
                }
                for item in allocations
            ]
            return Response({'allocations': response_data}, status=status.HTTP_200_OK)
        except DjangoValidationError as e:
            return Response({'error': e.messages if hasattr(e, 'messages') else str(e)}, status=status.HTTP_400_BAD_REQUEST)


class TemperatureLogViewSet(BaseInventoryViewSet):
    """
    ViewSet for environmental temperature telemetry and cold-chain compliance (Task 9.3 & 10.4).
    """
    queryset = TemperatureLog.objects.select_related('warehouse', 'storage_location', 'recorded_by').all()
    serializer_class = TemperatureLogSerializer
    filterset_fields = ['warehouse', 'storage_location', 'is_out_of_range']
    search_fields = ['warehouse__name', 'storage_location__name', 'notes']
    ordering_fields = ['recorded_at', 'temperature']
    ordering = ['-recorded_at']

    def perform_create(self, serializer):
        """
        Inject authenticated user as recorder if not explicitly supplied.
        """
        # In-line comment: Default recorded_by to currently authenticated user
        serializer.save(recorded_by=self.request.user)

    @action(detail=True, methods=['get'])
    def affected_batches(self, request, pk=None):
        """
        Return all temperature-sensitive batches stored at the facility of an out-of-range reading.
        """
        log_instance = self.get_object()
        # In-line comment: Query domain service for vulnerable batches stored in the breached environment
        affected = TemperatureMonitoringService.get_affected_batches_on_breach(log_instance)
        serializer = InventoryBatchSerializer(affected, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

class Animals(AuditRetrieveMixin, viewsets.ViewSet):
    """
    This calss is being written for testing purposes in order to test an other project,
    it will not affect the real project APIs!
    """
    pass