from rest_framework.routers import DefaultRouter

from .views import (
    ServiceCategoryViewSet,
    ServiceViewSet,
    ServicePriceViewSet,
    MedicationPriceViewSet,
    PatientFolioViewSet,
    InvoiceViewSet,
    InvoiceItemViewSet,
    BillingTriggerViewSet,
)

router = DefaultRouter()
router.register(r'categories', ServiceCategoryViewSet, basename='finance-category')
router.register(r'services', ServiceViewSet, basename='finance-service')
router.register(r'service-prices', ServicePriceViewSet, basename='finance-service-price')
router.register(r'medication-prices', MedicationPriceViewSet, basename='finance-medication-price')
router.register(r'folios', PatientFolioViewSet, basename='finance-folio')
router.register(r'invoices', InvoiceViewSet, basename='finance-invoice')
router.register(r'invoice-items', InvoiceItemViewSet, basename='finance-invoice-item')
router.register(r'triggers', BillingTriggerViewSet, basename='finance-trigger')

urlpatterns = router.urls
