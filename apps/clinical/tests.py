from datetime import date, datetime, timedelta, time
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.organizations.models import (
    Hospital,
    Organization,
    Department,
    DoctorProfile,
    StaffProfile,
    Ward,
    Room,
    Bed,
)
from apps.scheduling.models import Appointment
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


class PatientModelsTests(TestCase):
    def setUp(self):
        self.org1 = Organization.objects.create(
            name="Clinical Org 1",
            legal_name="Clinical Org 1 LLC",
            tax_id="TAX-CLN-1",
            address="10 Clinical Way",
            email="cln1@mediflow.com",
            phone_number="+998901112201",
        )
        self.org2 = Organization.objects.create(
            name="Clinical Org 2",
            legal_name="Clinical Org 2 LLC",
            tax_id="TAX-CLN-2",
            address="20 Clinical Way",
            email="cln2@mediflow.com",
            phone_number="+998901112202",
        )
        self.hosp1 = Hospital.objects.create(
            organization=self.org1,
            name="Clinical Hospital 1",
            code="CH-01",
            address="10 Clinical Way",
            city="Tashkent",
            phone_number="+998901112203",
            email="ch1@mediflow.com",
        )
        self.hosp2 = Hospital.objects.create(
            organization=self.org2,
            name="Clinical Hospital 2",
            code="CH-02",
            address="20 Clinical Way",
            city="Samarkand",
            phone_number="+998901112204",
            email="ch2@mediflow.com",
        )

    def test_patient_creation_and_auto_mrn_generation(self):
        patient = Patient.objects.create(
            first_name="John",
            last_name="Doe",
            dob=date(1990, 5, 15),
            gender=Patient.Gender.MALE,
            blood_type=Patient.BloodType.O_POS,
            phone_number="+998901234567",
            email="john.doe@example.com",
            organization=self.org1,
            primary_hospital=self.hosp1,
        )
        self.assertTrue(patient.medical_record_number.startswith("MRN-"))
        self.assertEqual(patient.full_name, "John Doe")
        self.assertEqual(str(patient), f"John Doe ({patient.medical_record_number})")
        self.assertEqual(patient.status, Patient.Status.ACTIVE)

    def test_future_dob_validation_fails(self):
        future_date = date.today() + timedelta(days=1)
        patient = Patient(
            first_name="Future",
            last_name="Baby",
            dob=future_date,
            gender=Patient.Gender.FEMALE,
            phone_number="+998901234568",
        )
        with self.assertRaises(ValidationError):
            patient.full_clean()

    def test_primary_hospital_mismatched_organization_clean_fails(self):
        patient = Patient(
            first_name="Jane",
            last_name="Smith",
            dob=date(1985, 2, 20),
            phone_number="+998901234569",
            organization=self.org1,
            primary_hospital=self.hosp2,  # belongs to org2!
        )
        with self.assertRaises(ValidationError):
            patient.clean()

    def test_patient_allergy_and_medical_history_relations(self):
        patient = Patient.objects.create(
            first_name="Alice",
            last_name="Wonderland",
            dob=date(1995, 8, 10),
            phone_number="+998901234570",
            organization=self.org1,
            primary_hospital=self.hosp1,
        )

        allergy = PatientAllergy.objects.create(
            patient=patient,
            allergen="Penicillin",
            severity=PatientAllergy.Severity.SEVERE,
            reaction="Anaphylactic shock",
        )
        self.assertEqual(str(allergy), "Alice Wonderland - Penicillin (Severe)")
        self.assertEqual(patient.allergies.count(), 1)

        history = PatientMedicalHistory.objects.create(
            patient=patient,
            condition_name="Type 1 Diabetes",
            category=PatientMedicalHistory.Category.CHRONIC,
            is_chronic=True,
            diagnosis_date=date(2010, 3, 1),
        )
        self.assertEqual(str(history), "Alice Wonderland - Type 1 Diabetes (Chronic Medical Condition)")
        self.assertEqual(patient.medical_histories.count(), 1)

    def test_admission_and_bed_history_models(self):
        dept = Department.objects.create(hospital=self.hosp1, name="Internal Medicine", code="IMED")
        doctor_user = User.objects.create_user(
            email="dr.house@mediflow.com", phone_number="+998901112299", full_name="Gregory House",
            password="StrongPassword123!", role=User.Role.DOCTOR, is_active=True,
        )
        staff = StaffProfile.objects.create(
            user=doctor_user, organization=self.org1, hospital=self.hosp1, department=dept,
            employee_id="MED-01", hire_date=date(2024, 1, 1),
        )
        doctor = DoctorProfile.objects.create(
            staff_profile=staff, specialization="Diagnostician",
            years_of_experience=20, consultation_fee=Decimal("300.00"),
            license_number="LIC-HOUSE-1", license_expiry_date=date(2030, 1, 1),
        )
        patient = Patient.objects.create(
            first_name="Robert", last_name="Chase", dob=date(1979, 2, 12),
            phone_number="+998901112288", organization=self.org1, primary_hospital=self.hosp1,
        )
        ward = Ward.objects.create(hospital=self.hosp1, department=dept, name="Medical Ward A", code="MWA", floor=2)
        room = Room.objects.create(ward=ward, room_number="201", daily_rate=Decimal("150.00"))
        bed = Bed.objects.create(room=room, bed_number="201-A", status=Bed.BedStatus.AVAILABLE)

        # 1. Valid admission creation
        admission = Admission.objects.create(
            patient=patient,
            hospital=self.hosp1,
            department=dept,
            admitting_doctor=doctor,
            ward=ward,
            room=room,
            bed=bed,
            admission_type=Admission.AdmissionType.EMERGENCY,
            admission_reason="Acute Respiratory Distress",
            admitted_at=timezone.now() - timedelta(days=2),
        )
        self.assertTrue(admission.admission_number.startswith("ADM-"))
        self.assertEqual(admission.status, Admission.Status.ADMITTED)
        self.assertEqual(admission.total_stay_days, 2)
        self.assertEqual(admission.estimated_room_charges, Decimal("300.00"))

        # 2. Hierarchy validation: Bed belonging to another room fails
        other_room = Room.objects.create(ward=ward, room_number="202", daily_rate=Decimal("150.00"))
        invalid_admission = Admission(
            patient=patient,
            hospital=self.hosp1,
            department=dept,
            admitting_doctor=doctor,
            ward=ward,
            room=other_room,  # mismatch with bed!
            bed=bed,
            admission_reason="Test Mismatch",
        )
        with self.assertRaises(ValidationError) as ctx:
            invalid_admission.clean()
        self.assertIn("bed", str(ctx.exception))

        # 3. Discharge validation: discharged status requires summary
        admission.status = Admission.Status.DISCHARGED
        admission.discharge_summary = ""
        with self.assertRaises(ValidationError) as ctx:
            admission.clean()
        self.assertIn("discharge_summary", str(ctx.exception))

    def test_check_in_queue_model(self):
        dept = Department.objects.create(hospital=self.hosp1, name="Cardiology", code="CARD")
        patient = Patient.objects.create(
            first_name="James", last_name="Wilson", dob=date(1975, 4, 1),
            phone_number="+998901112277", organization=self.org1, primary_hospital=self.hosp1,
        )
        queue_entry = CheckInQueue.objects.create(
            patient=patient,
            hospital=self.hosp1,
            department=dept,
            priority=CheckInQueue.Priority.URGENT,
            triage_notes="Severe chest pain",
        )
        self.assertTrue(queue_entry.ticket_number.startswith("CARD-"))
        self.assertEqual(queue_entry.status, CheckInQueue.Status.WAITING)
        self.assertGreaterEqual(queue_entry.waiting_duration_minutes, 0)
        self.assertIn("James Wilson", str(queue_entry))



