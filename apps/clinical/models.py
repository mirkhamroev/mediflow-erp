import math
import uuid
from datetime import date
from decimal import Decimal
from django.db import models
from django.utils import timezone
from django.core.exceptions import ValidationError
from apps.accounts.models import User
from apps.commons.mixins import AuditableModelMixin
from apps.organizations.models import (
    Organization,
    Hospital,
    Department,
    DoctorProfile,
    NurseProfile,
    Ward,
    Room,
    Bed,
)


def validate_dob(value):
    if value and value > date.today():
        raise ValidationError("The birth date cannot be in the future!")


class Patient(AuditableModelMixin, models.Model):
    class Gender(models.TextChoices):
        MALE = 'male', 'Male'
        FEMALE = 'female', 'Female'
        OTHER = 'other', 'Other'
        UNKNOWN = 'unknown', 'Unknown'

    class BloodType(models.TextChoices):
        A_POS = 'A+', 'A+'
        A_NEG = 'A-', 'A-'
        B_POS = 'B+', 'B+'
        B_NEG = 'B-', 'B-'
        AB_POS = 'AB+', 'AB+'
        AB_NEG = 'AB-', 'AB-'
        O_POS = 'O+', 'O+'
        O_NEG = 'O-', 'O-'
        RARE = 'rare', 'Rare Phenotype'
        UNKNOWN = 'unknown', 'Unknown'

    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        INACTIVE = 'inactive', 'Inactive'
        DECEASED = 'deceased', 'Deceased'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    medical_record_number = models.CharField(
        max_length=50,
        unique=True,
        editable=False,
        db_index=True,
        help_text="Unique Medical Record Number (MRN)",
    )
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)
    dob = models.DateField(validators=[validate_dob], help_text="Format: YYYY-MM-DD")
    gender = models.CharField(max_length=10, choices=Gender.choices, default=Gender.UNKNOWN)
    blood_type = models.CharField(max_length=10, choices=BloodType.choices, default=BloodType.UNKNOWN)
    phone_number = models.CharField(max_length=20)
    email = models.EmailField(max_length=255, blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)

    # Emergency Contact
    emergency_contact_name = models.CharField(max_length=255, blank=True)
    emergency_contact_phone = models.CharField(max_length=20, blank=True)
    emergency_contact_relation = models.CharField(max_length=100, blank=True)

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='patients',
    )
    primary_hospital = models.ForeignKey(
        Hospital,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='primary_patients',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Patient'
        verbose_name_plural = 'Patients'
        ordering = ['last_name', 'first_name', 'created_at']
        indexes = [
            models.Index(fields=['medical_record_number']),
            models.Index(fields=['last_name', 'first_name']),
            models.Index(fields=['phone_number']),
        ]

    def clean(self):
        if self.primary_hospital and self.organization:
            if self.primary_hospital.organization_id != self.organization_id:
                raise ValidationError({
                    'primary_hospital': "Primary hospital does not belong to the selected organization."
                })

    def save(self, *args, **kwargs):
        # Auto-generate MRN if not set: MRN-YYYY-XXXXXX
        if not self.medical_record_number:
            self.medical_record_number = self.generate_mrn()
        super().save(*args, **kwargs)

    @classmethod
    def generate_mrn(cls):
        year = timezone.now().strftime('%Y')
        random_suffix = uuid.uuid4().hex[:6].upper()
        mrn = f"MRN-{year}-{random_suffix}"
        while cls.objects.filter(medical_record_number=mrn).exists():
            random_suffix = uuid.uuid4().hex[:6].upper()
            mrn = f"MRN-{year}-{random_suffix}"
        return mrn

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    def __str__(self):
        return f"{self.full_name} ({self.medical_record_number})"


class PatientAllergy(AuditableModelMixin, models.Model):
    class Severity(models.TextChoices):
        MILD = 'mild', 'Mild'
        MODERATE = 'moderate', 'Moderate'
        SEVERE = 'severe', 'Severe'
        LIFE_THREATENING = 'life_threatening', 'Life Threatening'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='allergies')
    allergen = models.CharField(max_length=255, help_text="e.g. Penicillin, Peanuts, Latex")
    severity = models.CharField(max_length=20, choices=Severity.choices, default=Severity.MODERATE)
    reaction = models.CharField(max_length=255, blank=True, help_text="e.g. Anaphylaxis, Rash, Swelling")
    identified_date = models.DateField(default=date.today)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Patient Allergy'
        verbose_name_plural = 'Patient Allergies'
        ordering = ['-identified_date', 'allergen']

    def __str__(self):
        return f"{self.patient.full_name} - {self.allergen} ({self.get_severity_display()})"


