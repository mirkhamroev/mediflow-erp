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
    class Category(models.TextChoices):
        CHRONIC = 'chronic', 'Chronic Medical Condition'
        SURGERY = 'surgery', 'Previous Surgery / Procedure'
        FAMILY = 'family', 'Family Medical History'
        SOCIAL = 'social', 'Social / Lifestyle History'
        OTHER = 'other', 'Other Relevant History'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='medical_histories')
    condition_name = models.CharField(max_length=255, help_text="e.g. Type 2 Diabetes, Hypertension, Asthma")
    category = models.CharField(
        max_length=20,
        choices=Category.choices,
        default=Category.CHRONIC,
        help_text="Category of medical history item (Task 7.5)",
    )
    relationship = models.CharField(
        max_length=100,
        blank=True,
        help_text="For family history (e.g. Father, Mother, Sibling)",
    )
    diagnosis_date = models.DateField(null=True, blank=True)
    resolution_date = models.DateField(null=True, blank=True, help_text="Date resolved or procedure performed")
    is_chronic = models.BooleanField(default=False)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Patient Medical History'
        verbose_name_plural = 'Patient Medical Histories'
        ordering = ['-diagnosis_date', 'condition_name']

    def __str__(self):
        return f"{self.patient.full_name} - {self.condition_name} ({self.get_category_display()})"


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


class Encounter(AuditableModelMixin, models.Model):
    """
    Clinical Encounter (Task 7.1).
    Represents an outpatient visit, inpatient round, or emergency interaction between
    a patient and doctor/clinical staff.
    """
    class EncounterType(models.TextChoices):
        OUTPATIENT = 'outpatient', 'Outpatient Visit'
        INPATIENT = 'inpatient', 'Inpatient Round'
        EMERGENCY = 'emergency', 'Emergency Room Visit'
        TELEHEALTH = 'telehealth', 'Telehealth / Virtual Visit'
        FOLLOW_UP = 'follow_up', 'Follow-up Consultation'

    class Status(models.TextChoices):
        PLANNED = 'planned', 'Planned'
        IN_PROGRESS = 'in_progress', 'In Progress'
        COMPLETED = 'completed', 'Completed'
        CANCELLED = 'cancelled', 'Cancelled'

    class Priority(models.TextChoices):
        ROUTINE = 'routine', 'Routine'
        URGENT = 'urgent', 'Urgent'
        EMERGENCY = 'emergency', 'Emergency'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='encounters')
    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.CASCADE,
        related_name='encounters',
        help_text="Attending / consulting doctor",
    )
    hospital = models.ForeignKey(Hospital, on_delete=models.CASCADE, related_name='encounters')
    department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='encounters',
    )
    appointment = models.ForeignKey(
        'scheduling.Appointment',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='encounters',
    )
    admission = models.ForeignKey(
        'clinical.Admission',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='encounters',
    )
    encounter_type = models.CharField(
        max_length=20,
        choices=EncounterType.choices,
        default=EncounterType.OUTPATIENT,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.IN_PROGRESS,
        db_index=True,
    )
    priority = models.CharField(
        max_length=20,
        choices=Priority.choices,
        default=Priority.ROUTINE,
    )
    reason_for_visit = models.CharField(
        max_length=255,
        blank=True,
        help_text="Chief complaint or reason for encounter",
    )
    start_time = models.DateTimeField(default=timezone.now, db_index=True)
    end_time = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, help_text="Administrative notes or clinical summary")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Clinical Encounter'
        verbose_name_plural = 'Clinical Encounters'
        ordering = ['-start_time']
        indexes = [
            models.Index(fields=['patient', 'status']),
            models.Index(fields=['doctor', 'status']),
            models.Index(fields=['hospital', 'start_time']),
        ]

    def clean(self):
        if self.department_id and self.hospital_id and self.department.hospital_id != self.hospital_id:
            raise ValidationError({'department': "Selected department does not belong to the specified hospital."})
        if self.appointment_id and self.appointment.patient_id != self.patient_id:
            raise ValidationError({'appointment': "Appointment does not belong to the selected patient."})
        if self.admission_id and self.admission.patient_id != self.patient_id:
            raise ValidationError({'admission': "Admission does not belong to the selected patient."})
        if self.end_time and self.end_time < self.start_time:
            raise ValidationError({'end_time': "Encounter end time cannot be earlier than start time."})

    def complete(self):
        """Marks encounter as completed with end_time."""
        self.status = self.Status.COMPLETED
        if not self.end_time:
            self.end_time = timezone.now()
        self.save()

    def __str__(self):
        return f"Encounter {self.id.hex[:8]} - {self.patient.full_name} ({self.get_encounter_type_display()} / {self.get_status_display()})"


