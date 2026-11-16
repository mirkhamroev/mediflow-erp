from django.contrib import admin
from .models import (
    Patient,
    PatientAllergy,
    PatientMedicalHistory,
    CheckInQueue,
    Admission,
    BedHistory,
)


class PatientAllergyInline(admin.TabularInline):
    model = PatientAllergy
    extra = 1


class PatientMedicalHistoryInline(admin.TabularInline):
    model = PatientMedicalHistory
    extra = 1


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
    list_display = ['patient', 'condition_name', 'diagnosis_date', 'is_chronic']
    search_fields = ['patient__first_name', 'patient__last_name', 'condition_name']
    list_filter = ['is_chronic']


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