class PatientMedicalHistory(AuditableModelMixin, models.Model):
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='medical_histories')
    condition_name = models.CharField(max_length=255, help_text="e.g. Type 2 Diabetes, Hypertension, Asthma")
    diagnosis_date = models.DateField(null=True, blank=True)
    is_chronic = models.BooleanField(default=False)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Patient Medical History'
        verbose_name_plural = 'Patient Medical Histories'
        ordering = ['-diagnosis_date', 'condition_name']

    def __str__(self):
        return f"{self.patient.full_name} - {self.condition_name}"


class CheckInQueue(AuditableModelMixin, models.Model):
    """
    Outpatient Arrival, Triage & Waiting Queue Workflow (Task 6.1).
    Appointment -> Patient Arrives -> Check-In -> Waiting Queue -> Doctor Consultation.
    """
    class Priority(models.TextChoices):
        ROUTINE = 'routine', 'Routine'
        URGENT = 'urgent', 'Urgent'
        EMERGENCY = 'emergency', 'Emergency'

    class Status(models.TextChoices):
        WAITING = 'waiting', 'Waiting'
        CALLED = 'called', 'Called / Rooming'
        WITH_DOCTOR = 'with_doctor', 'In Consultation'
        COMPLETED = 'completed', 'Completed'
        NO_SHOW = 'no_show', 'No Show'
        CANCELLED = 'cancelled', 'Cancelled'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='check_ins')
    appointment = models.ForeignKey(
        'scheduling.Appointment',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='check_ins',
    )
    hospital = models.ForeignKey(Hospital, on_delete=models.CASCADE, related_name='check_in_queues')
    department = models.ForeignKey(Department, on_delete=models.CASCADE, related_name='check_in_queues')
    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='consultation_queues',
    )
    ticket_number = models.CharField(
        max_length=50,
        editable=False,
        db_index=True,
        help_text="Queue ticket number (e.g. CARD-20261115-001)",
    )
    priority = models.CharField(max_length=20, choices=Priority.choices, default=Priority.ROUTINE)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.WAITING, db_index=True)
    check_in_time = models.DateTimeField(default=timezone.now)
    called_time = models.DateTimeField(null=True, blank=True)
    consultation_start_time = models.DateTimeField(null=True, blank=True)
    completed_time = models.DateTimeField(null=True, blank=True)
    triage_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Check-In Queue Entry'
        verbose_name_plural = 'Check-In Queue Entries'
        ordering = ['priority', 'check_in_time']
        indexes = [
            models.Index(fields=['hospital', 'department', 'status']),
            models.Index(fields=['doctor', 'status']),
            models.Index(fields=['check_in_time']),
        ]

    def clean(self):
        if self.department_id and self.hospital_id and self.department.hospital_id != self.hospital_id:
            raise ValidationError({'department': "Selected department does not belong to the specified hospital."})
        if self.appointment_id:
            if self.appointment.patient_id != self.patient_id:
                raise ValidationError({'appointment': "Appointment does not belong to the selected patient."})
            if self.appointment.hospital_id != self.hospital_id:
                raise ValidationError({'appointment': "Appointment does not belong to the selected hospital."})

    def save(self, *args, **kwargs):
        if not self.ticket_number:
            self.ticket_number = self.generate_ticket_number(self.department, self.hospital)
        if self.status == self.Status.CALLED and not self.called_time:
            self.called_time = timezone.now()
        elif self.status == self.Status.WITH_DOCTOR and not self.consultation_start_time:
            self.consultation_start_time = timezone.now()
        elif self.status == self.Status.COMPLETED and not self.completed_time:
            self.completed_time = timezone.now()
        super().save(*args, **kwargs)

    @classmethod
    def generate_ticket_number(cls, department, hospital):
        date_str = timezone.now().strftime('%Y%m%d')
        dept_prefix = (department.code if department and department.code else "Q")[:6].upper()
        today = timezone.now().date()
        count = cls.objects.filter(
            hospital=hospital,
            created_at__date=today,
        ).count() + 1
        ticket = f"{dept_prefix}-{date_str}-{count:03d}"
        while cls.objects.filter(ticket_number=ticket).exists():
            count += 1
            ticket = f"{dept_prefix}-{date_str}-{count:03d}"
        return ticket

    @property
    def waiting_duration_minutes(self):
        end = self.called_time or self.consultation_start_time
        if not end:
            if self.status == self.Status.WAITING:
                end = timezone.now()
            else:
                return 0
        diff = (end - self.check_in_time).total_seconds()
        return max(0, round(diff / 60))

    def __str__(self):
        return f"[{self.ticket_number}] {self.patient.full_name} ({self.get_status_display()})"