class ClinicalNote(AuditableModelMixin, models.Model):
    """
    Clinical Documentation / SOAP Notes (Task 7.2).
    Structured clinical note supporting SOAP format:
    - Subjective (Chief complaint & History)
    - Objective (Physical examination)
    - Assessment (Diagnosis & Clinical synthesis)
    - Plan (Management, orders, prescriptions, follow-up)
    """
    class NoteType(models.TextChoices):
        CONSULTATION = 'consultation', 'Consultation Note'
        PROGRESS = 'progress', 'Progress Note'
        ADMISSION = 'admission', 'Admission Note'
        DISCHARGE = 'discharge', 'Discharge Summary'
        PROCEDURE = 'procedure', 'Procedure Note'
        EMERGENCY = 'emergency', 'Emergency Encounter Note'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    encounter = models.ForeignKey(Encounter, on_delete=models.CASCADE, related_name='clinical_notes')
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='clinical_notes')
    author = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='authored_clinical_notes',
        help_text="Clinician authoring this note",
    )
    note_type = models.CharField(
        max_length=20,
        choices=NoteType.choices,
        default=NoteType.CONSULTATION,
    )
    # SOAP Structure (Task 7.2)
    chief_complaint = models.TextField(help_text="Chief complaint reported by patient")
    history_of_present_illness = models.TextField(
        blank=True,
        help_text="History of present illness and relevant medical context",
    )
    examination = models.TextField(
        blank=True,
        help_text="Physical examination findings and objective observations",
    )
    assessment = models.TextField(
        blank=True,
        help_text="Clinical assessment and diagnostic synthesis",
    )
    plan = models.TextField(
        blank=True,
        help_text="Treatment plan, interventions, orders, and follow-up guidance",
    )

    # Electronic Signature / Attestation
    is_signed = models.BooleanField(default=False)
    signed_at = models.DateTimeField(null=True, blank=True)
    signed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='signed_clinical_notes',
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Clinical Note'
        verbose_name_plural = 'Clinical Notes'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['encounter', 'created_at']),
            models.Index(fields=['patient', 'created_at']),
        ]

    def sign(self, user):
        """Electronically signs and locks the clinical note."""
        self.is_signed = True
        self.signed_at = timezone.now()
        self.signed_by = user
        self.save()

    def __str__(self):
        status_str = "Signed" if self.is_signed else "Draft"
        return f"{self.get_note_type_display()} for {self.patient.full_name} [{status_str}]"


