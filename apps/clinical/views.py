from datetime import datetime
from django.db import models, transaction
from django.utils import timezone
from django.core.exceptions import ValidationError as DjangoValidationError

from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.permissions import IsAuthenticated, BasePermission
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend

from apps.commons.mixins import AuditRetrieveMixin
from apps.commons.permissions import IsHospitalAdmin, IsClinicalStaff
from apps.organizations.models import Bed, Ward, Room, Hospital
from .models import (
    Patient,
    PatientAllergy,
    PatientMedicalHistory,
    CheckInQueue,
    Admission,
    BedHistory,
    Encounter,
    ClinicalNote,
    Diagnosis,
    VitalSign,
    MedicationForm,
    DosageUnit,
    Medication,
    Prescription,
    PrescriptionItem,
)
from .serializers import (
    PatientCreateUpdateSerializer,
    PatientClinicalSerializer,
    PatientDemographicSerializer,
    PatientPharmacistSerializer,
    PatientBillingSerializer,
    PatientAllergySerializer,
    PatientMedicalHistorySerializer,
    CheckInQueueSerializer,
    CheckInQueueCreateSerializer,
    AdmissionSerializer,
    AdmissionCreateSerializer,
    AdmissionTransferBedSerializer,
    AdmissionDischargeSerializer,
    BedHistorySerializer,
    EncounterSerializer,
    EncounterCreateUpdateSerializer,
    ClinicalNoteSerializer,
    DiagnosisSerializer,
    VitalSignSerializer,
    MedicationFormSerializer,
    DosageUnitSerializer,
    MedicationSerializer,
    PrescriptionItemSerializer,
    PrescriptionSerializer,
    PrescriptionCreateSerializer,
    PrescriptionCancelSerializer,
)


class CanManagePatient(BasePermission):
    """
    Allows patient registration and demographic updates by Clinical Staff,
    Receptionists, and Administrators.
    """
    message = "You do not have permission to modify patient records."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and user.is_active):
            return False
        if user.is_superuser or user.role in ['admin', 'super_admin', 'doctor', 'nurse', 'receptionist']:
            return True
        if hasattr(user, 'has_role'):
            return user.has_role('admin', 'super_admin', 'doctor', 'nurse', 'receptionist')
        return False


class CanViewAllergies(BasePermission):
    """
    Allergies can be viewed by Clinical Staff, Pharmacists (drug safety),
    and Administrators. Forbidden for Accountants and Receptionists.
    """
    message = "You do not have permission to view patient allergies."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and user.is_active):
            return False
        if user.is_superuser or user.role in ['admin', 'super_admin', 'doctor', 'nurse', 'pharmacist']:
            return True
        if hasattr(user, 'has_role'):
            return user.has_role('admin', 'super_admin', 'doctor', 'nurse', 'pharmacist')
        return False


class CanViewMedicalHistory(BasePermission):
    """
    Medical histories can only be accessed by Clinical Staff and Administrators.
    Strictly forbidden for Receptionists, Pharmacists, and Accountants.
    """
    message = "You do not have permission to access patient medical histories."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and user.is_active):
            return False
        if user.is_superuser or user.role in ['admin', 'super_admin', 'doctor', 'nurse']:
            return True
        if hasattr(user, 'has_role'):
            return user.has_role('admin', 'super_admin', 'doctor', 'nurse')
        return False


class CanAccessClinicalRecords(BasePermission):
    """
    EHR and Clinical Records (Encounters, Clinical Notes, Diagnoses, Vitals)
    can only be accessed by Clinical Staff (Doctors, Nurses) and Medical Administrators.
    Strictly forbidden for Receptionists, Pharmacists, and Accountants (Phase 20 / Phase 27.4).
    """
    message = "You do not have permission to access clinical EHR records."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and user.is_active):
            return False
        if user.is_superuser or user.role in ['admin', 'super_admin', 'doctor', 'nurse']:
            return True
        if hasattr(user, 'has_role'):
            return user.has_role('admin', 'super_admin', 'doctor', 'nurse')
        return False


class CanSignClinicalNote(BasePermission):
    """
    Only Doctors, Administrators, or the original Note Author can electronically sign clinical notes.
    """
    message = "Only authorized doctors or the note author may sign this clinical note."

    def has_object_permission(self, request, view, obj):
        user = request.user
        if user.is_superuser or user.role in ['admin', 'super_admin', 'doctor']:
            return True
        return obj.author_id == user.id