class Admission(AuditableModelMixin, models.Model):
    """
    Inpatient Admission & Hospitalization Workflow (Tasks 6.2, 6.3, 6.4).
    Relationship: Patient -> Admission -> Ward -> Room -> Bed.
    """
    class AdmissionType(models.TextChoices):
        EMERGENCY = 'emergency', 'Emergency'
        ELECTIVE = 'elective', 'Elective'
        URGENT = 'urgent', 'Urgent'
        TRANSFER = 'transfer', 'Transfer from another facility'
        NEWBORN = 'newborn', 'Newborn'

    class Status(models.TextChoices):
        ADMITTED = 'admitted', 'Admitted'
        DISCHARGED = 'discharged', 'Discharged'
        CANCELLED = 'cancelled', 'Cancelled'

    class DischargeDisposition(models.TextChoices):
        HOME = 'home', 'Discharged to Home'
        TRANSFER = 'transfer', 'Transferred to Another Facility'
        REHAB = 'rehabilitation', 'Rehabilitation Facility'
        AMA = 'against_medical_advice', 'Left Against Medical Advice (AMA)'
        DECEASED = 'deceased', 'Deceased'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    admission_number = models.CharField(
        max_length=50,
        unique=True,
        editable=False,
        db_index=True,
        help_text="Unique Admission Number (e.g. ADM-2026-XXXXXX)",
    )
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='admissions')
    hospital = models.ForeignKey(Hospital, on_delete=models.CASCADE, related_name='admissions')
    department = models.ForeignKey(Department, on_delete=models.CASCADE, related_name='admissions')
    admitting_doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.CASCADE,
        related_name='admitted_patients',
    )
    attending_doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='attending_admissions',
    )
    primary_nurse = models.ForeignKey(
        NurseProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_admissions',
    )
    ward = models.ForeignKey(Ward, on_delete=models.CASCADE, related_name='admissions')
    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name='admissions')
    bed = models.ForeignKey(Bed, on_delete=models.CASCADE, related_name='admissions')

    admission_type = models.CharField(
        max_length=20,
        choices=AdmissionType.choices,
        default=AdmissionType.ELECTIVE,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ADMITTED,
        db_index=True,
    )
    admission_reason = models.CharField(max_length=255, help_text="Primary reason for inpatient admission")
    admitting_diagnosis = models.TextField(blank=True, help_text="Provisional / Admitting clinical diagnosis")
    admitted_at = models.DateTimeField(default=timezone.now, db_index=True)

    # Section 6.4 Discharge Fields
    discharged_at = models.DateTimeField(null=True, blank=True)
    discharge_summary = models.TextField(blank=True, help_text="Final clinical summary")
    discharge_disposition = models.CharField(
        max_length=30,
        choices=DischargeDisposition.choices,
        null=True,
        blank=True,
    )
    discharge_instructions = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Patient Admission'
        verbose_name_plural = 'Patient Admissions'
        ordering = ['-admitted_at']
        indexes = [
            models.Index(fields=['patient', 'status']),
            models.Index(fields=['hospital', 'status']),
            models.Index(fields=['bed', 'status']),
            models.Index(fields=['admitted_at']),
        ]

    def clean(self):
        if self.department_id and self.hospital_id and self.department.hospital_id != self.hospital_id:
            raise ValidationError({'department': "Selected department does not belong to the specified hospital."})
        if self.ward_id and self.hospital_id and self.ward.hospital_id != self.hospital_id:
            raise ValidationError({'ward': "Selected ward does not belong to the specified hospital."})
        if self.room_id and self.ward_id and self.room.ward_id != self.ward_id:
            raise ValidationError({'room': "Selected room does not belong to the specified ward."})
        if self.bed_id and self.room_id and self.bed.room_id != self.room_id:
            raise ValidationError({'bed': "Selected bed does not belong to the specified room."})

        # Section 6.3 Prevent double assignment
        if self.bed_id and self.status == self.Status.ADMITTED:
            active_admissions = Admission.objects.filter(
                bed_id=self.bed_id,
                status=self.Status.ADMITTED,
            )
            if self.pk:
                active_admissions = active_admissions.exclude(pk=self.pk)
            if active_admissions.exists():
                other = active_admissions.first()
                raise ValidationError({
                    'bed': f"Bed {self.bed.bed_number} is already occupied by active admission {other.admission_number}."
                })

        # Section 6.4 Discharge validation
        if self.status == self.Status.DISCHARGED:
            if not self.discharge_summary:
                raise ValidationError({'discharge_summary': "Discharge summary is required when discharging a patient."})
            if not self.discharged_at:
                self.discharged_at = timezone.now()
            elif self.discharged_at < self.admitted_at:
                raise ValidationError({'discharged_at': "Discharge datetime cannot be earlier than admission datetime."})

    def save(self, *args, **kwargs):
        if not self.admission_number:
            self.admission_number = self.generate_admission_number()
        super().save(*args, **kwargs)

    @classmethod
    def generate_admission_number(cls):
        year = timezone.now().strftime('%Y')
        suffix = uuid.uuid4().hex[:6].upper()
        num = f"ADM-{year}-{suffix}"
        while cls.objects.filter(admission_number=num).exists():
            suffix = uuid.uuid4().hex[:6].upper()
            num = f"ADM-{year}-{suffix}"
        return num

    @property
    def total_stay_days(self):
        end = self.discharged_at or timezone.now()
        day_diff = (end.date() - self.admitted_at.date()).days
        return max(1, day_diff)

    @property
    def estimated_room_charges(self):
        if self.room and self.room.daily_rate:
            return Decimal(self.total_stay_days) * self.room.daily_rate
        return Decimal('0.00')

    def __str__(self):
        return f"{self.admission_number} - {self.patient.full_name} ({self.get_status_display()})"