class Diagnosis(AuditableModelMixin, models.Model):
    """
    Standardized Clinical Diagnosis (Task 7.3).
    Supports standardized diagnostic coding (ICD-10, ICD-11, SNOMED-CT).
    Classifies diagnosis role (Primary, Secondary, Differential, Provisional) and status.
    """
    class DiagnosisType(models.TextChoices):
        PRIMARY = 'primary', 'Primary Diagnosis'
        SECONDARY = 'secondary', 'Secondary Diagnosis'
        DIFFERENTIAL = 'differential', 'Differential Diagnosis'
        PROVISIONAL = 'provisional', 'Provisional Diagnosis'

    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        RESOLVED = 'resolved', 'Resolved'
        CHRONIC = 'chronic', 'Chronic'
        INACTIVE = 'inactive', 'Inactive'
        RULED_OUT = 'ruled_out', 'Ruled Out'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    encounter = models.ForeignKey(Encounter, on_delete=models.CASCADE, related_name='diagnoses')
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='diagnoses')
    diagnosed_by = models.ForeignKey(
        DoctorProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='diagnosed_conditions',
    )
    code = models.CharField(
        max_length=50,
        blank=True,
        db_index=True,
        help_text="Standardized code, e.g. ICD-10 code (e.g. E11.9, I10, J45.909)",
    )
    coding_system = models.CharField(
        max_length=50,
        default='ICD-10',
        help_text="Coding standard e.g. ICD-10, SNOMED-CT",
    )
    description = models.CharField(
        max_length=255,
        help_text="Clinical diagnosis description (e.g. Essential (primary) hypertension)",
    )
    diagnosis_type = models.CharField(
        max_length=20,
        choices=DiagnosisType.choices,
        default=DiagnosisType.PRIMARY,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    diagnosed_at = models.DateTimeField(default=timezone.now, db_index=True)
    resolved_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Diagnosis'
        verbose_name_plural = 'Diagnoses'
        ordering = ['-diagnosed_at', 'diagnosis_type']
        indexes = [
            models.Index(fields=['patient', 'status']),
            models.Index(fields=['encounter', 'diagnosis_type']),
            models.Index(fields=['code']),
        ]

    def __str__(self):
        code_str = f" [{self.code}]" if self.code else ""
        return f"{self.patient.full_name} - {self.description}{code_str} ({self.get_diagnosis_type_display()})"


class VitalSign(AuditableModelMixin, models.Model):
    """
    Patient Vital Signs (Task 7.4).
    Tracks temperature, heart rate, blood pressure, respiratory rate, oxygen saturation,
    height, weight, and calculates BMI.
    Records measurement author, measurement time, and maintains historical timeline.
    """
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='vital_signs')
    encounter = models.ForeignKey(
        Encounter,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='vital_signs',
    )
    measured_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='recorded_vitals',
        help_text="Staff or clinician who recorded the vital signs",
    )
    measured_at = models.DateTimeField(default=timezone.now, db_index=True)

    # Core measurements (Task 7.4)
    temperature = models.DecimalField(
        max_digits=4,
        decimal_places=1,
        null=True,
        blank=True,
        help_text="Body temperature in Celsius (°C), e.g. 36.6",
    )
    heart_rate = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Heart rate / pulse in beats per minute (bpm)",
    )
    systolic_bp = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Systolic blood pressure (mmHg)",
    )
    diastolic_bp = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Diastolic blood pressure (mmHg)",
    )
    respiratory_rate = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Respiratory rate in breaths per minute",
    )
    oxygen_saturation = models.DecimalField(
        max_digits=4,
        decimal_places=1,
        null=True,
        blank=True,
        help_text="Oxygen saturation SpO2 percentage, e.g. 98.5",
    )
    weight = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Weight in kilograms (kg)",
    )
    height = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Height in centimeters (cm)",
    )
    notes = models.TextField(blank=True, help_text="Clinical observations or measurement context")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Vital Sign Measurement'
        verbose_name_plural = 'Vital Sign Measurements'
        ordering = ['-measured_at']
        indexes = [
            models.Index(fields=['patient', 'measured_at']),
            models.Index(fields=['encounter', 'measured_at']),
        ]

    @property
    def blood_pressure(self):
        if self.systolic_bp is not None and self.diastolic_bp is not None:
            return f"{self.systolic_bp}/{self.diastolic_bp}"
        return None

    @property
    def bmi(self):
        if self.weight and self.height and self.height > 0:
            height_m = float(self.height) / 100.0
            return round(float(self.weight) / (height_m ** 2), 2)
        return None

    def __str__(self):
        return f"Vitals for {self.patient.full_name} at {self.measured_at.strftime('%Y-%m-%d %H:%M')}"


class MedicationForm(AuditableModelMixin, models.Model):
    """
    Dosage Form Catalog (Task 8.1).
    Supports forms: Tablet, Syrup, Injection, Capsule, Drops, Cream, Spray, Solution, Powder, Suppository, etc.
    """
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    name = models.CharField(max_length=100, unique=True, help_text="e.g. Tablet, Syrup, Injection, Capsule")
    code = models.CharField(max_length=20, unique=True, help_text="e.g. TAB, SYR, INJ, CAP")
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Medication Form'
        verbose_name_plural = 'Medication Forms'
        ordering = ['name']

    def __str__(self):
        return self.name


class DosageUnit(AuditableModelMixin, models.Model):
    """
    Standard Measurement Units for Medication Strengths and Doses (Task 8.1).
    Supports units: mg, g, ml, mcg, IU, etc.
    """
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    name = models.CharField(max_length=100, unique=True, help_text="e.g. Milligram, Milliliter")
    symbol = models.CharField(max_length=20, unique=True, help_text="e.g. mg, ml, mcg, IU")
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Dosage Unit'
        verbose_name_plural = 'Dosage Units'
        ordering = ['name']

    def __str__(self):
        return f"{self.name} ({self.symbol})"