class PatientAPIPrivacyAndScopingTests(APITestCase):
    def setUp(self):
        self.password = "StrongPassword123!"

        # Organization 1 & Hospital 1
        self.org1 = Organization.objects.create(
            name="Org One", legal_name="Org One LLC", tax_id="TAX-1",
            address="1 St", email="org1@test.com", phone_number="+998900000001",
        )
        self.hosp1 = Hospital.objects.create(
            organization=self.org1, name="Hosp One", code="H-01",
            address="1 St", city="Tashkent", phone_number="+998900000002", email="h1@test.com",
        )

        # Organization 2 (Tenant isolation test)
        self.org2 = Organization.objects.create(
            name="Org Two", legal_name="Org Two LLC", tax_id="TAX-2",
            address="2 St", email="org2@test.com", phone_number="+998900000003",
        )
        self.hosp2 = Hospital.objects.create(
            organization=self.org2, name="Hosp Two", code="H-02",
            address="2 St", city="Samarkand", phone_number="+998900000004", email="h2@test.com",
        )

        # Staff Users in Org 1
        self.doctor = User.objects.create_user(
            email="doc@org1.com", phone_number="+998900000010", full_name="Dr. Gregory",
            password=self.password, role=User.Role.DOCTOR, is_active=True,
        )
        StaffProfile.objects.create(
            user=self.doctor, organization=self.org1, hospital=self.hosp1,
            employee_id="DOC-1", hire_date=date(2024, 1, 1),
        )

        self.receptionist = User.objects.create_user(
            email="reception@org1.com", phone_number="+998900000011", full_name="Pam Beesly",
            password=self.password, role=User.Role.RECEPTIONIST, is_active=True,
        )
        StaffProfile.objects.create(
            user=self.receptionist, organization=self.org1, hospital=self.hosp1,
            employee_id="REC-1", hire_date=date(2024, 1, 1),
        )

        self.pharmacist = User.objects.create_user(
            email="pharm@org1.com", phone_number="+998900000012", full_name="Walter White",
            password=self.password, role=User.Role.PHARMACIST, is_active=True,
        )
        StaffProfile.objects.create(
            user=self.pharmacist, organization=self.org1, hospital=self.hosp1,
            employee_id="PHARM-1", hire_date=date(2024, 1, 1),
        )

        self.accountant = User.objects.create_user(
            email="accountant@org1.com", phone_number="+998900000013", full_name="Oscar Martinez",
            password=self.password, role=User.Role.ACCOUNTANT, is_active=True,
        )
        StaffProfile.objects.create(
            user=self.accountant, organization=self.org1, hospital=self.hosp1,
            employee_id="ACC-1", hire_date=date(2024, 1, 1),
        )

        # Patients: Patient 1 in Org 1, Patient 2 in Org 2
        self.patient1 = Patient.objects.create(
            first_name="Bruce", last_name="Wayne", dob=date(1980, 2, 19),
            gender=Patient.Gender.MALE, blood_type=Patient.BloodType.O_NEG,
            phone_number="+998901234001", email="bruce@wayne.com", address="Wayne Manor 100",
            city="Gotham", emergency_contact_name="Alfred", emergency_contact_phone="+998901234999",
            emergency_contact_relation="Butler", organization=self.org1, primary_hospital=self.hosp1,
        )
        PatientAllergy.objects.create(
            patient=self.patient1, allergen="Latex", severity=PatientAllergy.Severity.MODERATE,
            reaction="Skin rash",
        )
        PatientMedicalHistory.objects.create(
            patient=self.patient1, condition_name="Multiple Contusions", is_chronic=False,
            diagnosis_date=date(2024, 5, 10),
        )

        self.patient2 = Patient.objects.create(
            first_name="Clark", last_name="Kent", dob=date(1982, 6, 18),
            gender=Patient.Gender.MALE, blood_type=Patient.BloodType.AB_POS,
            phone_number="+998901234002", email="clark@dailyplanet.com", address="Metropolis",
            city="Metropolis", organization=self.org2, primary_hospital=self.hosp2,
        )

    def test_multi_tenant_row_scoping_hides_other_organizations_patients(self):
        self.client.force_authenticate(user=self.doctor)
        res = self.client.get("/api/clinical/patients/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["count"], 1)
        self.assertEqual(res.data["results"][0]["first_name"], "Bruce")

        # Directly requesting Patient 2 (Org 2) returns 404 Not Found
        res_other = self.client.get(f"/api/clinical/patients/{self.patient2.pk}/")
        self.assertEqual(res_other.status_code, status.HTTP_404_NOT_FOUND)

    def test_doctor_sees_full_clinical_data(self):
        self.client.force_authenticate(user=self.doctor)
        res = self.client.get(f"/api/clinical/patients/{self.patient1.pk}/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        # Full clinical data present
        self.assertIn("blood_type", res.data)
        self.assertEqual(res.data["blood_type"], "O-")
        self.assertEqual(len(res.data["allergies"]), 1)
        self.assertEqual(res.data["allergies"][0]["allergen"], "Latex")
        self.assertEqual(len(res.data["medical_histories"]), 1)
        self.assertEqual(res.data["medical_histories"][0]["condition_name"], "Multiple Contusions")
        self.assertEqual(res.data["emergency_contact_name"], "Alfred")

    def test_receptionist_sees_demographics_with_allergy_flag_but_no_medical_histories(self):
        self.client.force_authenticate(user=self.receptionist)
        res = self.client.get(f"/api/clinical/patients/{self.patient1.pk}/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        # Demographics present
        self.assertEqual(res.data["first_name"], "Bruce")
        self.assertEqual(res.data["emergency_contact_name"], "Alfred")
        # Safety flag present
        self.assertEqual(res.data["has_allergies"], True)

        # Confidential medical data omitted
        self.assertNotIn("blood_type", res.data)
        self.assertNotIn("allergies", res.data)
        self.assertNotIn("medical_histories", res.data)

    def test_pharmacist_sees_allergies_and_blood_type_but_masks_emergency_contacts(self):
        self.client.force_authenticate(user=self.pharmacist)
        res = self.client.get(f"/api/clinical/patients/{self.patient1.pk}/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        # Medication safety fields present
        self.assertEqual(res.data["blood_type"], "O-")
        self.assertEqual(len(res.data["allergies"]), 1)
        self.assertEqual(res.data["allergies"][0]["allergen"], "Latex")

        # Irrelevant personal fields omitted
        self.assertNotIn("emergency_contact_name", res.data)
        self.assertNotIn("address", res.data)
        self.assertNotIn("medical_histories", res.data)

    def test_accountant_sees_billing_contact_only_with_all_medical_data_masked(self):
        self.client.force_authenticate(user=self.accountant)
        res = self.client.get(f"/api/clinical/patients/{self.patient1.pk}/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        # Billing identity fields present
        self.assertEqual(res.data["first_name"], "Bruce")
        self.assertEqual(res.data["phone_number"], "+998901234001")
        self.assertEqual(res.data["city"], "Gotham")

        # All medical data masked
        self.assertNotIn("blood_type", res.data)
        self.assertNotIn("allergies", res.data)
        self.assertNotIn("medical_histories", res.data)
        self.assertNotIn("emergency_contact_name", res.data)

    def test_duplicate_patient_detection_blocks_registration(self):
        self.client.force_authenticate(user=self.receptionist)
        duplicate_payload = {
            "first_name": "Bruce",
            "last_name": "Wayne",
            "dob": "1980-02-19",
            "gender": "male",
            "phone_number": "+998901234001",
            "organization": str(self.org1.pk),
            "primary_hospital": str(self.hosp1.pk),
        }
        res = self.client.post("/api/clinical/patients/", duplicate_payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Duplicate patient detected", str(res.data))

    def test_clinical_subresource_permissions(self):
        # Accountant is forbidden from viewing patient allergies endpoint
        self.client.force_authenticate(user=self.accountant)
        res_allergy_acc = self.client.get("/api/clinical/allergies/")
        self.assertEqual(res_allergy_acc.status_code, status.HTTP_403_FORBIDDEN)

        # Receptionist is forbidden from viewing medical histories endpoint
        self.client.force_authenticate(user=self.receptionist)
        res_history_rec = self.client.get("/api/clinical/medical-histories/")
        self.assertEqual(res_history_rec.status_code, status.HTTP_403_FORBIDDEN)

        # Doctor can create an allergy record
        self.client.force_authenticate(user=self.doctor)
        allergy_payload = {
            "patient": str(self.patient1.pk),
            "allergen": "Aspirin",
            "severity": "mild",
            "reaction": "Mild hives",
        }
        res_create_allergy = self.client.post("/api/clinical/allergies/", allergy_payload, format="json")
        self.assertEqual(res_create_allergy.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res_create_allergy.data["allergen"], "Aspirin")


class Phase6CheckInAndAdmissionsAPITests(APITestCase):
    def setUp(self):
        self.password = "StrongPassword123!"

        # Organization 1 & Hospital 1
        self.org1 = Organization.objects.create(
            name="St. Jude Health", legal_name="St. Jude Health LLC", tax_id="TAX-SJ-1",
            address="100 Jude St", email="info@stjude.com", phone_number="+998901001001",
        )
        self.hosp1 = Hospital.objects.create(
            organization=self.org1, name="St. Jude Main", code="SJM-01",
            address="100 Jude St", city="Tashkent", phone_number="+998901001002", email="main@stjude.com",
        )
        self.dept1 = Department.objects.create(hospital=self.hosp1, name="General Medicine", code="GMED")

        # Organization 2
        self.org2 = Organization.objects.create(
            name="Apex Health", legal_name="Apex Health LLC", tax_id="TAX-APX-2",
            address="200 Apex Rd", email="info@apex.com", phone_number="+998901002001",
        )
        self.hosp2 = Hospital.objects.create(
            organization=self.org2, name="Apex Clinic", code="APX-01",
            address="200 Apex Rd", city="Samarkand", phone_number="+998901002002", email="clinic@apex.com",
        )
        self.dept2 = Department.objects.create(hospital=self.hosp2, name="Emergency Care", code="EMERG")

        # Doctor in Org 1
        self.doctor_user = User.objects.create_user(
            email="dr.meredith@stjude.com", phone_number="+998901001010", full_name="Dr. Meredith Grey",
            password=self.password, role=User.Role.DOCTOR, is_active=True,
        )
        self.doctor_staff = StaffProfile.objects.create(
            user=self.doctor_user, organization=self.org1, hospital=self.hosp1,
            department=self.dept1, employee_id="DOC-GREY", hire_date=date(2024, 1, 1),
        )
        self.doctor = DoctorProfile.objects.create(
            staff_profile=self.doctor_staff, specialization="General Surgery",
            years_of_experience=15, consultation_fee=Decimal("150.00"),
            license_number="LIC-GREY-1", license_expiry_date=date(2030, 1, 1),
        )

        # Receptionist in Org 1
        self.receptionist_user = User.objects.create_user(
            email="reception.jude@stjude.com", phone_number="+998901001011", full_name="Receptionist Jude",
            password=self.password, role=User.Role.RECEPTIONIST, is_active=True,
        )
        StaffProfile.objects.create(
            user=self.receptionist_user, organization=self.org1, hospital=self.hosp1,
            department=self.dept1, employee_id="REC-JUDE", hire_date=date(2024, 1, 1),
        )

        # Doctor in Org 2
        self.doctor_user_org2 = User.objects.create_user(
            email="dr.apex@apex.com", phone_number="+998901002010", full_name="Dr. Apex",
            password=self.password, role=User.Role.DOCTOR, is_active=True,
        )
        self.doctor_staff_org2 = StaffProfile.objects.create(
            user=self.doctor_user_org2, organization=self.org2, hospital=self.hosp2,
            department=self.dept2, employee_id="DOC-APX", hire_date=date(2024, 1, 1),
        )
        self.doctor_org2 = DoctorProfile.objects.create(
            staff_profile=self.doctor_staff_org2, specialization="Emergency Medicine",
            years_of_experience=8, consultation_fee=Decimal("120.00"),
            license_number="LIC-APX-1", license_expiry_date=date(2030, 1, 1),
        )

        # Patients
        self.patient1 = Patient.objects.create(
            first_name="George", last_name="O'Malley", dob=date(1980, 3, 3),
            gender=Patient.Gender.MALE, blood_type=Patient.BloodType.O_POS,
            phone_number="+998901001020", organization=self.org1, primary_hospital=self.hosp1,
        )
        self.patient2 = Patient.objects.create(
            first_name="Izzie", last_name="Stevens", dob=date(1982, 5, 5),
            gender=Patient.Gender.FEMALE, blood_type=Patient.BloodType.A_POS,
            phone_number="+998901001021", organization=self.org1, primary_hospital=self.hosp1,
        )
        self.patient_org2 = Patient.objects.create(
            first_name="Alex", last_name="Karev", dob=date(1978, 8, 8),
            gender=Patient.Gender.MALE, blood_type=Patient.BloodType.B_POS,
            phone_number="+998901002020", organization=self.org2, primary_hospital=self.hosp2,
        )

        # Physical Infrastructure: Ward, Room, Beds
        self.ward1 = Ward.objects.create(
            hospital=self.hosp1, department=self.dept1, name="Surgical Ward 3", code="SW-03", floor=3,
        )
        self.room1 = Room.objects.create(
            ward=self.ward1, room_number="301", daily_rate=Decimal("120.00"),
        )
        self.bed1 = Bed.objects.create(
            room=self.room1, bed_number="301-A", status=Bed.BedStatus.AVAILABLE,
        )
        self.bed2 = Bed.objects.create(
            room=self.room1, bed_number="301-B", status=Bed.BedStatus.AVAILABLE,
        )

    def test_walk_in_patient_check_in_creates_queue_entry(self):
        self.client.force_authenticate(user=self.receptionist_user)
        payload = {
            "patient": str(self.patient1.pk),
            "hospital": str(self.hosp1.pk),
            "department": str(self.dept1.pk),
            "doctor": str(self.doctor.pk),
            "priority": "urgent",
            "triage_notes": "High fever and abdominal discomfort",
        }
        res = self.client.post("/api/clinical/check-ins/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertTrue(res.data["ticket_number"].startswith("GMED-"))
        self.assertEqual(res.data["status"], "waiting")
        self.assertEqual(res.data["priority"], "urgent")
        self.assertEqual(res.data["patient_name"], "George O'Malley")

    def test_appointment_check_in_and_status_synchronization(self):
        # 1. Create an appointment
        start = timezone.now() + timedelta(days=1, hours=9)
        end = start + timedelta(minutes=30)
        appt = Appointment.objects.create(
            patient=self.patient1, doctor=self.doctor,
            hospital=self.hosp1, department=self.dept1,
            start_time=start, end_time=end,
            status=Appointment.Status.CONFIRMED, reason="Pre-op evaluation",
        )

        # 2. Receptionist checks in the patient with appointment linked
        self.client.force_authenticate(user=self.receptionist_user)
        payload = {
            "patient": str(self.patient1.pk),
            "appointment": str(appt.pk),
            "hospital": str(self.hosp1.pk),
            "department": str(self.dept1.pk),
            "doctor": str(self.doctor.pk),
            "priority": "routine",
        }
        res_checkin = self.client.post("/api/clinical/check-ins/", payload, format="json")
        self.assertEqual(res_checkin.status_code, status.HTTP_201_CREATED)
        entry_id = res_checkin.data["id"]

        appt.refresh_from_db()
        self.assertEqual(appt.status, Appointment.Status.CHECKED_IN)

        # 3. Nurse or Receptionist calls the patient
        res_call = self.client.post(f"/api/clinical/check-ins/{entry_id}/call/")
        self.assertEqual(res_call.status_code, status.HTTP_200_OK)
        self.assertEqual(res_call.data["status"], "called")

        # 4. Doctor starts consultation
        self.client.force_authenticate(user=self.doctor_user)
        res_start = self.client.post(f"/api/clinical/check-ins/{entry_id}/start-consultation/")
        self.assertEqual(res_start.status_code, status.HTTP_200_OK)
        self.assertEqual(res_start.data["status"], "with_doctor")

        appt.refresh_from_db()
        self.assertEqual(appt.status, Appointment.Status.IN_PROGRESS)

        # 5. Doctor completes consultation
        res_complete = self.client.post(f"/api/clinical/check-ins/{entry_id}/complete/")
        self.assertEqual(res_complete.status_code, status.HTTP_200_OK)
        self.assertEqual(res_complete.data["status"], "completed")

        appt.refresh_from_db()
        self.assertEqual(appt.status, Appointment.Status.COMPLETED)

    def test_live_queue_prioritization(self):
        self.client.force_authenticate(user=self.receptionist_user)

        # Routine patient arrives first
        self.client.post("/api/clinical/check-ins/", {
            "patient": str(self.patient1.pk),
            "hospital": str(self.hosp1.pk),
            "department": str(self.dept1.pk),
            "priority": "routine",
        }, format="json")

        # Emergency patient arrives second
        self.client.post("/api/clinical/check-ins/", {
            "patient": str(self.patient2.pk),
            "hospital": str(self.hosp1.pk),
            "department": str(self.dept1.pk),
            "priority": "emergency",
        }, format="json")

        res_queue = self.client.get(f"/api/clinical/check-ins/live-queue/?hospital={self.hosp1.pk}")
        self.assertEqual(res_queue.status_code, status.HTTP_200_OK)
        results = res_queue.data["results"] if "results" in res_queue.data else res_queue.data
        self.assertEqual(len(results), 2)
        # Emergency patient must be prioritized first
        self.assertEqual(results[0]["priority"], "emergency")
        self.assertEqual(results[0]["patient_name"], "Izzie Stevens")
        self.assertEqual(results[1]["priority"], "routine")
        self.assertEqual(results[1]["patient_name"], "George O'Malley")

    def test_inpatient_admission_concurrency_and_bed_assignment(self):
        self.client.force_authenticate(user=self.doctor_user)
        payload = {
            "patient": str(self.patient1.pk),
            "hospital": str(self.hosp1.pk),
            "department": str(self.dept1.pk),
            "admitting_doctor": str(self.doctor.pk),
            "ward": str(self.ward1.pk),
            "room": str(self.room1.pk),
            "bed": str(self.bed1.pk),
            "admission_type": "elective",
            "admission_reason": "Scheduled Appendectomy",
            "admitting_diagnosis": "Chronic Appendicitis",
        }
        res = self.client.post("/api/clinical/admissions/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertTrue(res.data["admission_number"].startswith("ADM-"))
        self.assertEqual(res.data["status"], "admitted")
        self.assertEqual(res.data["bed_number"], "301-A")

        # Bed status automatically updated to OCCUPIED
        self.bed1.refresh_from_db()
        self.assertEqual(self.bed1.status, Bed.BedStatus.OCCUPIED)

        # Bed history audit entry created
        admission_id = res.data["id"]
        histories = BedHistory.objects.filter(admission_id=admission_id)
        self.assertEqual(histories.count(), 1)
        self.assertEqual(histories.first().action, BedHistory.Action.INITIAL_ASSIGNMENT)

    def test_prevent_double_assignment_to_occupied_bed(self):
        # 1. Admit patient 1 to bed 1
        self.client.force_authenticate(user=self.doctor_user)
        payload1 = {
            "patient": str(self.patient1.pk),
            "hospital": str(self.hosp1.pk),
            "department": str(self.dept1.pk),
            "admitting_doctor": str(self.doctor.pk),
            "ward": str(self.ward1.pk),
            "room": str(self.room1.pk),
            "bed": str(self.bed1.pk),
            "admission_reason": "Patient 1 Admission",
        }
        res1 = self.client.post("/api/clinical/admissions/", payload1, format="json")
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)

        # 2. Attempt to admit patient 2 to the same bed
        payload2 = {
            "patient": str(self.patient2.pk),
            "hospital": str(self.hosp1.pk),
            "department": str(self.dept1.pk),
            "admitting_doctor": str(self.doctor.pk),
            "ward": str(self.ward1.pk),
            "room": str(self.room1.pk),
            "bed": str(self.bed1.pk),
            "admission_reason": "Patient 2 Admission Attempt",
        }
        res2 = self.client.post("/api/clinical/admissions/", payload2, format="json")
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("already occupied", str(res2.data))

    def test_transfer_patient_bed_and_bed_history_tracking(self):
        # 1. Admit patient 1 to bed 1
        self.client.force_authenticate(user=self.doctor_user)
        payload = {
            "patient": str(self.patient1.pk),
            "hospital": str(self.hosp1.pk),
            "department": str(self.dept1.pk),
            "admitting_doctor": str(self.doctor.pk),
            "ward": str(self.ward1.pk),
            "room": str(self.room1.pk),
            "bed": str(self.bed1.pk),
            "admission_reason": "Observation",
        }
        res = self.client.post("/api/clinical/admissions/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        adm_id = res.data["id"]

        # 2. Transfer patient to bed 2
        transfer_payload = {
            "target_ward": str(self.ward1.pk),
            "target_room": str(self.room1.pk),
            "target_bed": str(self.bed2.pk),
            "transfer_reason": "Requested bed near window",
        }
        res_transfer = self.client.post(f"/api/clinical/admissions/{adm_id}/transfer-bed/", transfer_payload, format="json")
        self.assertEqual(res_transfer.status_code, status.HTTP_200_OK)
        self.assertEqual(res_transfer.data["bed_number"], "301-B")

        # Bed statuses updated: bed1 is AVAILABLE, bed2 is OCCUPIED
        self.bed1.refresh_from_db()
        self.bed2.refresh_from_db()
        self.assertEqual(self.bed1.status, Bed.BedStatus.AVAILABLE)
        self.assertEqual(self.bed2.status, Bed.BedStatus.OCCUPIED)

        # Bed history tracks both entries
        histories = BedHistory.objects.filter(admission_id=adm_id).order_by('created_at')
        self.assertEqual(histories.count(), 2)
        initial_h, transfer_h = histories[0], histories[1]
        self.assertIsNotNone(initial_h.released_at)
        self.assertEqual(transfer_h.action, BedHistory.Action.TRANSFER)
        self.assertEqual(transfer_h.transfer_reason, "Requested bed near window")

    def test_discharge_workflow_releases_bed_and_computes_charges(self):
        self.client.force_authenticate(user=self.doctor_user)
        admission = Admission.objects.create(
            patient=self.patient1,
            hospital=self.hosp1,
            department=self.dept1,
            admitting_doctor=self.doctor,
            ward=self.ward1,
            room=self.room1,
            bed=self.bed1,
            admission_reason="Post-op recovery",
            admitted_at=timezone.now() - timedelta(days=3),
        )
        self.bed1.status = Bed.BedStatus.OCCUPIED
        self.bed1.save()

        # Discharge patient
        discharge_payload = {
            "discharge_summary": "Patient recovered with no complications. Vitals stable.",
            "discharge_disposition": "home",
            "discharge_instructions": "Take prescribed antibiotics for 5 days. Rest at home.",
        }
        res_discharge = self.client.post(f"/api/clinical/admissions/{admission.pk}/discharge/", discharge_payload, format="json")
        self.assertEqual(res_discharge.status_code, status.HTTP_200_OK)
        self.assertEqual(res_discharge.data["status"], "discharged")
        self.assertEqual(res_discharge.data["discharge_disposition"], "home")
        self.assertEqual(res_discharge.data["total_stay_days"], 3)
        # 3 days * $120.00 daily rate = $360.00
        self.assertEqual(Decimal(str(res_discharge.data["estimated_room_charges"])), Decimal("360.00"))

        # Bed is released
        self.bed1.refresh_from_db()
        self.assertEqual(self.bed1.status, Bed.BedStatus.AVAILABLE)

    def test_bed_occupancy_dashboard_metrics(self):
        # self.bed1 is OCCUPIED, self.bed2 is AVAILABLE
        self.bed1.status = Bed.BedStatus.OCCUPIED
        self.bed1.save()

        self.client.force_authenticate(user=self.doctor_user)
        res = self.client.get(f"/api/clinical/admissions/bed-occupancy/?hospital={self.hosp1.pk}")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["total_beds"], 2)
        self.assertEqual(res.data["occupied"], 1)
        self.assertEqual(res.data["available"], 1)
        self.assertEqual(res.data["occupancy_rate_percentage"], 50.0)

    def test_multi_tenant_isolation_on_admissions_and_check_ins(self):
        # Create an admission in Org 2
        ward_org2 = Ward.objects.create(
            hospital=self.hosp2, department=self.dept2, name="Apex Ward", code="AW-01", floor=1,
        )
        room_org2 = Room.objects.create(ward=ward_org2, room_number="101")
        bed_org2 = Bed.objects.create(room=room_org2, bed_number="101-A", status=Bed.BedStatus.OCCUPIED)
        adm_org2 = Admission.objects.create(
            patient=self.patient_org2,
            hospital=self.hosp2,
            department=self.dept2,
            admitting_doctor=self.doctor_org2,
            ward=ward_org2,
            room=room_org2,
            bed=bed_org2,
            admission_reason="Apex Inpatient Care",
        )

        # Doctor in Org 1 cannot see or retrieve admission in Org 2
        self.client.force_authenticate(user=self.doctor_user)
        res_list = self.client.get("/api/clinical/admissions/")
        self.assertEqual(res_list.status_code, status.HTTP_200_OK)
        ids = [item["id"] for item in res_list.data["results"]]
        self.assertNotIn(str(adm_org2.pk), ids)

        res_detail = self.client.get(f"/api/clinical/admissions/{adm_org2.pk}/")
        self.assertEqual(res_detail.status_code, status.HTTP_404_NOT_FOUND)


class Phase7EHRAndClinicalRecordsAPITests(APITestCase):
    def setUp(self):
        # Organization 1 (Medilink)
        self.org1 = Organization.objects.create(
            name="Medilink Health", legal_name="Medilink Health LLC",
            tax_id="TAX-MLH-01", address="10 Medilink Ave",
            phone_number="+998901230000", email="info@medilink.com",
        )
        self.hosp1 = Hospital.objects.create(
            organization=self.org1, name="Medilink Central Hospital", code="MCH",
            phone_number="+998901230010", email="hosp1@medilink.com",
            address="10 Medilink Ave", city="Tashkent",
        )
        self.dept1 = Department.objects.create(hospital=self.hosp1, name="Cardiology", code="CARD")

        # Clinical Doctor
        self.doctor_user = User.objects.create_user(
            email="dr.gregory@medilink.com", phone_number="+998901230001",
            full_name="Gregory House", password="Password123!",
            role=User.Role.DOCTOR, is_active=True,
        )
        self.doctor_staff = StaffProfile.objects.create(
            user=self.doctor_user, organization=self.org1, hospital=self.hosp1,
            department=self.dept1, employee_id="DOC-001", hire_date=date(2023, 1, 1),
        )
        self.doctor_profile = DoctorProfile.objects.create(
            staff_profile=self.doctor_staff,
            specialization="Cardiology",
            years_of_experience=10,
            consultation_fee=Decimal("120.00"),
            license_number="LIC-CARD-001",
            license_expiry_date=date(2030, 1, 1),
        )

        # Nurse
        self.nurse_user = User.objects.create_user(
            email="nurse.carol@medilink.com", phone_number="+998901230002",
            full_name="Carol Hathaway", password="Password123!",
            role=User.Role.NURSE, is_active=True,
        )
        self.nurse_staff = StaffProfile.objects.create(
            user=self.nurse_user, organization=self.org1, hospital=self.hosp1,
            department=self.dept1, employee_id="NUR-001", hire_date=date(2023, 1, 1),
        )

        # Non-clinical staff for RBAC tests
        self.accountant_user = User.objects.create_user(
            email="acc.bob@medilink.com", phone_number="+998901230003",
            full_name="Bob Balance", password="Password123!",
            role=User.Role.ACCOUNTANT, is_active=True,
        )
        self.pharmacist_user = User.objects.create_user(
            email="pharm.phil@medilink.com", phone_number="+998901230004",
            full_name="Phil Pill", password="Password123!",
            role=User.Role.PHARMACIST, is_active=True,
        )
        self.receptionist_user = User.objects.create_user(
            email="rec.rita@medilink.com", phone_number="+998901230005",
            full_name="Rita Desk", password="Password123!",
            role=User.Role.RECEPTIONIST, is_active=True,
        )

        # Patient in Org 1
        self.patient = Patient.objects.create(
            organization=self.org1, primary_hospital=self.hosp1,
            first_name="Arthur", last_name="Dent", dob=date(1980, 5, 12),
            gender=Patient.Gender.MALE, blood_type=Patient.BloodType.O_POS,
            phone_number="+998907778899",
        )

        # Organization 2 (Apex)
        self.org2 = Organization.objects.create(
            name="Apex Health", legal_name="Apex Health LLC",
            tax_id="TAX-APX-02", address="20 Apex Way",
            phone_number="+998908880000", email="info@apex.com",
        )
        self.hosp2 = Hospital.objects.create(
            organization=self.org2, name="Apex Memorial", code="APXM",
            phone_number="+998901230020", email="hosp2@apex.com",
            address="20 Apex Way", city="Samarkand",
        )
        self.dept2 = Department.objects.create(hospital=self.hosp2, name="Internal Medicine", code="IMED")
        self.doctor_user_org2 = User.objects.create_user(
            email="dr.apex@apex.com", phone_number="+998908880001",
            full_name="Apex Doctor", password="Password123!",
            role=User.Role.DOCTOR, is_active=True,
        )
        self.staff_org2 = StaffProfile.objects.create(
            user=self.doctor_user_org2, organization=self.org2, hospital=self.hosp2,
            department=self.dept2, employee_id="DOC-APX-01", hire_date=date(2023, 1, 1),
        )
        self.doctor_profile_org2 = DoctorProfile.objects.create(
            staff_profile=self.staff_org2,
            specialization="Internal Medicine",
            years_of_experience=8,
            consultation_fee=Decimal("110.00"),
            license_number="LIC-APX-001",
            license_expiry_date=date(2030, 1, 1),
        )
        self.patient_org2 = Patient.objects.create(
            organization=self.org2, primary_hospital=self.hosp2,
            first_name="Ford", last_name="Prefect", dob=date(1978, 3, 15),
            gender=Patient.Gender.MALE, blood_type=Patient.BloodType.A_POS,
            phone_number="+998909990011",
        )

    def test_encounter_creation_and_completion_lifecycle(self):
        """Task 7.1: Doctor creates clinical encounter and marks it completed."""
        self.client.force_authenticate(user=self.doctor_user)
        payload = {
            "patient": str(self.patient.pk),
            "doctor": str(self.doctor_profile.pk),
            "hospital": str(self.hosp1.pk),
            "department": str(self.dept1.pk),
            "encounter_type": Encounter.EncounterType.OUTPATIENT,
            "priority": Encounter.Priority.ROUTINE,
            "reason_for_visit": "Persistent chest tightness during exertion",
        }
        res_create = self.client.post("/api/clinical/encounters/", payload)
        self.assertEqual(res_create.status_code, status.HTTP_201_CREATED)
        encounter_id = res_create.data["id"]

        encounter = Encounter.objects.get(pk=encounter_id)
        self.assertEqual(encounter.status, Encounter.Status.IN_PROGRESS)
        self.assertIsNone(encounter.end_time)

        # Complete encounter
        res_complete = self.client.post(f"/api/clinical/encounters/{encounter_id}/complete/")
        self.assertEqual(res_complete.status_code, status.HTTP_200_OK)
        encounter.refresh_from_db()
        self.assertEqual(encounter.status, Encounter.Status.COMPLETED)
        self.assertIsNotNone(encounter.end_time)

    def test_clinical_soap_note_creation_and_signing(self):
        """Task 7.2: Doctor creates structured SOAP note and electronically signs it."""
        encounter = Encounter.objects.create(
            patient=self.patient, doctor=self.doctor_profile,
            hospital=self.hosp1, department=self.dept1,
            encounter_type=Encounter.EncounterType.OUTPATIENT,
        )

        self.client.force_authenticate(user=self.doctor_user)
        payload = {
            "encounter": str(encounter.pk),
            "patient": str(self.patient.pk),
            "note_type": ClinicalNote.NoteType.CONSULTATION,
            "chief_complaint": "Severe retrosternal chest pain radiating to left shoulder",
            "history_of_present_illness": "Patient reports pain started 2 hours ago after running upstairs.",
            "examination": "BP 145/90, HR 88 regular, heart sounds S1 S2 normal, no murmurs.",
            "assessment": "Likely stable angina pectoris, rule out acute coronary syndrome.",
            "plan": "Perform 12-lead ECG, troponin I level, prescribe sublingual nitroglycerin PRN.",
        }
        res_note = self.client.post("/api/clinical/clinical-notes/", payload)
        self.assertEqual(res_note.status_code, status.HTTP_201_CREATED)
        note_id = res_note.data["id"]

        note = ClinicalNote.objects.get(pk=note_id)
        self.assertEqual(note.author, self.doctor_user)
        self.assertFalse(note.is_signed)

        # Electronically sign the note
        res_sign = self.client.post(f"/api/clinical/clinical-notes/{note_id}/sign/")
        self.assertEqual(res_sign.status_code, status.HTTP_200_OK)
        note.refresh_from_db()
        self.assertTrue(note.is_signed)
        self.assertEqual(note.signed_by, self.doctor_user)
        self.assertIsNotNone(note.signed_at)

        # Attempting to sign again returns 400 Bad Request
        res_re_sign = self.client.post(f"/api/clinical/clinical-notes/{note_id}/sign/")
        self.assertEqual(res_re_sign.status_code, status.HTTP_400_BAD_REQUEST)

    def test_diagnosis_creation_icd10_and_resolution(self):
        """Task 7.3: Standardized ICD-10 diagnosis recording and condition resolution."""
        encounter = Encounter.objects.create(
            patient=self.patient, doctor=self.doctor_profile,
            hospital=self.hosp1, department=self.dept1,
        )

        self.client.force_authenticate(user=self.doctor_user)
        payload = {
            "encounter": str(encounter.pk),
            "patient": str(self.patient.pk),
            "code": "I20.9",
            "coding_system": "ICD-10",
            "description": "Angina pectoris, unspecified",
            "diagnosis_type": Diagnosis.DiagnosisType.PRIMARY,
            "status": Diagnosis.Status.ACTIVE,
            "notes": "Patient advised rest and nitrate therapy",
        }
        res_diag = self.client.post("/api/clinical/diagnoses/", payload)
        self.assertEqual(res_diag.status_code, status.HTTP_201_CREATED)
        diag_id = res_diag.data["id"]

        diagnosis = Diagnosis.objects.get(pk=diag_id)
        self.assertEqual(diagnosis.code, "I20.9")
        self.assertEqual(diagnosis.diagnosis_type, Diagnosis.DiagnosisType.PRIMARY)
        self.assertEqual(diagnosis.status, Diagnosis.Status.ACTIVE)
        self.assertIsNone(diagnosis.resolved_date)

        # Resolve condition
        res_resolve = self.client.post(f"/api/clinical/diagnoses/{diag_id}/resolve/")
        self.assertEqual(res_resolve.status_code, status.HTTP_200_OK)
        diagnosis.refresh_from_db()
        self.assertEqual(diagnosis.status, Diagnosis.Status.RESOLVED)
        self.assertIsNotNone(diagnosis.resolved_date)

    def test_vital_signs_recording_bmi_and_timeline(self):
        """Task 7.4: Vital signs tracking (temperature, BP, HR, RR, SpO2, weight, height, BMI)."""
        encounter = Encounter.objects.create(
            patient=self.patient, doctor=self.doctor_profile,
            hospital=self.hosp1, department=self.dept1,
        )

        self.client.force_authenticate(user=self.nurse_user)
        payload = {
            "patient": str(self.patient.pk),
            "encounter": str(encounter.pk),
            "temperature": "36.8",
            "heart_rate": 74,
            "systolic_bp": 120,
            "diastolic_bp": 80,
            "respiratory_rate": 16,
            "oxygen_saturation": "98.5",
            "weight": "72.00",
            "height": "178.00",
            "notes": "Patient seated, resting for 5 minutes prior to measurement",
        }
        res_vitals = self.client.post("/api/clinical/vitals/", payload)
        self.assertEqual(res_vitals.status_code, status.HTTP_201_CREATED)

        vital_id = res_vitals.data["id"]
        vital = VitalSign.objects.get(pk=vital_id)
        self.assertEqual(vital.measured_by, self.nurse_user)
        self.assertEqual(vital.blood_pressure, "120/80")
        # BMI = 72 / (1.78 ^ 2) = 22.72
        self.assertEqual(vital.bmi, 22.72)
        self.assertEqual(Decimal(str(res_vitals.data["temperature"])), Decimal("36.8"))

    def test_patient_medical_history_category_options(self):
        """Task 7.5: Categorized medical history (chronic, surgery, family, social, other)."""
        self.client.force_authenticate(user=self.doctor_user)
        payload = {
            "patient": str(self.patient.pk),
            "condition_name": "Coronary Artery Disease in Father",
            "category": PatientMedicalHistory.Category.FAMILY,
            "relationship": "Father",
            "diagnosis_date": "2015-06-10",
            "is_chronic": True,
            "notes": "Father suffered myocardial infarction at age 58",
        }
        res_med = self.client.post("/api/clinical/medical-histories/", payload)
        self.assertEqual(res_med.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res_med.data["category"], "family")
        self.assertEqual(res_med.data["category_display"], "Family Medical History")
        self.assertEqual(res_med.data["relationship"], "Father")

    def test_encounter_summary_endpoint(self):
        """EHR Encounter summary aggregates notes, diagnoses, and vitals."""
        encounter = Encounter.objects.create(
            patient=self.patient, doctor=self.doctor_profile,
            hospital=self.hosp1, department=self.dept1,
        )
        ClinicalNote.objects.create(
            encounter=encounter, patient=self.patient, author=self.doctor_user,
            chief_complaint="Chest pain",
        )
        Diagnosis.objects.create(
            encounter=encounter, patient=self.patient, code="I20.9",
            description="Angina pectoris",
        )
        VitalSign.objects.create(
            encounter=encounter, patient=self.patient, measured_by=self.nurse_user,
            temperature=Decimal("37.0"), systolic_bp=125, diastolic_bp=82,
        )

        self.client.force_authenticate(user=self.doctor_user)
        res = self.client.get(f"/api/clinical/encounters/{encounter.pk}/summary/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["clinical_notes_count"], 1)
        self.assertEqual(res.data["diagnoses_count"], 1)
        self.assertEqual(res.data["vital_signs_count"], 1)

    def test_rbac_strict_isolation_for_ehr_records(self):
        """
        Phase 20 & 27.4 Security Enforcement:
        - Doctor & Nurse -> Clinical records: 200/201 (YES)
        - Accountant -> Diagnosis, Clinical Notes, Encounters: 403 Forbidden (NO)
        - Pharmacist -> Diagnosis, Clinical Notes: 403 Forbidden (NO)
        - Receptionist -> Diagnosis, Clinical Notes: 403 Forbidden (NO)
        """
        encounter = Encounter.objects.create(
            patient=self.patient, doctor=self.doctor_profile,
            hospital=self.hosp1, department=self.dept1,
        )
        note = ClinicalNote.objects.create(
            encounter=encounter, patient=self.patient, author=self.doctor_user,
            chief_complaint="Confidential clinical notes",
        )
        diagnosis = Diagnosis.objects.create(
            encounter=encounter, patient=self.patient, code="I20.9",
            description="Angina pectoris",
        )
        vital = VitalSign.objects.create(
            encounter=encounter, patient=self.patient, measured_by=self.nurse_user,
            temperature=Decimal("36.6"),
        )

        # 1. Doctor has access
        self.client.force_authenticate(user=self.doctor_user)
        self.assertEqual(self.client.get("/api/clinical/encounters/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/clinical/clinical-notes/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/clinical/diagnoses/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/clinical/vitals/").status_code, status.HTTP_200_OK)

        # 2. Nurse has access
        self.client.force_authenticate(user=self.nurse_user)
        self.assertEqual(self.client.get("/api/clinical/diagnoses/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/clinical/vitals/").status_code, status.HTTP_200_OK)

        # 3. Accountant strictly denied access to clinical diagnoses, notes, encounters
        self.client.force_authenticate(user=self.accountant_user)
        self.assertEqual(self.client.get("/api/clinical/encounters/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/clinical/clinical-notes/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/clinical/diagnoses/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/clinical/vitals/").status_code, status.HTTP_403_FORBIDDEN)

        # 4. Pharmacist strictly denied access to diagnoses and clinical notes
        self.client.force_authenticate(user=self.pharmacist_user)
        self.assertEqual(self.client.get("/api/clinical/clinical-notes/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/clinical/diagnoses/").status_code, status.HTTP_403_FORBIDDEN)

        # 5. Receptionist strictly denied access to diagnoses and clinical notes
        self.client.force_authenticate(user=self.receptionist_user)
        self.assertEqual(self.client.get("/api/clinical/clinical-notes/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/clinical/diagnoses/").status_code, status.HTTP_403_FORBIDDEN)

    def test_multi_tenant_isolation_on_ehr_records(self):
        """Cross-organization isolation: Dr. House in Org 1 cannot view records in Org 2."""
        encounter_org2 = Encounter.objects.create(
            patient=self.patient_org2, doctor=self.doctor_profile_org2,
            hospital=self.hosp2, department=self.dept2,
            reason_for_visit="Apex confidential encounter",
        )
        note_org2 = ClinicalNote.objects.create(
            encounter=encounter_org2, patient=self.patient_org2,
            author=self.doctor_user_org2, chief_complaint="Org 2 complaint",
        )
        diagnosis_org2 = Diagnosis.objects.create(
            encounter=encounter_org2, patient=self.patient_org2,
            code="E11.9", description="Type 2 diabetes mellitus",
        )

        self.client.force_authenticate(user=self.doctor_user)

        # Detail fetch gives 404
        self.assertEqual(self.client.get(f"/api/clinical/encounters/{encounter_org2.pk}/").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.client.get(f"/api/clinical/clinical-notes/{note_org2.pk}/").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.client.get(f"/api/clinical/diagnoses/{diagnosis_org2.pk}/").status_code, status.HTTP_404_NOT_FOUND)

        # List fetch excludes foreign organization items
        res_list = self.client.get("/api/clinical/encounters/")
        self.assertEqual(res_list.status_code, status.HTTP_200_OK)
        ids = [item["id"] for item in res_list.data["results"]]
        self.assertNotIn(str(encounter_org2.pk), ids)


class Phase8MedicationAndPrescriptionAPITests(APITestCase):
    def setUp(self):
        # Organization 1 (Medilink)
        self.org1 = Organization.objects.create(
            name="Medilink Health", legal_name="Medilink Health LLC",
            tax_id="TAX-RX-01", address="10 Medilink Ave",
            phone_number="+998901230000", email="rx@medilink.com",
        )
        self.hosp1 = Hospital.objects.create(
            organization=self.org1, name="Medilink Central Hospital", code="MCH-RX",
            phone_number="+998901230010", email="hosp1.rx@medilink.com",
            address="10 Medilink Ave", city="Tashkent",
        )
        self.dept1 = Department.objects.create(hospital=self.hosp1, name="Internal Medicine", code="IMED-RX")

        # Doctor
        self.doctor_user = User.objects.create_user(
            email="dr.who@medilink.com", phone_number="+998901230011",
            full_name="Dr. Who", password="Password123!",
            role=User.Role.DOCTOR, is_active=True,
        )
        self.doctor_staff = StaffProfile.objects.create(
            user=self.doctor_user, organization=self.org1, hospital=self.hosp1,
            department=self.dept1, employee_id="DOC-RX-1", hire_date=date(2023, 1, 1),
        )
        self.doctor_profile = DoctorProfile.objects.create(
            staff_profile=self.doctor_staff, specialization="Internal Medicine",
            years_of_experience=12, consultation_fee=Decimal("100.00"),
            license_number="LIC-RX-001", license_expiry_date=date(2030, 1, 1),
        )

        # Pharmacist
        self.pharmacist_user = User.objects.create_user(
            email="pharm.alice@medilink.com", phone_number="+998901230012",
            full_name="Alice Dispenser", password="Password123!",
            role=User.Role.PHARMACIST, is_active=True,
        )
        self.pharmacist_staff = StaffProfile.objects.create(
            user=self.pharmacist_user, organization=self.org1, hospital=self.hosp1,
            department=self.dept1, employee_id="PHARM-RX-1", hire_date=date(2023, 1, 1),
        )

        # Nurse
        self.nurse_user = User.objects.create_user(
            email="nurse.jackie@medilink.com", phone_number="+998901230013",
            full_name="Jackie Peyton", password="Password123!",
            role=User.Role.NURSE, is_active=True,
        )
        self.nurse_staff = StaffProfile.objects.create(
            user=self.nurse_user, organization=self.org1, hospital=self.hosp1,
            department=self.dept1, employee_id="NUR-RX-1", hire_date=date(2023, 1, 1),
        )

        # Accountant and Receptionist for RBAC tests
        self.accountant_user = User.objects.create_user(
            email="acc.clara@medilink.com", phone_number="+998901230014",
            full_name="Clara Ledger", password="Password123!",
            role=User.Role.ACCOUNTANT, is_active=True,
        )
        self.receptionist_user = User.objects.create_user(
            email="rec.rose@medilink.com", phone_number="+998901230015",
            full_name="Rose Tyler", password="Password123!",
            role=User.Role.RECEPTIONIST, is_active=True,
        )

        # Patient & Encounter
        self.patient = Patient.objects.create(
            organization=self.org1, primary_hospital=self.hosp1,
            first_name="Rory", last_name="Williams", dob=date(1989, 7, 7),
            gender=Patient.Gender.MALE, blood_type=Patient.BloodType.B_POS,
            phone_number="+998901230016",
        )
        self.encounter = Encounter.objects.create(
            patient=self.patient, doctor=self.doctor_profile,
            hospital=self.hosp1, department=self.dept1,
            reason_for_visit="Bacterial respiratory infection",
        )

        # Medication Catalog (Forms & Units)
        self.form_tab = MedicationForm.objects.create(name="Tablet", code="TAB")
        self.form_syr = MedicationForm.objects.create(name="Syrup", code="SYR")
        self.form_inj = MedicationForm.objects.create(name="Injection", code="INJ")
        self.unit_mg = DosageUnit.objects.create(name="Milligram", symbol="mg")
        self.unit_ml = DosageUnit.objects.create(name="Milliliter", symbol="ml")

        self.med_amox = Medication.objects.create(
            name="Amoxil", generic_name="Amoxicillin", code="J01CA04",
            form=self.form_tab, strength="500mg", dosage_unit=self.unit_mg,
            route=Medication.Route.ORAL, manufacturer="GlaxoSmithKline",
        )
        self.med_para = Medication.objects.create(
            name="Panadol Syrup", generic_name="Paracetamol", code="N02BE01",
            form=self.form_syr, strength="120mg/5ml", dosage_unit=self.unit_mg,
            route=Medication.Route.ORAL, manufacturer="Haleon",
        )

        # Organization 2 (Apex)
        self.org2 = Organization.objects.create(
            name="Apex Health", legal_name="Apex Health LLC",
            tax_id="TAX-RX-02", address="20 Apex Way",
            phone_number="+998908880000", email="rx@apex.com",
        )
        self.hosp2 = Hospital.objects.create(
            organization=self.org2, name="Apex Memorial", code="APXM-RX",
            phone_number="+998908880010", email="hosp2.rx@apex.com",
            address="20 Apex Way", city="Samarkand",
        )
        self.dept2 = Department.objects.create(hospital=self.hosp2, name="Cardiology", code="CARD-RX")
        self.doctor_user_org2 = User.objects.create_user(
            email="dr.apex@apex.com", phone_number="+998908880011",
            full_name="Apex Physician", password="Password123!",
            role=User.Role.DOCTOR, is_active=True,
        )
        self.doctor_staff_org2 = StaffProfile.objects.create(
            user=self.doctor_user_org2, organization=self.org2, hospital=self.hosp2,
            department=self.dept2, employee_id="DOC-APX-RX", hire_date=date(2023, 1, 1),
        )
        self.doctor_profile_org2 = DoctorProfile.objects.create(
            staff_profile=self.doctor_staff_org2, specialization="Cardiology",
            years_of_experience=10, consultation_fee=Decimal("120.00"),
            license_number="LIC-APX-RX", license_expiry_date=date(2030, 1, 1),
        )
        self.patient_org2 = Patient.objects.create(
            organization=self.org2, primary_hospital=self.hosp2,
            first_name="Amy", last_name="Pond", dob=date(1989, 5, 5),
            gender=Patient.Gender.FEMALE, blood_type=Patient.BloodType.O_POS,
            phone_number="+998908880012",
        )
        self.encounter_org2 = Encounter.objects.create(
            patient=self.patient_org2, doctor=self.doctor_profile_org2,
            hospital=self.hosp2, department=self.dept2,
            reason_for_visit="Apex Consultation",
        )

    def test_medication_catalog_forms_units_and_medications(self):
        """Task 8.1: Master medication catalog retrieval, form filtering and dosage units."""
        self.client.force_authenticate(user=self.pharmacist_user)

        res_forms = self.client.get("/api/clinical/medication-forms/")
        self.assertEqual(res_forms.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(res_forms.data["results"]), 3)

        res_meds = self.client.get(f"/api/clinical/medications/?form={self.form_tab.pk}")
        self.assertEqual(res_meds.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res_meds.data["results"]), 1)
        self.assertEqual(res_meds.data["results"][0]["name"], "Amoxil")
        self.assertEqual(res_meds.data["results"][0]["form_name"], "Tablet")

    def test_prescription_creation_with_inline_items(self):
        """Task 8.2: Doctor creates prescription with inline medication items."""
        self.client.force_authenticate(user=self.doctor_user)
        payload = {
            "patient": str(self.patient.pk),
            "doctor": str(self.doctor_profile.pk),
            "encounter": str(self.encounter.pk),
            "notes": "Take full antibiotic course even if feeling better.",
            "items": [
                {
                    "medication": str(self.med_amox.pk),
                    "dose": "500mg",
                    "frequency": "TID (3 times a day)",
                    "duration": "7 days",
                    "quantity": 21,
                    "instructions": "Take with meals",
                },
                {
                    "medication": str(self.med_para.pk),
                    "dose": "10ml",
                    "frequency": "Q6H PRN (every 6 hours as needed)",
                    "duration": "3 days",
                    "quantity": 1,
                    "instructions": "For fever above 38.5C",
                },
            ],
        }
        res = self.client.post("/api/clinical/prescriptions/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        rx_id = res.data["id"]

        rx = Prescription.objects.get(pk=rx_id)
        self.assertTrue(rx.prescription_number.startswith("RX-"))
        self.assertEqual(rx.status, Prescription.Status.DRAFT)
        self.assertEqual(rx.items.count(), 2)

    def test_prescription_lifecycle_issue_and_cancellation(self):
        """Task 8.3: Prescription state machine transitions (DRAFT -> ISSUED -> CANCELLED)."""
        self.client.force_authenticate(user=self.doctor_user)

        # 1. Create draft prescription without items
        rx = Prescription.objects.create(
            patient=self.patient, doctor=self.doctor_profile,
            encounter=self.encounter,
        )

        # 2. Attempt to issue without items should fail
        res_issue_empty = self.client.post(f"/api/clinical/prescriptions/{rx.pk}/issue/")
        self.assertEqual(res_issue_empty.status_code, status.HTTP_400_BAD_REQUEST)

        # 3. Add an item and issue
        PrescriptionItem.objects.create(
            prescription=rx, medication=self.med_amox,
            dose="500mg", frequency="TID", duration="7 days", quantity=21,
        )
        res_issue = self.client.post(f"/api/clinical/prescriptions/{rx.pk}/issue/")
        self.assertEqual(res_issue.status_code, status.HTTP_200_OK)

        rx.refresh_from_db()
        self.assertEqual(rx.status, Prescription.Status.ISSUED)
        self.assertIsNotNone(rx.issued_at)
        self.assertIsNotNone(rx.expires_at)

        # 4. Cancel issued prescription with audit reason
        cancel_payload = {"reason": "Patient diagnosed with penicillin allergy, switching regimen."}
        res_cancel = self.client.post(f"/api/clinical/prescriptions/{rx.pk}/cancel/", cancel_payload)
        self.assertEqual(res_cancel.status_code, status.HTTP_200_OK)

        rx.refresh_from_db()
        self.assertEqual(rx.status, Prescription.Status.CANCELLED)
        self.assertEqual(rx.cancelled_by, self.doctor_user)
        self.assertIn("penicillin allergy", rx.cancellation_reason)

    def test_finalized_prescription_immutable_protections(self):
        """Task 8.4: Protect finalized prescription records from unauthorized modification."""
        rx = Prescription.objects.create(
            patient=self.patient, doctor=self.doctor_profile,
            encounter=self.encounter, status=Prescription.Status.ISSUED,
            issued_at=timezone.now(),
        )
        item = PrescriptionItem.objects.create(
            prescription=rx, medication=self.med_amox,
            dose="500mg", frequency="TID", duration="7 days", quantity=21,
        )

        self.client.force_authenticate(user=self.doctor_user)

        # Attempting to delete items from an ISSUED prescription is blocked
        res_del = self.client.delete(f"/api/clinical/prescription-items/{item.pk}/")
        self.assertEqual(res_del.status_code, status.HTTP_400_BAD_REQUEST)

        # Direct model save modification check
        rx.patient = self.patient_org2
        with self.assertRaises(ValidationError):
            rx.clean()

    def test_rbac_strict_isolation_for_prescriptions(self):
        """
        Phase 20 & 27.4 Security Enforcement:
        - Doctor: Can create and view prescriptions (YES)
        - Pharmacist: Can view prescriptions (YES, for dispensing), CANNOT create prescriptions (NO)
        - Nurse: Can view prescriptions (YES, for care administration), CANNOT create prescriptions (NO)
        - Accountant: CANNOT access prescriptions (403 Forbidden)
        - Receptionist: CANNOT access prescriptions (403 Forbidden)
        """
        rx = Prescription.objects.create(
            patient=self.patient, doctor=self.doctor_profile,
            encounter=self.encounter, status=Prescription.Status.ISSUED,
            issued_at=timezone.now(),
        )

        # 1. Doctor has full view & create access
        self.client.force_authenticate(user=self.doctor_user)
        self.assertEqual(self.client.get("/api/clinical/prescriptions/").status_code, status.HTTP_200_OK)

        # 2. Pharmacist can view eligible prescriptions (Task 11.1), but cannot create
        self.client.force_authenticate(user=self.pharmacist_user)
        self.assertEqual(self.client.get("/api/clinical/prescriptions/").status_code, status.HTTP_200_OK)
        res_pharm_post = self.client.post("/api/clinical/prescriptions/", {"patient": str(self.patient.pk)})
        self.assertEqual(res_pharm_post.status_code, status.HTTP_403_FORBIDDEN)

        # 3. Nurse can view prescriptions, but cannot create
        self.client.force_authenticate(user=self.nurse_user)
        self.assertEqual(self.client.get("/api/clinical/prescriptions/").status_code, status.HTTP_200_OK)
        res_nurse_post = self.client.post("/api/clinical/prescriptions/", {"patient": str(self.patient.pk)})
        self.assertEqual(res_nurse_post.status_code, status.HTTP_403_FORBIDDEN)

        # 4. Accountant strictly denied access to prescriptions
        self.client.force_authenticate(user=self.accountant_user)
        self.assertEqual(self.client.get("/api/clinical/prescriptions/").status_code, status.HTTP_403_FORBIDDEN)

        # 5. Receptionist strictly denied access to prescriptions
        self.client.force_authenticate(user=self.receptionist_user)
        self.assertEqual(self.client.get("/api/clinical/prescriptions/").status_code, status.HTTP_403_FORBIDDEN)

    def test_multi_tenant_isolation_on_prescriptions(self):
        """Multi-tenant isolation: Doctor in Org 1 cannot view prescriptions in Org 2."""
        rx_org2 = Prescription.objects.create(
            patient=self.patient_org2, doctor=self.doctor_profile_org2,
            encounter=self.encounter_org2, status=Prescription.Status.ISSUED,
            issued_at=timezone.now(),
        )

        self.client.force_authenticate(user=self.doctor_user)

        # Detail fetch returns 404
        res_detail = self.client.get(f"/api/clinical/prescriptions/{rx_org2.pk}/")
        self.assertEqual(res_detail.status_code, status.HTTP_404_NOT_FOUND)

        # List fetch excludes foreign organization prescriptions
        res_list = self.client.get("/api/clinical/prescriptions/")
        self.assertEqual(res_list.status_code, status.HTTP_200_OK)
        ids = [item["id"] for item in res_list.data["results"]]
        self.assertNotIn(str(rx_org2.pk), ids)



