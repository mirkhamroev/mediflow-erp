from rest_framework.routers import DefaultRouter
from .views import (
    PatientViewSet,
    PatientAllergyViewSet,
    PatientMedicalHistoryViewSet,
    CheckInQueueViewSet,
    AdmissionViewSet,
)

router = DefaultRouter()
router.register(r'patients', PatientViewSet, basename='patient')
router.register(r'allergies', PatientAllergyViewSet, basename='patient-allergy')
router.register(r'medical-histories', PatientMedicalHistoryViewSet, basename='patient-medical-history')
router.register(r'check-ins', CheckInQueueViewSet, basename='check-in')
router.register(r'admissions', AdmissionViewSet, basename='admission')

urlpatterns = router.urls