class Medication(AuditableModelMixin, models.Model):
    """
    Medication Master Catalog (Task 8.1).
    Catalog of pharmaceuticals with dosage forms, strength, route, and clinical guidelines.
    """
    class Route(models.TextChoices):
        ORAL = 'oral', 'Oral'
        INTRAVENOUS = 'intravenous', 'Intravenous (IV)'
        INTRAMUSCULAR = 'intramuscular', 'Intramuscular (IM)'
        SUBCUTANEOUS = 'subcutaneous', 'Subcutaneous (SC)'
        TOPICAL = 'topical', 'Topical'
        INHALATION = 'inhalation', 'Inhalation'
        OPHTHALMIC = 'ophthalmic', 'Ophthalmic'
        OTIC = 'otic', 'Otic'
        RECTAL = 'rectal', 'Rectal'
        SUBLINGUAL = 'sublingual', 'Sublingual'
        TRANSDERMAL = 'transdermal', 'Transdermal'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    name = models.CharField(max_length=255, db_index=True, help_text="Brand or commercial name, e.g. Amoxil")
    generic_name = models.CharField(max_length=255, db_index=True, help_text="INN / Generic name, e.g. Amoxicillin")
    code = models.CharField(
        max_length=50,
        blank=True,
        db_index=True,
        help_text="Standardized ATC / RxNorm / National drug code",
    )
    form = models.ForeignKey(MedicationForm, on_delete=models.PROTECT, related_name='medications')
    strength = models.CharField(max_length=100, help_text="e.g. 500mg, 250mg/5ml")
    dosage_unit = models.ForeignKey(
        DosageUnit,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='medications',
    )
    route = models.CharField(max_length=30, choices=Route.choices, default=Route.ORAL)
    manufacturer = models.CharField(max_length=255, blank=True)
    is_controlled_substance = models.BooleanField(
        default=False,
        help_text="True if drug requires strict narcotics/controlled substance oversight",
    )
    requires_prescription = models.BooleanField(
        default=True,
        help_text="False for Over-the-Counter (OTC) items",
    )
    side_effects = models.TextField(blank=True)
    contraindications = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Medication'
        verbose_name_plural = 'Medications'
        ordering = ['name', 'strength']
        indexes = [
            models.Index(fields=['name']),
            models.Index(fields=['generic_name']),
            models.Index(fields=['code']),
        ]

    def __str__(self):
        return f"{self.name} ({self.generic_name}) {self.strength} [{self.form.name}]"


