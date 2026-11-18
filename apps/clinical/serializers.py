from django.db import transaction
from rest_framework import serializers
from django.core.exceptions import ValidationError as DjangoValidationError
from apps.organizations.models import Ward, Room, Bed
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


class PatientAllergySerializer(serializers.ModelSerializer):
    severity_display = serializers.CharField(source='get_severity_display', read_only=True)

    class Meta:
        model = PatientAllergy
        fields = [
            'id', 'patient', 'allergen', 'severity', 'severity_display',
            'reaction', 'identified_date', 'notes',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class PatientMedicalHistorySerializer(serializers.ModelSerializer):
    category_display = serializers.CharField(source='get_category_display', read_only=True)

    class Meta:
        model = PatientMedicalHistory
        fields = [
            'id', 'patient', 'condition_name', 'category', 'category_display',
            'relationship', 'diagnosis_date', 'resolution_date',
            'is_chronic', 'notes',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class PatientCreateUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Patient
        fields = [
            'id', 'medical_record_number',
            'first_name', 'last_name', 'dob', 'gender', 'blood_type',
            'phone_number', 'email', 'address', 'city',
            'emergency_contact_name', 'emergency_contact_phone', 'emergency_contact_relation',
            'status', 'organization', 'primary_hospital',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'medical_record_number', 'created_at', 'updated_at']

    def validate(self, attrs):
        organization = attrs.get('organization') or getattr(self.instance, 'organization', None)
        primary_hospital = attrs.get('primary_hospital') or getattr(self.instance, 'primary_hospital', None)

        if primary_hospital and organization and primary_hospital.organization_id != organization.id:
            raise serializers.ValidationError({
                'primary_hospital': "Primary hospital does not belong to the selected organization."
            })

        # Section 4.2 Duplicate Patient Detection (Name + DOB + Phone)
        if not self.instance:  # On creation
            first_name = attrs.get('first_name', '').strip()
            last_name = attrs.get('last_name', '').strip()
            dob = attrs.get('dob')
            phone_number = attrs.get('phone_number', '').strip()

            duplicate = Patient.objects.filter(
                first_name__iexact=first_name,
                last_name__iexact=last_name,
                dob=dob,
                phone_number=phone_number,
            )
            if organization:
                duplicate = duplicate.filter(organization=organization)

            if duplicate.exists():
                existing = duplicate.first()
                raise serializers.ValidationError(
                    f"Duplicate patient detected: A patient with this name, date of birth, and phone number "
                    f"is already registered (MRN: {existing.medical_record_number})."
                )

        return attrs


class PatientClinicalSerializer(serializers.ModelSerializer):
    """
    Full clinical representation for Doctors, Nurses, and Medical Administrators.
    Exposes complete allergies, medical history, blood type, and emergency contacts.
    """
    gender_display = serializers.CharField(source='get_gender_display', read_only=True)
    blood_type_display = serializers.CharField(source='get_blood_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    primary_hospital_name = serializers.CharField(source='primary_hospital.name', read_only=True)
    allergies = PatientAllergySerializer(many=True, read_only=True)
    medical_histories = PatientMedicalHistorySerializer(many=True, read_only=True)

    class Meta:
        model = Patient
        fields = [
            'id', 'medical_record_number', 'first_name', 'last_name', 'full_name',
            'dob', 'gender', 'gender_display', 'blood_type', 'blood_type_display',
            'phone_number', 'email', 'address', 'city',
            'emergency_contact_name', 'emergency_contact_phone', 'emergency_contact_relation',
            'status', 'status_display',
            'organization', 'organization_name',
            'primary_hospital', 'primary_hospital_name',
            'allergies', 'medical_histories',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'medical_record_number', 'created_at', 'updated_at']


class PatientDemographicSerializer(serializers.ModelSerializer):
    """
    Administrative representation for Receptionists and Front-Desk staff.
    Hides detailed medical histories and blood type.
    Provides a boolean `has_allergies` flag for patient safety check-in.
    """
    gender_display = serializers.CharField(source='get_gender_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    primary_hospital_name = serializers.CharField(source='primary_hospital.name', read_only=True)
    has_allergies = serializers.SerializerMethodField()

    class Meta:
        model = Patient
        fields = [
            'id', 'medical_record_number', 'first_name', 'last_name', 'full_name',
            'dob', 'gender', 'gender_display',
            'phone_number', 'email', 'address', 'city',
            'emergency_contact_name', 'emergency_contact_phone', 'emergency_contact_relation',
            'status', 'status_display', 'has_allergies',
            'organization', 'organization_name',
            'primary_hospital', 'primary_hospital_name',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'medical_record_number', 'created_at', 'updated_at']

    def get_has_allergies(self, obj) -> bool:
        return obj.allergies.exists()


class PatientPharmacistSerializer(serializers.ModelSerializer):
    """
    Pharmacist representation.
    Focuses on medication safety: exposes full allergies and blood type,
    masks emergency contact and address.
    """
    gender_display = serializers.CharField(source='get_gender_display', read_only=True)
    blood_type_display = serializers.CharField(source='get_blood_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    primary_hospital_name = serializers.CharField(source='primary_hospital.name', read_only=True)
    allergies = PatientAllergySerializer(many=True, read_only=True)

    class Meta:
        model = Patient
        fields = [
            'id', 'medical_record_number', 'first_name', 'last_name', 'full_name',
            'dob', 'gender', 'gender_display', 'blood_type', 'blood_type_display',
            'phone_number', 'city', 'status', 'status_display',
            'organization_name', 'primary_hospital_name',
            'allergies', 'created_at',
        ]
        read_only_fields = ['id', 'medical_record_number', 'created_at']


class PatientBillingSerializer(serializers.ModelSerializer):
    """
    Billing / Accounting representation.
    Per HIPAA / privacy standards, all clinical history and blood type are omitted.
    Only demographic and contact information necessary for billing is exposed.
    """
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    organization_name = serializers.CharField(source='organization.name', read_only=True)
    primary_hospital_name = serializers.CharField(source='primary_hospital.name', read_only=True)

    class Meta:
        model = Patient
        fields = [
            'id', 'medical_record_number', 'first_name', 'last_name', 'full_name',
            'phone_number', 'email', 'address', 'city',
            'status', 'status_display',
            'organization', 'organization_name',
            'primary_hospital', 'primary_hospital_name',
            'created_at',
        ]
        read_only_fields = ['id', 'medical_record_number', 'created_at']


class CheckInQueueSerializer(serializers.ModelSerializer):
    """
    Detailed read representation for outpatient check-in queue entries (Task 6.1).
    """
    patient_name = serializers.CharField(source='patient.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    patient_phone = serializers.CharField(source='patient.phone_number', read_only=True)
    hospital_name = serializers.CharField(source='hospital.name', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True)
    doctor_name = serializers.CharField(source='doctor.staff_profile.user.full_name', read_only=True, default=None)
    doctor_specialization = serializers.CharField(source='doctor.specialization', read_only=True, default=None)
    priority_display = serializers.CharField(source='get_priority_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    waiting_duration_minutes = serializers.IntegerField(read_only=True)

    class Meta:
        model = CheckInQueue
        fields = [
            'id', 'ticket_number', 'patient', 'patient_name', 'patient_mrn', 'patient_phone',
            'appointment', 'hospital', 'hospital_name', 'department', 'department_name',
            'doctor', 'doctor_name', 'doctor_specialization',
            'priority', 'priority_display', 'status', 'status_display',
            'check_in_time', 'called_time', 'consultation_start_time', 'completed_time',
            'waiting_duration_minutes', 'triage_notes',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'ticket_number', 'check_in_time', 'called_time',
            'consultation_start_time', 'completed_time',
            'waiting_duration_minutes', 'created_at', 'updated_at',
        ]


class CheckInQueueCreateSerializer(serializers.ModelSerializer):
    """
    Serializer for checking in a patient (from an appointment or walk-in).
    """
    class Meta:
        model = CheckInQueue
        fields = [
            'id', 'patient', 'appointment', 'hospital', 'department',
            'doctor', 'priority', 'triage_notes',
        ]
        read_only_fields = ['id']

    def validate(self, attrs):
        temp_instance = CheckInQueue(**attrs)
        try:
            temp_instance.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict if hasattr(exc, 'message_dict') else exc.messages)
        return attrs


class BedHistorySerializer(serializers.ModelSerializer):
    """
    Chronological audit trail of bed assignments, transfers, and releases (Task 6.3).
    """
    bed_number = serializers.CharField(source='bed.bed_number', read_only=True)
    room_number = serializers.CharField(source='bed.room.room_number', read_only=True)
    ward_name = serializers.CharField(source='bed.room.ward.name', read_only=True)
    action_display = serializers.CharField(source='get_action_display', read_only=True)
    assigned_by_name = serializers.CharField(source='assigned_by.full_name', read_only=True, default=None)

    class Meta:
        model = BedHistory
        fields = [
            'id', 'admission', 'bed', 'bed_number', 'room_number', 'ward_name',
            'action', 'action_display', 'assigned_at', 'released_at',
            'transfer_reason', 'assigned_by', 'assigned_by_name',
            'created_at',
        ]
        read_only_fields = fields


class AdmissionSerializer(serializers.ModelSerializer):
    """
    Comprehensive read representation for inpatient hospitalization (Tasks 6.2, 6.3, 6.4).
    """
    patient_name = serializers.CharField(source='patient.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    patient_phone = serializers.CharField(source='patient.phone_number', read_only=True)
    patient_gender = serializers.CharField(source='patient.get_gender_display', read_only=True)
    patient_dob = serializers.DateField(source='patient.dob', read_only=True)

    hospital_name = serializers.CharField(source='hospital.name', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True)

    admitting_doctor_name = serializers.CharField(source='admitting_doctor.staff_profile.user.full_name', read_only=True)
    attending_doctor_name = serializers.CharField(source='attending_doctor.staff_profile.user.full_name', read_only=True, default=None)
    primary_nurse_name = serializers.CharField(source='primary_nurse.staff_profile.user.full_name', read_only=True, default=None)

    ward_name = serializers.CharField(source='ward.name', read_only=True)
    ward_type = serializers.CharField(source='ward.get_ward_type_display', read_only=True)
    room_number = serializers.CharField(source='room.room_number', read_only=True)
    room_type = serializers.CharField(source='room.get_room_type_display', read_only=True)
    daily_rate = serializers.DecimalField(source='room.daily_rate', max_digits=10, decimal_places=2, read_only=True)
    bed_number = serializers.CharField(source='bed.bed_number', read_only=True)

    admission_type_display = serializers.CharField(source='get_admission_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    discharge_disposition_display = serializers.CharField(source='get_discharge_disposition_display', read_only=True, default=None)

    total_stay_days = serializers.IntegerField(read_only=True)
    estimated_room_charges = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    bed_histories = BedHistorySerializer(many=True, read_only=True)

    class Meta:
        model = Admission
        fields = [
            'id', 'admission_number',
            'patient', 'patient_name', 'patient_mrn', 'patient_phone', 'patient_gender', 'patient_dob',
            'hospital', 'hospital_name', 'department', 'department_name',
            'admitting_doctor', 'admitting_doctor_name',
            'attending_doctor', 'attending_doctor_name',
            'primary_nurse', 'primary_nurse_name',
            'ward', 'ward_name', 'ward_type',
            'room', 'room_number', 'room_type', 'daily_rate',
            'bed', 'bed_number',
            'admission_type', 'admission_type_display',
            'status', 'status_display',
            'admission_reason', 'admitting_diagnosis',
            'admitted_at', 'discharged_at',
            'discharge_summary', 'discharge_disposition', 'discharge_disposition_display',
            'discharge_instructions',
            'total_stay_days', 'estimated_room_charges',
            'bed_histories',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'admission_number', 'status', 'admitted_at', 'discharged_at',
            'total_stay_days', 'estimated_room_charges', 'created_at', 'updated_at',
        ]


class AdmissionCreateSerializer(serializers.ModelSerializer):
    """
    Serializer for creating a new patient admission and reserving/assigning a bed.
    """
    class Meta:
        model = Admission
        fields = [
            'id', 'patient', 'hospital', 'department',
            'admitting_doctor', 'attending_doctor', 'primary_nurse',
            'ward', 'room', 'bed',
            'admission_type', 'admission_reason', 'admitting_diagnosis',
            'admitted_at',
        ]
        read_only_fields = ['id']

    def validate(self, attrs):
        temp_instance = Admission(**attrs)
        try:
            temp_instance.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict if hasattr(exc, 'message_dict') else exc.messages)

        bed = attrs.get('bed')
        if bed and bed.status != Bed.BedStatus.AVAILABLE:
            raise serializers.ValidationError({
                'bed': f"Bed {bed.bed_number} is currently '{bed.get_status_display()}' and cannot be assigned."
            })

        return attrs


class AdmissionTransferBedSerializer(serializers.Serializer):
    """
    Serializer for transferring an admitted patient to a new target bed (Task 6.3).
    """
    target_ward = serializers.PrimaryKeyRelatedField(queryset=Ward.objects.all())
    target_room = serializers.PrimaryKeyRelatedField(queryset=Room.objects.all())
    target_bed = serializers.PrimaryKeyRelatedField(queryset=Bed.objects.all())
    transfer_reason = serializers.CharField(max_length=255, required=False, allow_blank=True)

    def validate(self, attrs):
        target_ward = attrs['target_ward']
        target_room = attrs['target_room']
        target_bed = attrs['target_bed']

        if target_room.ward_id != target_ward.id:
            raise serializers.ValidationError({
                'target_room': f"Room {target_room.room_number} does not belong to Ward {target_ward.name}."
            })
        if target_bed.room_id != target_room.id:
            raise serializers.ValidationError({
                'target_bed': f"Bed {target_bed.bed_number} does not belong to Room {target_room.room_number}."
            })
        if target_bed.status != Bed.BedStatus.AVAILABLE:
            raise serializers.ValidationError({
                'target_bed': f"Target Bed {target_bed.bed_number} is currently '{target_bed.get_status_display()}' and cannot be transferred into."
            })

        return attrs


class AdmissionDischargeSerializer(serializers.Serializer):
    """
    Serializer for discharging an admitted patient with final clinical summary (Task 6.4).
    """
    discharge_summary = serializers.CharField(required=True, min_length=5)
    discharge_disposition = serializers.ChoiceField(
        choices=Admission.DischargeDisposition.choices,
        default=Admission.DischargeDisposition.HOME,
    )
    discharge_instructions = serializers.CharField(required=False, allow_blank=True, default='')
    discharged_at = serializers.DateTimeField(required=False)


class VitalSignSerializer(serializers.ModelSerializer):
    """
    Serializer for recording and retrieving patient vital signs (Task 7.4).
    """
    patient_name = serializers.CharField(source='patient.full_name', read_only=True)
    measured_by_name = serializers.CharField(source='measured_by.get_full_name', read_only=True)
    blood_pressure = serializers.ReadOnlyField()
    bmi = serializers.ReadOnlyField()

    class Meta:
        model = VitalSign
        fields = [
            'id', 'patient', 'patient_name', 'encounter',
            'measured_by', 'measured_by_name', 'measured_at',
            'temperature', 'heart_rate',
            'systolic_bp', 'diastolic_bp', 'blood_pressure',
            'respiratory_rate', 'oxygen_saturation',
            'weight', 'height', 'bmi',
            'notes', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'measured_by', 'created_at', 'updated_at']

    def validate(self, attrs):
        encounter = attrs.get('encounter')
        patient = attrs.get('patient')
        if encounter and patient and encounter.patient_id != patient.id:
            raise serializers.ValidationError({
                'encounter': "Encounter does not belong to the specified patient."
            })
        return attrs


class DiagnosisSerializer(serializers.ModelSerializer):
    """
    Serializer for clinical diagnoses with ICD-10 coding support (Task 7.3).
    """
    patient_name = serializers.CharField(source='patient.full_name', read_only=True)
    diagnosed_by_name = serializers.CharField(source='diagnosed_by.user.get_full_name', read_only=True)
    diagnosis_type_display = serializers.CharField(source='get_diagnosis_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = Diagnosis
        fields = [
            'id', 'patient', 'patient_name', 'encounter',
            'diagnosed_by', 'diagnosed_by_name',
            'code', 'coding_system', 'description',
            'diagnosis_type', 'diagnosis_type_display',
            'status', 'status_display',
            'diagnosed_at', 'resolved_date', 'notes',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate(self, attrs):
        encounter = attrs.get('encounter')
        patient = attrs.get('patient')
        if encounter and patient and encounter.patient_id != patient.id:
            raise serializers.ValidationError({
                'encounter': "Encounter does not belong to the specified patient."
            })
        return attrs


class ClinicalNoteSerializer(serializers.ModelSerializer):
    """
    Serializer for structured SOAP clinical notes (Task 7.2).
    """
    patient_name = serializers.CharField(source='patient.full_name', read_only=True)
    author_name = serializers.CharField(source='author.get_full_name', read_only=True)
    signed_by_name = serializers.CharField(source='signed_by.get_full_name', read_only=True)
    note_type_display = serializers.CharField(source='get_note_type_display', read_only=True)

    class Meta:
        model = ClinicalNote
        fields = [
            'id', 'encounter', 'patient', 'patient_name',
            'author', 'author_name',
            'note_type', 'note_type_display',
            'chief_complaint', 'history_of_present_illness',
            'examination', 'assessment', 'plan',
            'is_signed', 'signed_at', 'signed_by', 'signed_by_name',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'author', 'is_signed', 'signed_at', 'signed_by', 'created_at', 'updated_at']

    def validate(self, attrs):
        encounter = attrs.get('encounter')
        patient = attrs.get('patient')
        if encounter and patient and encounter.patient_id != patient.id:
            raise serializers.ValidationError({
                'encounter': "Encounter does not belong to the specified patient."
            })
        return attrs


class EncounterSerializer(serializers.ModelSerializer):
    """
    Detailed Clinical Encounter Serializer including linked notes, diagnoses, and vitals (Task 7.1).
    """
    patient_name = serializers.CharField(source='patient.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    doctor_name = serializers.CharField(source='doctor.user.get_full_name', read_only=True)
    hospital_name = serializers.CharField(source='hospital.name', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True)
    encounter_type_display = serializers.CharField(source='get_encounter_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    priority_display = serializers.CharField(source='get_priority_display', read_only=True)
    clinical_notes = ClinicalNoteSerializer(many=True, read_only=True)
    diagnoses = DiagnosisSerializer(many=True, read_only=True)
    vital_signs = VitalSignSerializer(many=True, read_only=True)

    class Meta:
        model = Encounter
        fields = [
            'id', 'patient', 'patient_name', 'patient_mrn',
            'doctor', 'doctor_name',
            'hospital', 'hospital_name',
            'department', 'department_name',
            'appointment', 'admission',
            'encounter_type', 'encounter_type_display',
            'status', 'status_display',
            'priority', 'priority_display',
            'reason_for_visit',
            'start_time', 'end_time',
            'notes',
            'clinical_notes', 'diagnoses', 'vital_signs',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class EncounterCreateUpdateSerializer(serializers.ModelSerializer):
    """
    Serializer for creating and updating clinical encounters (Task 7.1).
    """
    class Meta:
        model = Encounter
        fields = [
            'id', 'patient', 'doctor', 'hospital', 'department',
            'appointment', 'admission', 'encounter_type', 'status',
            'priority', 'reason_for_visit', 'start_time', 'end_time',
            'notes',
        ]
        read_only_fields = ['id']

    def validate(self, attrs):
        hospital = attrs.get('hospital') or getattr(self.instance, 'hospital', None)
        department = attrs.get('department') or getattr(self.instance, 'department', None)
        patient = attrs.get('patient') or getattr(self.instance, 'patient', None)
        appointment = attrs.get('appointment') or getattr(self.instance, 'appointment', None)
        admission = attrs.get('admission') or getattr(self.instance, 'admission', None)
        start_time = attrs.get('start_time') or getattr(self.instance, 'start_time', None)
        end_time = attrs.get('end_time') or getattr(self.instance, 'end_time', None)

        if department and hospital and department.hospital_id != hospital.id:
            raise serializers.ValidationError({
                'department': "Department does not belong to the specified hospital."
            })
        if appointment and patient and appointment.patient_id != patient.id:
            raise serializers.ValidationError({
                'appointment': "Appointment does not belong to the selected patient."
            })
        if admission and patient and admission.patient_id != patient.id:
            raise serializers.ValidationError({
                'admission': "Admission does not belong to the selected patient."
            })
        if start_time and end_time and end_time < start_time:
            raise serializers.ValidationError({
                'end_time': "Encounter end time cannot be earlier than start time."
            })
        return attrs


class MedicationFormSerializer(serializers.ModelSerializer):
    """
    Serializer for Dosage Form catalog (Task 8.1).
    """
    class Meta:
        model = MedicationForm
        fields = ['id', 'name', 'code', 'description', 'is_active', 'created_at']
        read_only_fields = ['id', 'created_at']


class DosageUnitSerializer(serializers.ModelSerializer):
    """
    Serializer for Dosage Unit measurements (Task 8.1).
    """
    class Meta:
        model = DosageUnit
        fields = ['id', 'name', 'symbol', 'description', 'is_active', 'created_at']
        read_only_fields = ['id', 'created_at']


class MedicationSerializer(serializers.ModelSerializer):
    """
    Serializer for Master Medication Catalog (Task 8.1).
    """
    form_name = serializers.CharField(source='form.name', read_only=True)
    form_code = serializers.CharField(source='form.code', read_only=True)
    dosage_unit_symbol = serializers.CharField(source='dosage_unit.symbol', read_only=True)
    route_display = serializers.CharField(source='get_route_display', read_only=True)

    class Meta:
        model = Medication
        fields = [
            'id', 'name', 'generic_name', 'code',
            'form', 'form_name', 'form_code',
            'strength', 'dosage_unit', 'dosage_unit_symbol',
            'route', 'route_display',
            'manufacturer', 'is_controlled_substance',
            'requires_prescription', 'side_effects',
            'contraindications', 'is_active',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class PrescriptionItemSerializer(serializers.ModelSerializer):
    """
    Serializer for prescribed medication item (Task 8.2).
    """
    medication_name = serializers.CharField(source='medication.name', read_only=True)
    medication_generic_name = serializers.CharField(source='medication.generic_name', read_only=True)
    medication_form = serializers.CharField(source='medication.form.name', read_only=True)
    medication_strength = serializers.CharField(source='medication.strength', read_only=True)

    class Meta:
        model = PrescriptionItem
        fields = [
            'id', 'prescription', 'medication', 'medication_name',
            'medication_generic_name', 'medication_form', 'medication_strength',
            'dose', 'frequency', 'duration', 'quantity', 'instructions',
            'is_dispensed', 'dispensed_quantity',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'is_dispensed', 'dispensed_quantity', 'created_at', 'updated_at']

    def validate(self, attrs):
        prescription = attrs.get('prescription') or getattr(self.instance, 'prescription', None)
        if prescription and prescription.status != Prescription.Status.DRAFT:
            raise serializers.ValidationError("Cannot add or modify items on a finalized prescription.")
        return attrs


class PrescriptionItemInlineCreateSerializer(serializers.ModelSerializer):
    """
    Inline item serializer for composite prescription creation.
    """
    class Meta:
        model = PrescriptionItem
        fields = ['medication', 'dose', 'frequency', 'duration', 'quantity', 'instructions']


class PrescriptionSerializer(serializers.ModelSerializer):
    """
    Detailed Prescription representation including prescribed items (Task 8.2).
    """
    patient_name = serializers.CharField(source='patient.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    doctor_name = serializers.CharField(source='doctor.staff_profile.user.get_full_name', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    cancelled_by_name = serializers.CharField(source='cancelled_by.get_full_name', read_only=True)
    items = PrescriptionItemSerializer(many=True, read_only=True)

    class Meta:
        model = Prescription
        fields = [
            'id', 'prescription_number', 'patient', 'patient_name', 'patient_mrn',
            'doctor', 'doctor_name', 'encounter',
            'status', 'status_display',
            'issued_at', 'expires_at',
            'cancelled_at', 'cancelled_by', 'cancelled_by_name', 'cancellation_reason',
            'notes', 'items',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'prescription_number', 'status', 'issued_at',
            'expires_at', 'cancelled_at', 'cancelled_by', 'cancellation_reason',
            'created_at', 'updated_at',
        ]


class PrescriptionCreateSerializer(serializers.ModelSerializer):
    """
    Serializer for creating a prescription and its medication items atomically (Task 8.2).
    """
    items = PrescriptionItemInlineCreateSerializer(many=True, required=False)

    class Meta:
        model = Prescription
        fields = ['id', 'patient', 'doctor', 'encounter', 'notes', 'items']
        read_only_fields = ['id']

    def validate(self, attrs):
        encounter = attrs.get('encounter')
        patient = attrs.get('patient')
        if encounter and patient and encounter.patient_id != patient.id:
            raise serializers.ValidationError({'encounter': "Encounter does not belong to the selected patient."})
        return attrs

    def create(self, validated_data):
        items_data = validated_data.pop('items', [])
        with transaction.atomic():
            prescription = Prescription.objects.create(**validated_data)
            for item in items_data:
                PrescriptionItem.objects.create(prescription=prescription, **item)
        return prescription


class PrescriptionCancelSerializer(serializers.Serializer):
    """
    Cancellation input serializer for prescription lifecycle management (Task 8.3).
    """
    reason = serializers.CharField(required=True, min_length=3, help_text="Reason for prescription cancellation")



