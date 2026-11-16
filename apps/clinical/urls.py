from rest_framework.routers import DefaultRouter
from .views import (
    PatientViewSet,
    PatientAllergyViewSet,
    PatientMedicalHistoryViewSet,
    CheckInQueueViewSet,
    AdmissionViewSet,
    EncounterViewSet,
    ClinicalNoteViewSet,
    DiagnosisViewSet,
    VitalSignViewSet,
)

router = DefaultRouter()
router.register(r'patients', PatientViewSet, basename='patient')
router.register(r'allergies', PatientAllergyViewSet, basename='patient-allergy')
router.register(r'medical-histories', PatientMedicalHistoryViewSet, basename='patient-medical-history')
router.register(r'check-ins', CheckInQueueViewSet, basename='check-in')
router.register(r'admissions', AdmissionViewSet, basename='admission')
router.register(r'encounters', EncounterViewSet, basename='encounter')
router.register(r'clinical-notes', ClinicalNoteViewSet, basename='clinical-note')
router.register(r'diagnoses', DiagnosisViewSet, basename='diagnosis')
router.register(r'vitals', VitalSignViewSet, basename='vital-sign')

urlpatterns = router.urls