class Prescription(AuditableModelMixin, models.Model):
    """
    Medical Prescription (Task 8.2).
    Represents an order created by a Doctor for a Patient during an Encounter.
    Implements a strict lifecycle (Task 8.3) and immutable audit protections (Task 8.4).
    """
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        ISSUED = 'issued', 'Issued'
        DISPENSING = 'dispensing', 'Dispensing'
        DISPENSED = 'dispensed', 'Dispensed'
        CANCELLED = 'cancelled', 'Cancelled'
        EXPIRED = 'expired', 'Expired'

    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    prescription_number = models.CharField(
        max_length=50,
        unique=True,
        editable=False,
        db_index=True,
        help_text="Prescription unique identifier, e.g. RX-20261118-0001",
    )
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name='prescriptions')
    doctor = models.ForeignKey(
        DoctorProfile,
        on_delete=models.CASCADE,
        related_name='prescriptions',
        help_text="Prescribing physician",
    )
    encounter = models.ForeignKey(
        Encounter,
        on_delete=models.CASCADE,
        related_name='prescriptions',
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    issued_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='cancelled_prescriptions',
    )
    cancellation_reason = models.TextField(blank=True)
    notes = models.TextField(blank=True, help_text="Clinical instructions or dispenser notes")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Prescription'
        verbose_name_plural = 'Prescriptions'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['patient', 'status']),
            models.Index(fields=['doctor', 'status']),
            models.Index(fields=['encounter', 'status']),
            models.Index(fields=['status']),
            models.Index(fields=['prescription_number']),
        ]

    def clean(self):
        if self.encounter_id and self.patient_id and self.encounter.patient_id != self.patient_id:
            raise ValidationError({'encounter': "Encounter does not belong to the selected patient."})

        # Task 8.4: Protect finalized prescription records from unauthorized modification.
        if self.pk:
            orig = Prescription.objects.get(pk=self.pk)
            # If original was finalized (not draft), core fields cannot be altered
            if orig.status != self.Status.DRAFT:
                if orig.patient_id != self.patient_id:
                    raise ValidationError({'patient': "Cannot modify patient on a finalized prescription."})
                if orig.doctor_id != self.doctor_id:
                    raise ValidationError({'doctor': "Cannot modify doctor on a finalized prescription."})
                if orig.encounter_id != self.encounter_id:
                    raise ValidationError({'encounter': "Cannot modify encounter on a finalized prescription."})
                # Valid status transition check
                valid_transitions = {
                    self.Status.ISSUED: [self.Status.DISPENSING, self.Status.DISPENSED, self.Status.CANCELLED, self.Status.EXPIRED],
                    self.Status.DISPENSING: [self.Status.DISPENSED, self.Status.CANCELLED],
                    self.Status.DISPENSED: [],
                    self.Status.CANCELLED: [],
                    self.Status.EXPIRED: [],
                }
                if self.status != orig.status and self.status not in valid_transitions.get(orig.status, []):
                    raise ValidationError({
                        'status': f"Cannot transition prescription from '{orig.get_status_display()}' to '{self.get_status_display()}'.",
                    })

    def save(self, *args, **kwargs):
        if not self.prescription_number:
            self.prescription_number = self.generate_prescription_number()
        super().save(*args, **kwargs)

    @classmethod
    def generate_prescription_number(cls):
        date_str = timezone.now().strftime('%Y%m%d')
        suffix = uuid.uuid4().hex[:6].upper()
        num = f"RX-{date_str}-{suffix}"
        while cls.objects.filter(prescription_number=num).exists():
            suffix = uuid.uuid4().hex[:6].upper()
            num = f"RX-{date_str}-{suffix}"
        return num

    def issue(self, user=None):
        """Transitions prescription from DRAFT to ISSUED."""
        if self.status != self.Status.DRAFT:
            raise ValidationError("Only draft prescriptions can be issued.")
        if not self.items.exists():
            raise ValidationError("Cannot issue a prescription with no prescribed medication items.")
        self.status = self.Status.ISSUED
        self.issued_at = timezone.now()
        if not self.expires_at:
            self.expires_at = timezone.now() + timezone.timedelta(days=30)
        self.save()

    def cancel(self, user, reason):
        """Cancels prescription."""
        if self.status == self.Status.DISPENSED:
            raise ValidationError("Cannot cancel a prescription that has already been dispensed.")
        if self.status in [self.Status.CANCELLED, self.Status.EXPIRED]:
            raise ValidationError(f"Prescription is already {self.get_status_display().lower()}.")
        self.status = self.Status.CANCELLED
        self.cancelled_at = timezone.now()
        self.cancelled_by = user
        self.cancellation_reason = reason
        self.save()

    def __str__(self):
        return f"{self.prescription_number} - {self.patient.full_name} ({self.get_status_display()})"


class PrescriptionItem(AuditableModelMixin, models.Model):
    """
    Individual Prescribed Medication Item (Task 8.2).
    Specifies medication, dose, frequency, duration, quantity, and instructions.
    """
    id = models.UUIDField(default=uuid.uuid4, primary_key=True, editable=False)
    prescription = models.ForeignKey(Prescription, on_delete=models.CASCADE, related_name='items')
    medication = models.ForeignKey(Medication, on_delete=models.PROTECT, related_name='prescription_items')
    dose = models.CharField(max_length=100, help_text="e.g. 500mg, 1 tablet, 10ml")
    frequency = models.CharField(max_length=100, help_text="e.g. TID (3 times a day), BID, Once daily, PRN")
    duration = models.CharField(max_length=100, help_text="e.g. 7 days, 14 days, 1 month")
    quantity = models.PositiveIntegerField(help_text="Total number of units to dispense, e.g. 21")
    instructions = models.TextField(blank=True, help_text="Administration instructions for patient e.g. Take with meals")
    is_dispensed = models.BooleanField(default=False)
    dispensed_quantity = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Prescription Item'
        verbose_name_plural = 'Prescription Items'
        ordering = ['created_at']

    def clean(self):
        # Task 8.4: Protect finalized prescription records from unauthorized modification.
        if self.prescription_id:
            if self.prescription.status != Prescription.Status.DRAFT:
                raise ValidationError("Cannot add or modify items on a finalized prescription.")

    def __str__(self):
        return f"{self.medication.name} ({self.dose}, {self.frequency} x {self.duration}) for {self.prescription.prescription_number}"