class CanManageMedicationCatalog(BasePermission):
    """
    Medication catalog can be viewed by Clinical, Pharmacy, and Administrative staff.
    Modifications are restricted to Pharmacists, Doctors, and Administrators.
    """
    message = "You do not have permission to manage medication catalog records."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and user.is_active):
            return False
        if user.is_superuser or user.role in ['admin', 'super_admin']:
            return True
        if request.method in ['GET', 'HEAD', 'OPTIONS']:
            if user.role in ['doctor', 'nurse', 'pharmacist']:
                return True
            if hasattr(user, 'has_role'):
                return user.has_role('doctor', 'nurse', 'pharmacist')
            return False
        if user.role in ['doctor', 'pharmacist']:
            return True
        if hasattr(user, 'has_role'):
            return user.has_role('doctor', 'pharmacist')
        return False


class CanAccessPrescriptions(BasePermission):
    """
    Prescriptions can be viewed by Doctors, Nurses, Pharmacists, and Administrators.
    Creation and modification are strictly restricted to Doctors and Administrators.
    Strictly forbidden for Receptionists and Accountants (Tasks 20.2 / 20.3 / 27.4).
    """
    message = "You do not have permission to access patient prescriptions."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and user.is_active):
            return False
        if user.is_superuser or user.role in ['admin', 'super_admin']:
            return True
        if user.role in ['accountant', 'receptionist']:
            return False
        if request.method in ['GET', 'HEAD', 'OPTIONS']:
            if user.role in ['doctor', 'nurse', 'pharmacist']:
                return True
            if hasattr(user, 'has_role'):
                return user.has_role('doctor', 'nurse', 'pharmacist')
            return False
        # Writes (POST, PUT, PATCH, DELETE) require doctor or admin role
        if user.role in ['doctor']:
            return True
        if hasattr(user, 'has_role'):
            return user.has_role('doctor')
        return False


class PatientViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Patient Management ViewSet with:
    - Multi-tenant row-level scoping (`get_queryset`).
    - Role-tailored column-level masking (`get_serializer_class`).
    - Audit logging for detail retrievals (`AuditRetrieveMixin`).
    """
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['status', 'gender', 'blood_type', 'organization', 'primary_hospital']
    search_fields = ['medical_record_number', 'first_name', 'last_name', 'phone_number', 'email']
    ordering_fields = ['last_name', 'first_name', 'dob', 'created_at']

    def get_queryset(self):
        user = self.request.user
        if not (user and user.is_authenticated and user.is_active):
            return Patient.objects.none()

        base_qs = Patient.objects.select_related('organization', 'primary_hospital').prefetch_related(
            'allergies', 'medical_histories'
        )

        if user.is_superuser or user.role in ['super_admin']:
            return base_qs.all()

        staff = getattr(user, 'staff_profile', None)
        if staff and staff.organization_id:
            return base_qs.filter(organization_id=staff.organization_id)

        return Patient.objects.none()

    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return PatientCreateUpdateSerializer

        user = getattr(self.request, 'user', None)
        role = getattr(user, 'role', None) if user else None

        if user and (user.is_superuser or role in ['doctor', 'nurse', 'admin', 'super_admin']):
            return PatientClinicalSerializer
        elif role == 'pharmacist':
            return PatientPharmacistSerializer
        elif role == 'accountant':
            return PatientBillingSerializer

        # Default for Receptionists, Front-Desk, and General Staff
        return PatientDemographicSerializer

    def get_permissions(self):
        if self.action == 'destroy':
            return [IsHospitalAdmin()]
        elif self.action in ['create', 'update', 'partial_update']:
            return [CanManagePatient()]
        return [IsAuthenticated()]


class PatientAllergyViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Patient Allergy ViewSet.
    Writable only by Clinical Staff and Administrators.
    Readable by Clinical Staff, Pharmacists, and Administrators.
    """
    serializer_class = PatientAllergySerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['patient', 'severity', 'identified_date']
    search_fields = ['allergen', 'reaction', 'patient__first_name', 'patient__last_name']
    ordering_fields = ['identified_date', 'severity', 'created_at']

    def get_queryset(self):
        user = self.request.user
        if not (user and user.is_authenticated and user.is_active):
            return PatientAllergy.objects.none()

        base_qs = PatientAllergy.objects.select_related('patient')

        if user.is_superuser or user.role == 'super_admin':
            return base_qs.all()

        staff = getattr(user, 'staff_profile', None)
        if staff and staff.organization_id:
            return base_qs.filter(patient__organization_id=staff.organization_id)

        return PatientAllergy.objects.none()

    def get_permissions(self):
        if self.action in ['create', 'update', 'partial_update', 'destroy']:
            return [IsClinicalStaff()]
        return [CanViewAllergies()]


class PatientMedicalHistoryViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Patient Medical History ViewSet.
    Accessible only by Clinical Staff and Administrators.
    """
    serializer_class = PatientMedicalHistorySerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['patient', 'is_chronic']
    search_fields = ['condition_name', 'notes', 'patient__first_name', 'patient__last_name']
    ordering_fields = ['diagnosis_date', 'created_at']

    def get_queryset(self):
        user = self.request.user
        if not (user and user.is_authenticated and user.is_active):
            return PatientMedicalHistory.objects.none()

        base_qs = PatientMedicalHistory.objects.select_related('patient')

        if user.is_superuser or user.role == 'super_admin':
            return base_qs.all()

        staff = getattr(user, 'staff_profile', None)
        if staff and staff.organization_id:
            return base_qs.filter(patient__organization_id=staff.organization_id)

        return PatientMedicalHistory.objects.none()

    def get_permissions(self):
        if self.action in ['create', 'update', 'partial_update', 'destroy']:
            return [IsClinicalStaff()]
        return [CanViewMedicalHistory()]


class CheckInQueueViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Outpatient Arrival, Waiting Queue & Consultation Flow ViewSet (Task 6.1).
    Appointment -> Patient Arrives -> Check-In -> Waiting Queue -> Doctor Consultation.
    """
    serializer_class = CheckInQueueSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['hospital', 'department', 'doctor', 'priority', 'status']
    search_fields = [
        'ticket_number', 'patient__first_name', 'patient__last_name',
        'patient__medical_record_number', 'patient__phone_number',
    ]
    ordering_fields = ['priority', 'check_in_time', 'created_at']

    def get_queryset(self):
        user = self.request.user
        if not (user and user.is_authenticated and user.is_active):
            return CheckInQueue.objects.none()

        base_qs = CheckInQueue.objects.select_related(
            'patient', 'appointment', 'hospital', 'department',
            'doctor__staff_profile__user',
        )

        if user.is_superuser or user.role == 'super_admin':
            return base_qs.all()

        staff = getattr(user, 'staff_profile', None)
        if staff and staff.organization_id:
            return base_qs.filter(hospital__organization_id=staff.organization_id)

        return CheckInQueue.objects.none()

    def get_serializer_class(self):
        if self.action == 'create':
            return CheckInQueueCreateSerializer
        return CheckInQueueSerializer

    def get_permissions(self):
        if self.action in ['create', 'update', 'partial_update', 'destroy', 'call', 'start_consultation', 'complete', 'no_show']:
            return [CanManagePatient()]
        return [IsAuthenticated()]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            instance = serializer.save()
            # If linked to an appointment, transition appointment status to checked_in
            if instance.appointment and instance.appointment.status in ['scheduled', 'confirmed']:
                instance.appointment.status = 'checked_in'
                instance.appointment.save()

        headers = self.get_success_headers(serializer.data)
        return Response(CheckInQueueSerializer(instance).data, status=status.HTTP_201_CREATED, headers=headers)

    @action(detail=True, methods=['post'], url_path='call')
    def call(self, request, pk=None):
        entry = self.get_object()
        if entry.status not in [CheckInQueue.Status.WAITING, CheckInQueue.Status.CALLED]:
            return Response(
                {"error": f"Cannot call patient with status '{entry.get_status_display()}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        entry.status = CheckInQueue.Status.CALLED
        entry.called_time = timezone.now()
        entry.save()
        return Response(CheckInQueueSerializer(entry).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], url_path='start-consultation')
    def start_consultation(self, request, pk=None):
        entry = self.get_object()
        if entry.status not in [CheckInQueue.Status.WAITING, CheckInQueue.Status.CALLED]:
            return Response(
                {"error": f"Cannot start consultation for patient with status '{entry.get_status_display()}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        with transaction.atomic():
            entry.status = CheckInQueue.Status.WITH_DOCTOR
            entry.consultation_start_time = timezone.now()
            entry.save()
            if entry.appointment and entry.appointment.status != 'in_progress':
                entry.appointment.status = 'in_progress'
                entry.appointment.save()
        return Response(CheckInQueueSerializer(entry).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], url_path='complete')
    def complete(self, request, pk=None):
        entry = self.get_object()
        if entry.status != CheckInQueue.Status.WITH_DOCTOR:
            return Response(
                {"error": "Only in-consultation visits can be completed."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        with transaction.atomic():
            entry.status = CheckInQueue.Status.COMPLETED
            entry.completed_time = timezone.now()
            entry.save()
            if entry.appointment and entry.appointment.status != 'completed':
                entry.appointment.status = 'completed'
                entry.appointment.save()
        return Response(CheckInQueueSerializer(entry).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], url_path='no-show')
    def no_show(self, request, pk=None):
        entry = self.get_object()
        if entry.status in [CheckInQueue.Status.COMPLETED, CheckInQueue.Status.CANCELLED]:
            return Response(
                {"error": f"Cannot mark entry with status '{entry.get_status_display()}' as no-show."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        with transaction.atomic():
            entry.status = CheckInQueue.Status.NO_SHOW
            entry.save()
            if entry.appointment and entry.appointment.status != 'no_show':
                entry.appointment.status = 'no_show'
                entry.appointment.save()
        return Response(CheckInQueueSerializer(entry).data, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='live-queue')
    def live_queue(self, request):
        """
        Live Waiting Room Display (Task 6.1).
        Prioritized by triage: Emergency > Urgent > Routine, then arrival time.
        """
        qs = self.get_queryset().filter(status__in=[CheckInQueue.Status.WAITING, CheckInQueue.Status.CALLED])
        hospital_id = request.query_params.get('hospital')
        department_id = request.query_params.get('department')
        if hospital_id:
            qs = qs.filter(hospital_id=hospital_id)
        if department_id:
            qs = qs.filter(department_id=department_id)

        # Ordering: Emergency first, then Urgent, then Routine, then check_in_time
        priority_order = models.Case(
            models.When(priority=CheckInQueue.Priority.EMERGENCY, then=models.Value(1)),
            models.When(priority=CheckInQueue.Priority.URGENT, then=models.Value(2)),
            models.When(priority=CheckInQueue.Priority.ROUTINE, then=models.Value(3)),
            default=models.Value(4),
            output_field=models.IntegerField(),
        )
        ordered_qs = qs.annotate(priority_rank=priority_order).order_by('priority_rank', 'check_in_time')
        page = self.paginate_queryset(ordered_qs)
        if page is not None:
            serializer = CheckInQueueSerializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        serializer = CheckInQueueSerializer(ordered_qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class AdmissionViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Inpatient Admission & Bed Management ViewSet (Tasks 6.2, 6.3, 6.4).
    Supports concurrency-safe bed allocation, patient transfer, and discharge protocol.
    """
    serializer_class = AdmissionSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['status', 'admission_type', 'hospital', 'department', 'ward', 'admitting_doctor']
    search_fields = [
        'admission_number', 'patient__first_name', 'patient__last_name',
        'patient__medical_record_number', 'admission_reason',
    ]
    ordering_fields = ['admitted_at', 'discharged_at', 'created_at']

    def get_queryset(self):
        user = self.request.user
        if not (user and user.is_authenticated and user.is_active):
            return Admission.objects.none()

        base_qs = Admission.objects.select_related(
            'patient', 'hospital', 'department',
            'admitting_doctor__staff_profile__user',
            'attending_doctor__staff_profile__user',
            'primary_nurse__staff_profile__user',
            'ward', 'room', 'bed',
        ).prefetch_related(
            'bed_histories__bed__room__ward',
            'bed_histories__assigned_by',
        )

        if user.is_superuser or user.role == 'super_admin':
            return base_qs.all()

        staff = getattr(user, 'staff_profile', None)
        if staff and staff.organization_id:
            return base_qs.filter(hospital__organization_id=staff.organization_id)

        return Admission.objects.none()

    def get_serializer_class(self):
        if self.action == 'create':
            return AdmissionCreateSerializer
        elif self.action == 'transfer_bed':
            return AdmissionTransferBedSerializer
        elif self.action == 'discharge':
            return AdmissionDischargeSerializer
        return AdmissionSerializer

    def get_permissions(self):
        if self.action in ['create', 'update', 'partial_update', 'destroy', 'transfer_bed', 'discharge']:
            return [IsClinicalStaff()]
        return [IsAuthenticated()]

    def create(self, request, *args, **kwargs):
        """
        Concurrency-safe patient admission with atomic bed locking (Task 6.2 & 6.3).
        """
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        bed_instance = serializer.validated_data.get('bed')

        with transaction.atomic():
            # Concurrency lock on Bed
            locked_bed = Bed.objects.select_for_update().get(pk=bed_instance.pk)
            if locked_bed.status != Bed.BedStatus.AVAILABLE:
                return Response(
                    {"bed": [f"Bed {locked_bed.bed_number} was just occupied by another admission. Please select another bed."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            admission = serializer.save()

            # Mark bed occupied
            locked_bed.status = Bed.BedStatus.OCCUPIED
            locked_bed.save()

            # Create immutable BedHistory record
            BedHistory.objects.create(
                admission=admission,
                bed=locked_bed,
                action=BedHistory.Action.INITIAL_ASSIGNMENT,
                assigned_by=request.user,
            )

        headers = self.get_success_headers(serializer.data)
        return Response(AdmissionSerializer(admission).data, status=status.HTTP_201_CREATED, headers=headers)

    @action(detail=True, methods=['post'], url_path='transfer-bed')
    def transfer_bed(self, request, pk=None):
        """
        Transfer Patient to another Bed (Task 6.3).
        Atomically releases old bed and occupies new bed with history audit logging.
        """
        admission = self.get_object()
        if admission.status != Admission.Status.ADMITTED:
            return Response(
                {"error": f"Cannot transfer patient with admission status '{admission.get_status_display()}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = AdmissionTransferBedSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        target_ward = serializer.validated_data['target_ward']
        target_room = serializer.validated_data['target_room']
        target_bed = serializer.validated_data['target_bed']
        transfer_reason = serializer.validated_data.get('transfer_reason', '')

        with transaction.atomic():
            # Lock admission
            admission = Admission.objects.select_for_update().get(pk=admission.pk)
            # Lock both current and target beds in deterministic order to prevent deadlock
            bed_ids = sorted([admission.bed_id, target_bed.pk])
            beds = {b.pk: b for b in Bed.objects.select_for_update().filter(pk__in=bed_ids)}

            current_bed = beds[admission.bed_id]
            new_bed = beds[target_bed.pk]

            if new_bed.status != Bed.BedStatus.AVAILABLE:
                return Response(
                    {"target_bed": [f"Target Bed {new_bed.bed_number} is no longer available."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Close active bed history for current bed
            active_histories = BedHistory.objects.filter(
                admission=admission,
                bed=current_bed,
                released_at__isnull=True,
            )
            now = timezone.now()
            active_histories.update(released_at=now)

            # Release old bed
            current_bed.status = Bed.BedStatus.AVAILABLE
            current_bed.save()

            # Occupy new bed
            new_bed.status = Bed.BedStatus.OCCUPIED
            new_bed.save()

            # Update admission record
            admission.ward = target_ward
            admission.room = target_room
            admission.bed = new_bed
            admission.save()

            # Create new BedHistory entry
            BedHistory.objects.create(
                admission=admission,
                bed=new_bed,
                action=BedHistory.Action.TRANSFER,
                transfer_reason=transfer_reason,
                assigned_by=request.user,
            )

        return Response(AdmissionSerializer(admission).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], url_path='discharge')
    def discharge(self, request, pk=None):
        """
        Discharge Inpatient Workflow (Task 6.4).
        Releases bed to AVAILABLE, records final clinical summary, disposition, and duration.
        """
        admission = self.get_object()
        if admission.status != Admission.Status.ADMITTED:
            return Response(
                {"error": f"Cannot discharge patient with admission status '{admission.get_status_display()}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = AdmissionDischargeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        summary = serializer.validated_data['discharge_summary']
        disposition = serializer.validated_data['discharge_disposition']
        instructions = serializer.validated_data.get('discharge_instructions', '')
        discharged_at = serializer.validated_data.get('discharged_at') or timezone.now()

        with transaction.atomic():
            admission = Admission.objects.select_for_update().get(pk=admission.pk)
            locked_bed = Bed.objects.select_for_update().get(pk=admission.bed_id)

            # Close active bed history
            BedHistory.objects.filter(
                admission=admission,
                bed=locked_bed,
                released_at__isnull=True,
            ).update(released_at=discharged_at)

            # Release bed
            locked_bed.status = Bed.BedStatus.AVAILABLE
            locked_bed.save()

            # Create discharge release history entry
            BedHistory.objects.create(
                admission=admission,
                bed=locked_bed,
                action=BedHistory.Action.DISCHARGE,
                released_at=discharged_at,
                transfer_reason=f"Discharged: {summary[:100]}",
                assigned_by=request.user,
            )

            # Update admission status and clinical summary
            admission.status = Admission.Status.DISCHARGED
            admission.discharged_at = discharged_at
            admission.discharge_summary = summary
            admission.discharge_disposition = disposition
            admission.discharge_instructions = instructions
            admission.save()

        return Response(AdmissionSerializer(admission).data, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='bed-occupancy')
    def bed_occupancy(self, request):
        """
        Bed Occupancy Dashboard (Task 6.3).
        Reports total beds, occupied, available, reserved, maintenance, and occupancy rate.
        """
        user = request.user
        hospital_id = request.query_params.get('hospital')

        beds_qs = Bed.objects.all()
        if not (user.is_superuser or user.role == 'super_admin'):
            staff = getattr(user, 'staff_profile', None)
            if staff and staff.organization_id:
                beds_qs = beds_qs.filter(room__ward__hospital__organization_id=staff.organization_id)
            else:
                return Response({"total_beds": 0, "available": 0, "occupied": 0, "occupancy_rate_percentage": 0.0})

        if hospital_id:
            beds_qs = beds_qs.filter(room__ward__hospital_id=hospital_id)

        total = beds_qs.count()
        occupied = beds_qs.filter(status=Bed.BedStatus.OCCUPIED).count()
        available = beds_qs.filter(status=Bed.BedStatus.AVAILABLE).count()
        reserved = beds_qs.filter(status=Bed.BedStatus.RESERVED).count()
        maintenance = beds_qs.filter(status=Bed.BedStatus.MAINTENANCE).count()
        rate = round((occupied / total * 100), 1) if total > 0 else 0.0

        return Response({
            "total_beds": total,
            "occupied": occupied,
            "available": available,
            "reserved": reserved,
            "maintenance": maintenance,
            "occupancy_rate_percentage": rate,
        }, status=status.HTTP_200_OK)


class EncounterViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Clinical Encounter Management (Task 7.1).
    Multi-tenant scoped, audit-logged clinical interactions between patients and clinicians.
    """
    permission_classes = [IsAuthenticated, CanAccessClinicalRecords]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['patient', 'doctor', 'hospital', 'department', 'encounter_type', 'status', 'priority']
    search_fields = [
        'patient__first_name', 'patient__last_name',
        'patient__medical_record_number', 'reason_for_visit',
        'doctor__staff_profile__user__first_name', 'doctor__staff_profile__user__last_name',
    ]
    ordering_fields = ['start_time', 'end_time', 'priority', 'created_at']

    def get_queryset(self):
        user = self.request.user
        if not (user and user.is_authenticated and user.is_active):
            return Encounter.objects.none()

        base_qs = Encounter.objects.select_related(
            'patient', 'doctor__staff_profile__user', 'hospital', 'department', 'appointment', 'admission'
        ).prefetch_related('clinical_notes', 'diagnoses', 'vital_signs')

        if user.is_superuser or user.role == 'super_admin':
            return base_qs.all()

        staff = getattr(user, 'staff_profile', None)
        if staff and staff.organization_id:
            return base_qs.filter(hospital__organization_id=staff.organization_id)

        return Encounter.objects.none()

    def get_serializer_class(self):
        if self.action in ['create', 'update', 'partial_update']:
            return EncounterCreateUpdateSerializer
        return EncounterSerializer

    @action(detail=True, methods=['post'], url_path='complete')
    def complete_encounter(self, request, pk=None):
        """Marks encounter as COMPLETED and records completion timestamp."""
        encounter = self.get_object()
        if encounter.status == Encounter.Status.COMPLETED:
            return Response({"detail": "Encounter is already marked completed."}, status=status.HTTP_400_BAD_REQUEST)
        encounter.complete()
        return Response(EncounterSerializer(encounter).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'], url_path='summary')
    def summary(self, request, pk=None):
        """Returns consolidated EHR clinical summary for this encounter."""
        encounter = self.get_object()
        return Response({
            "encounter": EncounterSerializer(encounter).data,
            "clinical_notes_count": encounter.clinical_notes.count(),
            "diagnoses_count": encounter.diagnoses.count(),
            "vital_signs_count": encounter.vital_signs.count(),
        }, status=status.HTTP_200_OK)


class ClinicalNoteViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    SOAP Clinical Notes Management (Task 7.2).
    Captures Subjective, Objective, Assessment, Plan documentation and electronic attestation.
    """
    serializer_class = ClinicalNoteSerializer
    permission_classes = [IsAuthenticated, CanAccessClinicalRecords]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['encounter', 'patient', 'note_type', 'is_signed', 'author']
    search_fields = ['chief_complaint', 'history_of_present_illness', 'assessment', 'plan']
    ordering_fields = ['created_at', 'signed_at']

    def get_queryset(self):
        user = self.request.user
        if not (user and user.is_authenticated and user.is_active):
            return ClinicalNote.objects.none()

        base_qs = ClinicalNote.objects.select_related(
            'encounter', 'patient', 'author', 'signed_by'
        )
        if user.is_superuser or user.role == 'super_admin':
            return base_qs.all()

        staff = getattr(user, 'staff_profile', None)
        if staff and staff.organization_id:
            return base_qs.filter(patient__organization_id=staff.organization_id)

        return ClinicalNote.objects.none()

    def perform_create(self, serializer):
        serializer.save(author=self.request.user)

    @action(detail=True, methods=['post'], url_path='sign', permission_classes=[IsAuthenticated, CanAccessClinicalRecords, CanSignClinicalNote])
    def sign_note(self, request, pk=None):
        """Electronically signs clinical documentation."""
        note = self.get_object()
        self.check_object_permissions(request, note)
        if note.is_signed:
            return Response({"detail": "This clinical note is already signed."}, status=status.HTTP_400_BAD_REQUEST)
        note.sign(request.user)
        return Response(ClinicalNoteSerializer(note).data, status=status.HTTP_200_OK)


class DiagnosisViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Clinical Diagnoses & ICD-10 Coding (Task 7.3).
    Strictly isolated: Accessible to doctors, nurses, and clinical admins.
    Forbidden for accountants, pharmacists, and receptionists (Task 20 / Task 27.4).
    """
    serializer_class = DiagnosisSerializer
    permission_classes = [IsAuthenticated, CanAccessClinicalRecords]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['encounter', 'patient', 'diagnosed_by', 'code', 'diagnosis_type', 'status']
    search_fields = ['code', 'description', 'notes', 'patient__first_name', 'patient__last_name']
    ordering_fields = ['diagnosed_at', 'code', 'diagnosis_type', 'created_at']

    def get_queryset(self):
        user = self.request.user
        if not (user and user.is_authenticated and user.is_active):
            return Diagnosis.objects.none()

        base_qs = Diagnosis.objects.select_related('encounter', 'patient', 'diagnosed_by__staff_profile__user')
        if user.is_superuser or user.role == 'super_admin':
            return base_qs.all()

        staff = getattr(user, 'staff_profile', None)
        if staff and staff.organization_id:
            return base_qs.filter(patient__organization_id=staff.organization_id)

        return Diagnosis.objects.none()

    def perform_create(self, serializer):
        staff = getattr(self.request.user, 'staff_profile', None)
        doctor = getattr(staff, 'doctor_profile', None) if staff else None
        if doctor and not serializer.validated_data.get('diagnosed_by'):
            serializer.save(diagnosed_by=doctor)
        else:
            serializer.save()

    @action(detail=True, methods=['post'], url_path='resolve')
    def resolve_condition(self, request, pk=None):
        """Marks a clinical condition as resolved."""
        diagnosis = self.get_object()
        diagnosis.status = Diagnosis.Status.RESOLVED
        diagnosis.resolved_date = timezone.now().date()
        diagnosis.save()
        return Response(DiagnosisSerializer(diagnosis).data, status=status.HTTP_200_OK)


class VitalSignViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Vital Signs History and Recording (Task 7.4).
    Captures historical measurements (temperature, heart rate, BP, RR, SpO2, BMI).
    """
    serializer_class = VitalSignSerializer
    permission_classes = [IsAuthenticated, CanAccessClinicalRecords]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['encounter', 'patient', 'measured_by']
    search_fields = ['patient__first_name', 'patient__last_name', 'patient__medical_record_number', 'notes']
    ordering_fields = ['measured_at', 'created_at']

    def get_queryset(self):
        user = self.request.user
        if not (user and user.is_authenticated and user.is_active):
            return VitalSign.objects.none()

        base_qs = VitalSign.objects.select_related('patient', 'encounter', 'measured_by')
        if user.is_superuser or user.role == 'super_admin':
            return base_qs.all()

        staff = getattr(user, 'staff_profile', None)
        if staff and staff.organization_id:
            return base_qs.filter(patient__organization_id=staff.organization_id)

        return VitalSign.objects.none()

    def perform_create(self, serializer):
        serializer.save(measured_by=self.request.user)


class MedicationFormViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Dosage Form Catalog ViewSet (Task 8.1).
    """
    queryset = MedicationForm.objects.all()
    serializer_class = MedicationFormSerializer
    permission_classes = [IsAuthenticated, CanManageMedicationCatalog]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['is_active']
    search_fields = ['name', 'code', 'description']
    ordering_fields = ['name', 'code', 'created_at']


class DosageUnitViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Measurement Unit Catalog ViewSet (Task 8.1).
    """
    queryset = DosageUnit.objects.all()
    serializer_class = DosageUnitSerializer
    permission_classes = [IsAuthenticated, CanManageMedicationCatalog]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['is_active']
    search_fields = ['name', 'symbol', 'description']
    ordering_fields = ['name', 'symbol', 'created_at']


class MedicationViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Master Medication Catalog ViewSet (Task 8.1).
    """
    serializer_class = MedicationSerializer
    permission_classes = [IsAuthenticated, CanManageMedicationCatalog]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['form', 'dosage_unit', 'route', 'is_controlled_substance', 'requires_prescription', 'is_active']
    search_fields = ['name', 'generic_name', 'code', 'manufacturer']
    ordering_fields = ['name', 'generic_name', 'created_at']

    def get_queryset(self):
        return Medication.objects.select_related('form', 'dosage_unit').all()


class PrescriptionViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Prescription Management ViewSet (Task 8.2).
    Lifecycle transitions: DRAFT -> ISSUED -> DISPENSING -> DISPENSED / CANCELLED / EXPIRED (Task 8.3).
    Immutable protections & Auditing (Task 8.4).
    """
    permission_classes = [IsAuthenticated, CanAccessPrescriptions]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['patient', 'doctor', 'encounter', 'status']
    search_fields = [
        'prescription_number', 'patient__first_name', 'patient__last_name',
        'patient__medical_record_number', 'notes',
        'items__medication__name', 'items__medication__generic_name',
    ]
    ordering_fields = ['created_at', 'issued_at', 'status']

    def get_queryset(self):
        user = self.request.user
        if not (user and user.is_authenticated and user.is_active):
            return Prescription.objects.none()

        base_qs = Prescription.objects.select_related(
            'patient', 'doctor__staff_profile__user', 'encounter', 'cancelled_by'
        ).prefetch_related('items__medication__form')

        if user.is_superuser or user.role == 'super_admin':
            return base_qs.all()

        staff = getattr(user, 'staff_profile', None)
        if staff and staff.organization_id:
            return base_qs.filter(patient__organization_id=staff.organization_id)

        return Prescription.objects.none()

    def get_serializer_class(self):
        if self.action == 'create':
            return PrescriptionCreateSerializer
        elif self.action == 'cancel':
            return PrescriptionCancelSerializer
        return PrescriptionSerializer

    def perform_create(self, serializer):
        doctor = None
        staff = getattr(self.request.user, 'staff_profile', None)
        if staff:
            doctor = getattr(staff, 'doctor_profile', None)
        if doctor and not serializer.validated_data.get('doctor'):
            serializer.save(doctor=doctor)
        else:
            serializer.save()

    @action(detail=True, methods=['post'], url_path='issue')
    def issue(self, request, pk=None):
        """
        Transitions prescription from DRAFT to ISSUED (Task 8.3).
        Validates medication items exist and seals prescription.
        """
        prescription = self.get_object()
        if not (request.user.is_superuser or request.user.role in ['doctor', 'admin']):
            return Response(
                {"detail": "Only doctors or administrators can issue a prescription."},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            prescription.issue(request.user)
        except DjangoValidationError as e:
            return Response({"detail": e.messages if hasattr(e, 'messages') else str(e)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(PrescriptionSerializer(prescription).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], url_path='cancel')
    def cancel(self, request, pk=None):
        """
        Cancels prescription with recorded reason and user audit (Task 8.3 & 8.4).
        """
        prescription = self.get_object()
        if not (request.user.is_superuser or request.user.role in ['doctor', 'admin']):
            return Response(
                {"detail": "Only doctors or administrators can cancel a prescription."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = PrescriptionCancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data['reason']

        try:
            prescription.cancel(request.user, reason)
        except DjangoValidationError as e:
            return Response({"detail": e.messages if hasattr(e, 'messages') else str(e)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(PrescriptionSerializer(prescription).data, status=status.HTTP_200_OK)


class PrescriptionItemViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Prescription Items ViewSet (Task 8.2).
    """
    serializer_class = PrescriptionItemSerializer
    permission_classes = [IsAuthenticated, CanAccessPrescriptions]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['prescription', 'medication', 'is_dispensed']
    search_fields = ['medication__name', 'medication__generic_name', 'dose', 'instructions']
    ordering_fields = ['created_at']

    def get_queryset(self):
        user = self.request.user
        if not (user and user.is_authenticated and user.is_active):
            return PrescriptionItem.objects.none()

        base_qs = PrescriptionItem.objects.select_related('prescription', 'medication__form')
        if user.is_superuser or user.role == 'super_admin':
            return base_qs.all()

        staff = getattr(user, 'staff_profile', None)
        if staff and staff.organization_id:
            return base_qs.filter(prescription__patient__organization_id=staff.organization_id)

        return PrescriptionItem.objects.none()

    def perform_destroy(self, instance):
        if instance.prescription.status != Prescription.Status.DRAFT:
            raise DRFValidationError("Cannot delete items from a finalized prescription.")
        instance.delete()



