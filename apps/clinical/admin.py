from django.contrib import admin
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


class PatientAllergyInline(admin.TabularInline):
    model = PatientAllergy
    extra = 1


class PatientMedicalHistoryInline(admin.TabularInline):
    model = PatientMedicalHistory
    extra = 1


class ClinicalNoteInline(admin.StackedInline):
    model = ClinicalNote
    extra = 0
    readonly_fields = ['is_signed', 'signed_at', 'signed_by', 'created_at']


class DiagnosisInline(admin.TabularInline):
    model = Diagnosis
    extra = 0


class VitalSignInline(admin.TabularInline):
    model = VitalSign
    extra = 0
    readonly_fields = ['measured_by', 'measured_at']


class BedHistoryInline(admin.TabularInline):
    model = BedHistory
    extra = 0
    readonly_fields = ['bed', 'action', 'assigned_at', 'released_at', 'transfer_reason', 'assigned_by']
    can_delete = False


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ['medical_record_number', 'first_name', 'last_name', 'dob', 'gender', 'status', 'created_at']
    search_fields = ['medical_record_number', 'first_name', 'last_name', 'phone_number']
    list_filter = ['status', 'gender', 'blood_type', 'organization', 'primary_hospital']
    readonly_fields = ['medical_record_number', 'created_at', 'updated_at']
    inlines = [PatientAllergyInline, PatientMedicalHistoryInline]


@admin.register(PatientAllergy)
class PatientAllergyAdmin(admin.ModelAdmin):
    list_display = ['patient', 'allergen', 'severity', 'reaction', 'identified_date']
    search_fields = ['patient__first_name', 'patient__last_name', 'allergen']
    list_filter = ['severity', 'identified_date']


@admin.register(PatientMedicalHistory)
class PatientMedicalHistoryAdmin(admin.ModelAdmin):
    list_display = ['patient', 'condition_name', 'category', 'relationship', 'diagnosis_date', 'resolution_date', 'is_chronic']
    search_fields = ['patient__first_name', 'patient__last_name', 'condition_name']
    list_filter = ['category', 'is_chronic']


@admin.register(CheckInQueue)
class CheckInQueueAdmin(admin.ModelAdmin):
    list_display = [
        'ticket_number', 'patient', 'hospital', 'department',
        'doctor', 'priority', 'status', 'check_in_time', 'waiting_duration_minutes',
    ]
    search_fields = ['ticket_number', 'patient__first_name', 'patient__last_name']
    list_filter = ['priority', 'status', 'hospital', 'department', 'check_in_time']
    readonly_fields = [
        'ticket_number', 'check_in_time', 'called_time',
        'consultation_start_time', 'completed_time', 'created_at', 'updated_at',
    ]


@admin.register(Admission)
class AdmissionAdmin(admin.ModelAdmin):
    list_display = [
        'admission_number', 'patient', 'hospital', 'ward',
        'room', 'bed', 'admitting_doctor', 'admission_type',
        'status', 'admitted_at', 'discharged_at', 'total_stay_days',
    ]
    search_fields = ['admission_number', 'patient__first_name', 'patient__last_name', 'admission_reason']
    list_filter = ['status', 'admission_type', 'hospital', 'ward', 'admitted_at']
    readonly_fields = ['admission_number', 'created_at', 'updated_at']
    inlines = [BedHistoryInline]


@admin.register(BedHistory)
class BedHistoryAdmin(admin.ModelAdmin):
    list_display = ['admission', 'bed', 'action', 'assigned_at', 'released_at', 'assigned_by']
    list_filter = ['action', 'assigned_at']
    search_fields = ['admission__admission_number', 'bed__bed_number']
    readonly_fields = ['admission', 'bed', 'assigned_at', 'released_at', 'action', 'assigned_by']


@admin.register(Encounter)
class EncounterAdmin(admin.ModelAdmin):
    list_display = ['id', 'patient', 'doctor', 'hospital', 'encounter_type', 'status', 'priority', 'start_time', 'end_time']
    list_filter = ['encounter_type', 'status', 'priority', 'hospital', 'start_time']
    search_fields = ['patient__first_name', 'patient__last_name', 'reason_for_visit']
    readonly_fields = ['created_at', 'updated_at']
    inlines = [ClinicalNoteInline, DiagnosisInline, VitalSignInline]


@admin.register(ClinicalNote)
class ClinicalNoteAdmin(admin.ModelAdmin):
    list_display = ['patient', 'encounter', 'note_type', 'author', 'is_signed', 'signed_at', 'created_at']
    list_filter = ['note_type', 'is_signed', 'created_at']
    search_fields = ['patient__first_name', 'patient__last_name', 'chief_complaint', 'assessment']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(Diagnosis)
class DiagnosisAdmin(admin.ModelAdmin):
    list_display = ['patient', 'code', 'description', 'diagnosis_type', 'status', 'diagnosed_by', 'diagnosed_at']
    list_filter = ['diagnosis_type', 'status', 'coding_system', 'diagnosed_at']
    search_fields = ['code', 'description', 'patient__first_name', 'patient__last_name']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(VitalSign)
class VitalSignAdmin(admin.ModelAdmin):
    list_display = ['patient', 'measured_at', 'blood_pressure', 'heart_rate', 'temperature', 'oxygen_saturation', 'bmi', 'measured_by']
    list_filter = ['measured_at']
    search_fields = ['patient__first_name', 'patient__last_name']
    readonly_fields = ['created_at', 'updated_at']


class PrescriptionItemInline(admin.TabularInline):
    model = PrescriptionItem
    extra = 1
    fields = ['medication', 'dose', 'frequency', 'duration', 'quantity', 'instructions', 'is_dispensed']


@admin.register(MedicationForm)
class MedicationFormAdmin(admin.ModelAdmin):
    list_display = ['name', 'code', 'is_active', 'created_at']
    list_filter = ['is_active']
    search_fields = ['name', 'code']


@admin.register(DosageUnit)
class DosageUnitAdmin(admin.ModelAdmin):
    list_display = ['name', 'symbol', 'is_active', 'created_at']
    list_filter = ['is_active']
    search_fields = ['name', 'symbol']


@admin.register(Medication)
class MedicationAdmin(admin.ModelAdmin):
    list_display = ['name', 'generic_name', 'form', 'strength', 'route', 'is_controlled_substance', 'requires_prescription', 'is_active']
    list_filter = ['form', 'route', 'is_controlled_substance', 'requires_prescription', 'is_active']
    search_fields = ['name', 'generic_name', 'code', 'manufacturer']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(Prescription)
class PrescriptionAdmin(admin.ModelAdmin):
    list_display = ['prescription_number', 'patient', 'doctor', 'encounter', 'status', 'issued_at', 'created_at']
    list_filter = ['status', 'created_at', 'issued_at']
    search_fields = ['prescription_number', 'patient__first_name', 'patient__last_name']
    readonly_fields = ['prescription_number', 'issued_at', 'cancelled_at', 'cancelled_by', 'cancellation_reason', 'created_at', 'updated_at']
    inlines = [PrescriptionItemInline]


@admin.register(PrescriptionItem)
class PrescriptionItemAdmin(admin.ModelAdmin):
    list_display = ['prescription', 'medication', 'dose', 'frequency', 'duration', 'quantity', 'is_dispensed']
    list_filter = ['is_dispensed', 'created_at']
    search_fields = ['prescription__prescription_number', 'medication__name', 'medication__generic_name']
    readonly_fields = ['created_at', 'updated_at']



