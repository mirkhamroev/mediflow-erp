from rest_framework.routers import DefaultRouter

from .views import (
    ProductCategoryViewSet,
    ManufacturerViewSet,
    SupplierViewSet,
    ProductViewSet,
    WarehouseViewSet,
    StorageLocationViewSet,
    InventoryBatchViewSet,
    StockMovementViewSet,
    TemperatureLogViewSet,
)

router = DefaultRouter()
router.register(r'categories', ProductCategoryViewSet, basename='inventory-category')
router.register(r'manufacturers', ManufacturerViewSet, basename='inventory-manufacturer')
router.register(r'suppliers', SupplierViewSet, basename='inventory-supplier')
router.register(r'products', ProductViewSet, basename='inventory-product')
router.register(r'warehouses', WarehouseViewSet, basename='inventory-warehouse')
router.register(r'locations', StorageLocationViewSet, basename='inventory-location')
router.register(r'batches', InventoryBatchViewSet, basename='inventory-batch')
router.register(r'movements', StockMovementViewSet, basename='inventory-movement')
router.register(r'temperature-logs', TemperatureLogViewSet, basename='inventory-temperature-log')

urlpatterns = router.urls