class BedHistory(AuditableModelMixin, models.Model):
    """
    Immutable Bed Assignment and Transfer History (Task 6.3).
    Tracks bed occupancy lifecycle: assignment, patient room transfer, and discharge release.
    """
    class Action(models.TextChoices):
        INITIAL_ASSIGNMENT = 'initial_assignment', 'Initial Bed Assignment'
        TRANSFER = 'transfer', 'Transferred Bed'
        DISCHARGE = 'discharge', 'Discharged / Bed Released'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    admission = models.ForeignKey(Admission, on_delete=models.CASCADE, related_name='bed_histories')
    bed = models.ForeignKey(Bed, on_delete=models.CASCADE, related_name='bed_histories')
    assigned_at = models.DateTimeField(default=timezone.now)
    released_at = models.DateTimeField(null=True, blank=True)
    action = models.CharField(max_length=30, choices=Action.choices, default=Action.INITIAL_ASSIGNMENT)
    transfer_reason = models.CharField(max_length=255, blank=True)
    assigned_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='bed_history_entries',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Bed History Entry'
        verbose_name_plural = 'Bed History Entries'
        ordering = ['-assigned_at']
        indexes = [
            models.Index(fields=['admission', 'assigned_at']),
            models.Index(fields=['bed', 'assigned_at']),
        ]

    def __str__(self):
        return f"{self.bed} for {self.admission.admission_number} ({self.get_action_display()})"
