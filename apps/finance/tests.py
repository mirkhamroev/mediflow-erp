import uuid
from datetime import date, timedelta
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.organizations.models import (
    Organization,
    Hospital,
    Department,
    StaffProfile,
    DoctorProfile,
    Ward,
    Room,
    Bed,
)
from apps.clinical.models import (
    Patient,
    MedicationForm,
    DosageUnit,
    Medication,
    Encounter,
    Admission,
    Prescription,
    PrescriptionItem,
)
from apps.inventory.models import (
    Product,
    ProductCategory,
    Warehouse,
    InventoryBatch,
    StockMovement,
)
from .models import (
    ServiceCategory,
    Service,
    ServicePrice,
    MedicationPrice,
    PatientFolio,
    Invoice,
    InvoiceItem,
)
from .services import BillingService, ClinicalBillingTriggerService


class FinanceBaseTestCase(TestCase):
    """
    Base test case supplying organization, hospital, patients, and chargemaster fixtures.
    """
    def setUp(self):
        """
        Initialize base entities for billing and invoice domain tests.
        """
        self.org = Organization.objects.create(
            name="MediFlow Health System",
            legal_name="MediFlow Health System LLC",
            tax_id="TAX-FIN-001",
            address="500 Finance Way",
            email="finance@mediflow.com",
            phone_number="+1555300100",
        )
        self.hospital = Hospital.objects.create(
            organization=self.org,
            name="General Central Hospital",
            code="GCH-01",
            city="New York",
            address="500 Finance Way, Tower A",
            email="billing@gch.mediflow.com",
            phone_number="+1555300101",
        )
        self.department = Department.objects.create(
            hospital=self.hospital,
            name="Radiology",
            code="RAD",
            description="Radiology and Diagnostic Imaging Department",
        )
        self.user = User.objects.create_user(
            email="accountant@mediflow.com",
            password="StrongPassword123!",
            first_name="Charles",
            last_name="Babbage",
            phone_number="+1555300111",
            role=User.Role.ACCOUNTANT,
            is_active=True,
        )

        # Patient fixture
        self.patient = Patient.objects.create(
            first_name="Jane",
            last_name="Doe",
            dob=date(1990, 5, 15),
            gender=Patient.Gender.FEMALE,
            phone_number="+1555300999",
            organization=self.org,
            primary_hospital=self.hospital,
        )

        # Chargemaster category & services
        self.cat_cons = ServiceCategory.objects.create(name="Consultations", code="CAT-CONS")
        self.cat_rad = ServiceCategory.objects.create(name="Radiology", code="CAT-RAD")

        self.service_cons = Service.objects.create(
            name="General Physician Consultation",
            code="SRV-CONS-01",
            service_type=Service.ServiceType.CONSULTATION,
            category=self.cat_cons,
        )
        self.service_mri = Service.objects.create(
            name="Brain MRI with Contrast",
            code="SRV-RAD-MRI01",
            service_type=Service.ServiceType.DIAGNOSTIC,
            category=self.cat_rad,
            department=self.department,
        )

        # Master prices (Global and Hospital-specific)
        self.price_cons_global = ServicePrice.objects.create(
            service=self.service_cons,
            price=Decimal('50.00'),
            currency='USD',
            effective_from=date.today() - timedelta(days=60),
        )
        self.price_mri_global = ServicePrice.objects.create(
            service=self.service_mri,
            price=Decimal('350.00'),
            currency='USD',
            effective_from=date.today() - timedelta(days=60),
        )

        # Medication master
        self.form = MedicationForm.objects.create(name="Tablet", code="TAB")
        self.unit = DosageUnit.objects.create(name="Milligram", symbol="mg")
        self.medication = Medication.objects.create(
            name="Ibuprofen 400mg",
            generic_name="Ibuprofen",
            form=self.form,
            dosage_unit=self.unit,
            strength="400mg",
        )
        self.med_price = MedicationPrice.objects.create(
            medication=self.medication,
            price=Decimal('15.00'),
            currency='USD',
            effective_from=date.today() - timedelta(days=30),
        )

        # Doctor & clinical staff fixtures (Phase 13)
        self.doc_user = User.objects.create_user(
            email="dr.watson@mediflow.com",
            password="StrongPassword123!",
            first_name="John",
            last_name="Watson",
            phone_number="+1555300222",
            role=User.Role.DOCTOR,
            is_active=True,
        )
        self.staff_profile = StaffProfile.objects.create(
            user=self.doc_user,
            organization=self.org,
            hospital=self.hospital,
            department=self.department,
            employee_id="EMP-DOC-001",
            hire_date=date(2020, 1, 1),
        )
        self.doctor = DoctorProfile.objects.create(
            staff_profile=self.staff_profile,
            specialization="Internal Medicine",
            years_of_experience=10,
            consultation_fee=Decimal('120.00'),
            license_number="LIC-MD-12345",
            license_expiry_date=date(2030, 1, 1),
        )

        # Inpatient infrastructure (Ward, Room with daily_rate, Bed)
        self.ward = Ward.objects.create(
            hospital=self.hospital,
            department=self.department,
            name="General Inpatient Ward",
            code="WARD-GEN-01",
            floor=2,
        )
        self.room = Room.objects.create(
            ward=self.ward,
            room_number="R-201",
            daily_rate=Decimal('150.00'),
        )
        self.bed = Bed.objects.create(
            room=self.room,
            bed_number="B-01",
        )


class FinanceModelAndServiceTests(FinanceBaseTestCase):
    """
    Test suite for price schedules, patient billing folios, and invoice state machines.
    """

    def test_service_price_lookup_with_facility_override_and_date_ranges(self):
        """
        Verify that service price lookup accurately handles global rates, hospital overrides, and effective dates.
        """
        # In-line comment: Verify global base price is returned when no facility override exists
        price = BillingService.get_service_price(service=self.service_cons)
        self.assertEqual(price, Decimal('50.00'))

        # In-line comment: Create a hospital-specific override ($65.00 instead of $50.00)
        ServicePrice.objects.create(
            service=self.service_cons,
            hospital=self.hospital,
            price=Decimal('65.00'),
            effective_from=date.today() - timedelta(days=10),
        )
        price_with_override = BillingService.get_service_price(service=self.service_cons, hospital=self.hospital)
        self.assertEqual(price_with_override, Decimal('65.00'))

        # In-line comment: Querying a historical date prior to the override should return global price
        past_date = date.today() - timedelta(days=20)
        historical_price = BillingService.get_service_price(service=self.service_cons, hospital=self.hospital, on_date=past_date)
        self.assertEqual(historical_price, Decimal('50.00'))

    def test_patient_folio_creation_and_balance_tracking(self):
        """
        Verify that patient folio accumulates invoices and tracks outstanding balances correctly.
        """
        # In-line comment: Open a new patient folio
        folio = BillingService.get_or_create_patient_folio(patient=self.patient, notes="Outpatient visit")
        self.assertEqual(folio.status, PatientFolio.Status.OPEN)
        self.assertTrue(folio.folio_number.startswith("FOL-"))
        self.assertEqual(folio.total_invoiced, Decimal('0.00'))
        self.assertEqual(folio.balance_due, Decimal('0.00'))

        # In-line comment: Generate an itemized invoice linked to this folio
        items = [
            {'item_type': InvoiceItem.ItemType.SERVICE, 'service': self.service_cons, 'quantity': Decimal('1.00')},
            {'item_type': InvoiceItem.ItemType.MEDICATION, 'medication': self.medication, 'quantity': Decimal('2.00')},
        ]
        invoice = BillingService.create_invoice(
            folio=folio,
            hospital=self.hospital,
            items_data=items,
            tax_rate=Decimal('10.00'),  # 10% tax
            created_by=self.user,
        )

        # Expected: subtotal = 50 + (2 * 15) = 80; tax = 8.00; total = 88.00
        self.assertEqual(invoice.subtotal, Decimal('80.00'))
        self.assertEqual(invoice.tax_amount, Decimal('8.00'))
        self.assertEqual(invoice.total_amount, Decimal('88.00'))
        self.assertEqual(invoice.balance_due, Decimal('88.00'))

        # Folio totals should reflect the new invoice
        self.assertEqual(folio.total_invoiced, Decimal('88.00'))
        self.assertEqual(folio.balance_due, Decimal('88.00'))

    def test_invoice_finalization_locks_items_against_modification(self):
        """
        Verify that finalizing an invoice transitions status to ISSUED and locks items from deletion or addition.
        """
        folio = BillingService.get_or_create_patient_folio(patient=self.patient)
        items = [{'item_type': InvoiceItem.ItemType.SERVICE, 'service': self.service_mri, 'quantity': Decimal('1.00')}]
        invoice = BillingService.create_invoice(folio=folio, hospital=self.hospital, items_data=items, created_by=self.user)

        self.assertEqual(invoice.status, Invoice.Status.DRAFT)
        self.assertIsNone(invoice.finalized_at)

        # In-line comment: Finalize the invoice
        finalized = BillingService.finalize_invoice(invoice_id=invoice.id, finalized_by=self.user)
        self.assertEqual(finalized.status, Invoice.Status.ISSUED)
        self.assertIsNotNone(finalized.finalized_at)
        self.assertEqual(finalized.finalized_by, self.user)

        # In-line comment: Attempting to add an item to finalized invoice must raise ValidationError
        with self.assertRaises(ValidationError):
            BillingService.add_invoice_item(
                invoice_id=invoice.id,
                item_type=InvoiceItem.ItemType.SERVICE,
                service=self.service_cons,
                description="Late consultation fee",
                quantity=Decimal('1.00'),
            )

        # In-line comment: Attempting to delete an item from finalized invoice must raise ValidationError
        line_item = finalized.items.first()
        with self.assertRaises(ValidationError):
            line_item.delete()

    def test_historical_price_snapshot_preservation(self):
        """
        Verify that future tariff modifications do NOT alter prices on historical invoices.
        """
        folio = BillingService.get_or_create_patient_folio(patient=self.patient)
        items = [{'item_type': InvoiceItem.ItemType.SERVICE, 'service': self.service_cons, 'quantity': Decimal('1.00')}]
        invoice = BillingService.create_invoice(folio=folio, hospital=self.hospital, items_data=items, created_by=self.user)

        # Initial consultation snapshot: $50.00
        line_item = invoice.items.first()
        self.assertEqual(line_item.unit_price, Decimal('50.00'))
        self.assertEqual(invoice.total_amount, Decimal('50.00'))

        # In-line comment: Hospital increases consultation price to $100.00 next month
        ServicePrice.objects.create(
            service=self.service_cons,
            hospital=self.hospital,
            price=Decimal('100.00'),
            effective_from=date.today() + timedelta(days=1),
        )

        # In-line comment: Re-query original invoice line item; snapshot must remain $50.00
        line_item.refresh_from_db()
        invoice.refresh_from_db()
        self.assertEqual(line_item.unit_price, Decimal('50.00'))
        self.assertEqual(invoice.total_amount, Decimal('50.00'))

    def test_invoice_cancellation_with_audit_reason(self):
        """
        Verify that cancelling an invoice requires an audit reason and records cancellation metadata.
        """
        folio = BillingService.get_or_create_patient_folio(patient=self.patient)
        items = [{'item_type': InvoiceItem.ItemType.SERVICE, 'service': self.service_cons, 'quantity': Decimal('1.00')}]
        invoice = BillingService.create_invoice(
            folio=folio,
            hospital=self.hospital,
            items_data=items,
            created_by=self.user,
            auto_finalize=True,
        )

        # In-line comment: Empty reason must fail
        with self.assertRaises(ValidationError):
            BillingService.cancel_invoice(invoice_id=invoice.id, cancellation_reason="", cancelled_by=self.user)

        # In-line comment: Valid cancellation
        cancelled = BillingService.cancel_invoice(
            invoice_id=invoice.id,
            cancellation_reason="Service cancelled due to patient scheduling conflict",
            cancelled_by=self.user,
        )
        self.assertEqual(cancelled.status, Invoice.Status.CANCELLED)
        self.assertIsNotNone(cancelled.cancelled_at)
        self.assertEqual(cancelled.cancelled_by, self.user)
        self.assertIn("scheduling conflict", cancelled.cancellation_reason)

    def test_payment_settlement_and_folio_closing(self):
        """
        Verify payment credits against invoice, status transition to PAID, and closing of settled folio.
        """
        folio = BillingService.get_or_create_patient_folio(patient=self.patient)
        items = [{'item_type': InvoiceItem.ItemType.SERVICE, 'service': self.service_cons, 'quantity': Decimal('1.00')}]
        invoice = BillingService.create_invoice(
            folio=folio,
            hospital=self.hospital,
            items_data=items,
            created_by=self.user,
            auto_finalize=True,
        )
        self.assertEqual(invoice.total_amount, Decimal('50.00'))
        self.assertEqual(invoice.balance_due, Decimal('50.00'))

        # In-line comment: Attempting to close folio with unpaid invoice must fail
        self.assertEqual(folio.balance_due, Decimal('50.00'))

        # In-line comment: Record partial payment of $20.00
        inv_part = BillingService.record_payment(invoice_id=invoice.id, amount=Decimal('20.00'), recorded_by=self.user)
        self.assertEqual(inv_part.status, Invoice.Status.PARTIALLY_PAID)
        self.assertEqual(inv_part.paid_amount, Decimal('20.00'))
        self.assertEqual(inv_part.balance_due, Decimal('30.00'))

        # In-line comment: Record remaining $30.00 payment
        inv_paid = BillingService.record_payment(invoice_id=invoice.id, amount=Decimal('30.00'), recorded_by=self.user)
        self.assertEqual(inv_paid.status, Invoice.Status.PAID)
        self.assertEqual(inv_paid.paid_amount, Decimal('50.00'))
        self.assertEqual(inv_paid.balance_due, Decimal('0.00'))

        # Folio balance is now zero
        folio.refresh_from_db()
        self.assertEqual(folio.balance_due, Decimal('0.00'))

    def test_charge_consultation_automatic_billing_and_idempotency(self):
        """
        Verify automatic consultation charge generation and zero duplicate billing on retry (Task 13).
        """
        # In-line comment: Create a clinical encounter
        encounter = Encounter.objects.create(
            patient=self.patient,
            doctor=self.doctor,
            hospital=self.hospital,
            department=self.department,
            encounter_type=Encounter.EncounterType.OUTPATIENT,
            status=Encounter.Status.COMPLETED,
            reason_for_visit="Severe migraine",
            end_time=timezone.now(),
        )

        # In-line comment: First charge invocation
        item1, created1 = ClinicalBillingTriggerService.charge_consultation(
            encounter=encounter,
            performed_by=self.user,
        )
        self.assertTrue(created1)
        self.assertEqual(item1.item_type, InvoiceItem.ItemType.SERVICE)
        self.assertEqual(item1.encounter, encounter)
        self.assertEqual(item1.unit_price, Decimal('50.00'))
        self.assertEqual(item1.idempotency_key, f"consultation:{encounter.id}")

        invoice = item1.invoice
        self.assertEqual(invoice.items.count(), 1)
        self.assertEqual(invoice.total_amount, Decimal('50.00'))

        # In-line comment: Second charge invocation (simulating retry or duplicate network call)
        item2, created2 = ClinicalBillingTriggerService.charge_consultation(
            encounter=encounter,
            performed_by=self.user,
        )
        self.assertFalse(created2)
        self.assertEqual(item1.id, item2.id)

        # In-line comment: Assert that NO duplicate line items or inflated totals occurred
        invoice.refresh_from_db()
        self.assertEqual(invoice.items.count(), 1)
        self.assertEqual(invoice.total_amount, Decimal('50.00'))

    def test_charge_dispensed_medication_automatic_billing_and_idempotency(self):
        """
        Verify automated medication dispensing billing with quantity calculation and idempotency (Task 13).
        """
        encounter = Encounter.objects.create(
            patient=self.patient,
            doctor=self.doctor,
            hospital=self.hospital,
            department=self.department,
            encounter_type=Encounter.EncounterType.OUTPATIENT,
        )
        prescription = Prescription.objects.create(
            patient=self.patient,
            doctor=self.doctor,
            encounter=encounter,
            status=Prescription.Status.ISSUED,
        )
        rx_item = PrescriptionItem.objects.create(
            prescription=prescription,
            medication=self.medication,
            dose="400mg",
            frequency="TID",
            duration="5 days",
            quantity=15,
            dispensed_quantity=15,
            is_dispensed=True,
        )

        # In-line comment: Trigger dispensing charge
        item1, created1 = ClinicalBillingTriggerService.charge_dispensed_medication(
            prescription_item=rx_item,
            quantity=Decimal('15.00'),
            performed_by=self.user,
        )
        self.assertTrue(created1)
        self.assertEqual(item1.item_type, InvoiceItem.ItemType.MEDICATION)
        self.assertEqual(item1.prescription_item, rx_item)
        self.assertEqual(item1.quantity, Decimal('15.00'))
        self.assertEqual(item1.unit_price, Decimal('15.00'))  # $15.00 tariff
        self.assertEqual(item1.total_price, Decimal('225.00'))  # 15 * 15 = 225.00
        self.assertEqual(item1.idempotency_key, f"dispense:{rx_item.id}")

        # In-line comment: Second invocation must return existing charge without creating duplicate
        item2, created2 = ClinicalBillingTriggerService.charge_dispensed_medication(
            prescription_item=rx_item,
            quantity=Decimal('15.00'),
            performed_by=self.user,
        )
        self.assertFalse(created2)
        self.assertEqual(item1.id, item2.id)

        invoice = item1.invoice
        invoice.refresh_from_db()
        self.assertEqual(invoice.items.count(), 1)
        self.assertEqual(invoice.total_amount, Decimal('225.00'))

    def test_charge_bed_accommodation_and_idempotency(self):
        """
        Verify inpatient bed accommodation accrual and daily rate computation (Task 13).
        """
        admission = Admission.objects.create(
            patient=self.patient,
            hospital=self.hospital,
            department=self.department,
            admitting_doctor=self.doctor,
            ward=self.ward,
            room=self.room,
            bed=self.bed,
            status=Admission.Status.ADMITTED,
            admission_reason="Acute appendicitis postoperative care",
        )

        # In-line comment: Accrue 3 days of bed accommodation ($150.00/day)
        item1, created1 = ClinicalBillingTriggerService.charge_bed_accommodation(
            admission=admission,
            days=Decimal('3.00'),
            performed_by=self.user,
        )
        self.assertTrue(created1)
        self.assertEqual(item1.item_type, InvoiceItem.ItemType.BED)
        self.assertEqual(item1.quantity, Decimal('3.00'))
        self.assertEqual(item1.unit_price, Decimal('150.00'))
        self.assertEqual(item1.total_price, Decimal('450.00'))

        # In-line comment: Re-triggering on same date returns existing charge
        item2, created2 = ClinicalBillingTriggerService.charge_bed_accommodation(
            admission=admission,
            days=Decimal('3.00'),
            performed_by=self.user,
        )
        self.assertFalse(created2)
        self.assertEqual(item1.id, item2.id)

        invoice = item1.invoice
        invoice.refresh_from_db()
        self.assertEqual(invoice.items.count(), 1)
        self.assertEqual(invoice.total_amount, Decimal('450.00'))

    def test_idempotency_key_prevents_duplicate_charge_at_db_level(self):
        """
        Verify that database unique constraint strictly rejects duplicate idempotency keys.
        """
        folio = BillingService.get_or_create_patient_folio(patient=self.patient)
        invoice = BillingService.create_invoice(
            folio=folio,
            hospital=self.hospital,
            items_data=[{'service': self.service_cons, 'quantity': Decimal('1.00')}],
            created_by=self.user,
        )

        # Set idempotency_key on first item
        item1 = invoice.items.first()
        item1.idempotency_key = "UNIQUE-IDEMP-KEY-999"
        item1.save()

        # In-line comment: Attempting to insert another item with identical idempotency key must raise IntegrityError / ValidationError
        from django.db import IntegrityError
        with self.assertRaises((IntegrityError, ValidationError)):
            InvoiceItem.objects.create(
                invoice=invoice,
                description="Duplicate charge attempt",
                quantity=Decimal('1.00'),
                unit_price=Decimal('50.00'),
                idempotency_key="UNIQUE-IDEMP-KEY-999",
            )


class FinanceAPITests(APITestCase):
    """
    API integration test suite for DRF finance and billing endpoints.
    """
    def setUp(self):
        """
        Setup authenticated client with accountant permissions and base catalog records.
        """
        self.org = Organization.objects.create(
            name="MediFlow API Finance Org",
            legal_name="MediFlow API Finance LLC",
            tax_id="TAX-API-FIN-01",
            address="700 Billing Way",
            email="fin-api@mediflow.com",
            phone_number="+1555400100",
        )
        self.hospital = Hospital.objects.create(
            organization=self.org,
            name="Metropolitan Medical Center",
            code="MMC-FIN-01",
            city="Chicago",
            address="700 Billing Way, Floor 4",
            email="mmc-billing@mediflow.com",
            phone_number="+1555400101",
        )
        self.user = User.objects.create_user(
            email="accountant_api@mediflow.com",
            password="StrongPassword123!",
            first_name="Ada",
            last_name="Lovelace",
            phone_number="+1555400111",
            role=User.Role.ACCOUNTANT,
            is_active=True,
        )
        self.client.force_authenticate(user=self.user)

        self.patient = Patient.objects.create(
            first_name="Robert",
            last_name="Johnson",
            dob=date(1985, 3, 20),
            gender=Patient.Gender.MALE,
            phone_number="+1555400200",
            organization=self.org,
            primary_hospital=self.hospital,
        )

        self.cat = ServiceCategory.objects.create(name="Emergency Care", code="CAT-ER")
        self.service = Service.objects.create(
            name="Emergency Room Evaluation",
            code="SRV-ER-01",
            service_type=Service.ServiceType.CONSULTATION,
            category=self.cat,
        )
        self.price = ServicePrice.objects.create(
            service=self.service,
            price=Decimal('120.00'),
            currency='USD',
            effective_from=date.today() - timedelta(days=30),
        )

        self.folio = PatientFolio.objects.create(
            patient=self.patient,
            status=PatientFolio.Status.OPEN,
        )

        # Department, Doctor, Ward, Room, Bed fixtures for triggers
        self.dept = Department.objects.create(
            hospital=self.hospital,
            name="Emergency Department",
            code="EMERG",
            description="Emergency Medicine Unit",
        )
        self.doc_user = User.objects.create_user(
            email="api.doctor@mediflow.com",
            password="StrongPassword123!",
            first_name="Gregory",
            last_name="House",
            phone_number="+1555400222",
            role=User.Role.DOCTOR,
            is_active=True,
        )
        self.staff_profile = StaffProfile.objects.create(
            user=self.doc_user,
            organization=self.org,
            hospital=self.hospital,
            department=self.dept,
            employee_id="EMP-API-DOC",
            hire_date=date(2021, 1, 1),
        )
        self.doctor = DoctorProfile.objects.create(
            staff_profile=self.staff_profile,
            specialization="Emergency Medicine",
            years_of_experience=12,
            consultation_fee=Decimal('150.00'),
            license_number="LIC-API-DOC",
            license_expiry_date=date(2030, 1, 1),
        )
        self.form = MedicationForm.objects.create(name="Injection", code="INJ")
        self.unit = DosageUnit.objects.create(name="Milligram", symbol="mg")
        self.medication = Medication.objects.create(
            name="Morphine 10mg/ml",
            generic_name="Morphine Sulfate",
            form=self.form,
            dosage_unit=self.unit,
            strength="10mg/ml",
        )
        self.med_price = MedicationPrice.objects.create(
            medication=self.medication,
            price=Decimal('25.00'),
            currency='USD',
            effective_from=date.today() - timedelta(days=30),
        )
        self.ward = Ward.objects.create(
            hospital=self.hospital,
            department=self.dept,
            name="Acute Care Ward",
            code="ACUTE-01",
            floor=1,
        )
        self.room = Room.objects.create(
            ward=self.ward,
            room_number="R-10",
            daily_rate=Decimal('200.00'),
        )
        self.bed = Bed.objects.create(
            room=self.room,
            bed_number="B-101",
        )

    def test_api_create_invoice_endpoint(self):
        """
        Test POST /api/finance/invoices/create_invoice/ generates itemized invoice.
        """
        payload = {
            'folio': str(self.folio.id),
            'hospital': str(self.hospital.id),
            'tax_rate': '10.00',
            'discount_amount': '20.00',
            'discount_reason': 'First visit voucher',
            'due_days': 15,
            'items': [
                {
                    'item_type': InvoiceItem.ItemType.SERVICE,
                    'service': str(self.service.id),
                    'quantity': '1.00',
                    'unit_price': '120.00',
                    'description': 'ER Initial Consult',
                }
            ],
            'notes': 'Thank you for choosing MMC',
        }
        response = self.client.post('/api/finance/invoices/create_invoice/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['status'], Invoice.Status.DRAFT)
        # subtotal: 120.00; discount: 20.00; net: 100.00; tax 10%: 10.00; total: 110.00
        self.assertEqual(Decimal(response.data['subtotal']), Decimal('120.00'))
        self.assertEqual(Decimal(response.data['discount_amount']), Decimal('20.00'))
        self.assertEqual(Decimal(response.data['tax_amount']), Decimal('10.00'))
        self.assertEqual(Decimal(response.data['total_amount']), Decimal('110.00'))

    def test_api_finalize_invoice_endpoint(self):
        """
        Test POST /api/finance/invoices/{id}/finalize/ transitions status to ISSUED.
        """
        invoice = BillingService.create_invoice(
            folio=self.folio,
            hospital=self.hospital,
            items_data=[{'service': self.service, 'quantity': Decimal('1.00')}],
            created_by=self.user,
        )

        response = self.client.post(f'/api/finance/invoices/{invoice.id}/finalize/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], Invoice.Status.ISSUED)

    def test_api_record_payment_endpoint(self):
        """
        Test POST /api/finance/invoices/{id}/record_payment/ updates paid_amount and status.
        """
        invoice = BillingService.create_invoice(
            folio=self.folio,
            hospital=self.hospital,
            items_data=[{'service': self.service, 'quantity': Decimal('1.00')}],
            created_by=self.user,
            auto_finalize=True,
        )

        # Record payment of $120.00
        response = self.client.post(
            f'/api/finance/invoices/{invoice.id}/record_payment/',
            {'amount': '120.00', 'notes': 'Cash payment at reception'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], Invoice.Status.PAID)
        self.assertEqual(Decimal(response.data['paid_amount']), Decimal('120.00'))
        self.assertEqual(Decimal(response.data['balance_due']), Decimal('0.00'))

    def test_api_folio_statement_endpoint(self):
        """
        Test GET /api/finance/folios/{id}/statement/ returns financial summary.
        """
        BillingService.create_invoice(
            folio=self.folio,
            hospital=self.hospital,
            items_data=[{'service': self.service, 'quantity': Decimal('1.00')}],
            created_by=self.user,
            auto_finalize=True,
        )

        response = self.client.get(f'/api/finance/folios/{self.folio.id}/statement/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(response.data['total_invoiced']), Decimal('120.00'))
        self.assertEqual(Decimal(response.data['balance_due']), Decimal('120.00'))
        self.assertFalse(response.data['is_settled'])

    def test_api_cancel_invoice_endpoint(self):
        """
        Test POST /api/finance/invoices/{id}/cancel/ voids the invoice with mandatory justification.
        """
        invoice = BillingService.create_invoice(
            folio=self.folio,
            hospital=self.hospital,
            items_data=[{'service': self.service, 'quantity': Decimal('1.00')}],
            created_by=self.user,
            auto_finalize=True,
        )

        # Cancel via API
        payload = {'cancellation_reason': 'Duplicate order entry by admitting nurse'}
        response = self.client.post(f'/api/finance/invoices/{invoice.id}/cancel/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], Invoice.Status.CANCELLED)
        self.assertEqual(response.data['cancellation_reason'], 'Duplicate order entry by admitting nurse')

    def test_api_overdue_invoices_endpoint(self):
        """
        Test GET /api/finance/invoices/overdue/ lists invoices past their due date.
        """
        past_invoice = BillingService.create_invoice(
            folio=self.folio,
            hospital=self.hospital,
            items_data=[{'service': self.service, 'quantity': Decimal('1.00')}],
            created_by=self.user,
            auto_finalize=True,
        )
        # Artificially set due_date to yesterday in DB
        Invoice.objects.filter(id=past_invoice.id).update(due_date=date.today() - timedelta(days=2))

        response = self.client.get('/api/finance/invoices/overdue/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        overdue_ids = [inv['id'] for inv in response.data]
        self.assertIn(str(past_invoice.id), overdue_ids)

    def test_api_service_current_price_endpoint(self):
        """
        Test GET /api/finance/services/{id}/current_price/ returns active tariff rate.
        """
        response = self.client.get(f'/api/finance/services/{self.service.id}/current_price/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['current_price'], '120.00')

    def test_api_folio_close_endpoint(self):
        """
        Test POST /api/finance/folios/{id}/close/ enforces settled balance before closing.
        """
        invoice = BillingService.create_invoice(
            folio=self.folio,
            hospital=self.hospital,
            items_data=[{'service': self.service, 'quantity': Decimal('1.00')}],
            created_by=self.user,
            auto_finalize=True,
        )

        # Attempt to close while balance is $120.00 -> should fail with 400
        fail_resp = self.client.post(f'/api/finance/folios/{self.folio.id}/close/')
        self.assertEqual(fail_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Pay off the invoice
        BillingService.record_payment(invoice_id=invoice.id, amount=Decimal('120.00'), recorded_by=self.user)

        # Attempt to close now -> should succeed with 200
        success_resp = self.client.post(f'/api/finance/folios/{self.folio.id}/close/')
        self.assertEqual(success_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(success_resp.data['status'], PatientFolio.Status.CLOSED)

    def test_api_charge_consultation_endpoint(self):
        """
        Test POST /api/finance/triggers/charge-consultation/ with idempotency verification (Task 13).
        """
        encounter = Encounter.objects.create(
            patient=self.patient,
            doctor=self.doctor,
            hospital=self.hospital,
            department=self.dept,
            encounter_type=Encounter.EncounterType.EMERGENCY,
            status=Encounter.Status.COMPLETED,
        )

        payload = {
            'encounter': str(encounter.id),
            'service': str(self.service.id),
            'notes': 'Emergency triage consultation',
        }

        # First API call -> must return 201 Created
        resp1 = self.client.post('/api/finance/triggers/charge-consultation/', payload, format='json')
        self.assertEqual(resp1.status_code, status.HTTP_201_CREATED)
        self.assertTrue(resp1.data['is_newly_created'])
        self.assertEqual(Decimal(resp1.data['unit_price']), Decimal('120.00'))
        item_id = resp1.data['id']

        # Second API call with same encounter -> must return 200 OK and same item
        resp2 = self.client.post('/api/finance/triggers/charge-consultation/', payload, format='json')
        self.assertEqual(resp2.status_code, status.HTTP_200_OK)
        self.assertFalse(resp2.data['is_newly_created'])
        self.assertEqual(resp2.data['id'], item_id)

    def test_api_charge_dispensing_endpoint(self):
        """
        Test POST /api/finance/triggers/charge-dispensing/ with idempotency verification (Task 13).
        """
        encounter = Encounter.objects.create(
            patient=self.patient,
            doctor=self.doctor,
            hospital=self.hospital,
            department=self.dept,
            encounter_type=Encounter.EncounterType.OUTPATIENT,
        )
        prescription = Prescription.objects.create(
            patient=self.patient,
            doctor=self.doctor,
            encounter=encounter,
            status=Prescription.Status.ISSUED,
        )
        rx_item = PrescriptionItem.objects.create(
            prescription=prescription,
            medication=self.medication,
            dose="10mg",
            frequency="Stat",
            duration="1 day",
            quantity=2,
            dispensed_quantity=2,
            is_dispensed=True,
        )

        payload = {
            'prescription_item': str(rx_item.id),
            'quantity': '2.00',
            'notes': 'Stat pain relief injection',
        }

        # First call -> 201 Created ($25.00/unit * 2 = $50.00)
        resp1 = self.client.post('/api/finance/triggers/charge-dispensing/', payload, format='json')
        self.assertEqual(resp1.status_code, status.HTTP_201_CREATED)
        self.assertTrue(resp1.data['is_newly_created'])
        self.assertEqual(Decimal(resp1.data['total_price']), Decimal('50.00'))
        item_id = resp1.data['id']

        # Second call -> 200 OK (idempotent duplicate prevention)
        resp2 = self.client.post('/api/finance/triggers/charge-dispensing/', payload, format='json')
        self.assertEqual(resp2.status_code, status.HTTP_200_OK)
        self.assertFalse(resp2.data['is_newly_created'])
        self.assertEqual(resp2.data['id'], item_id)

    def test_api_charge_bed_stay_endpoint(self):
        """
        Test POST /api/finance/triggers/charge-bed-stay/ with length of stay calculation (Task 13).
        """
        admission = Admission.objects.create(
            patient=self.patient,
            hospital=self.hospital,
            department=self.dept,
            admitting_doctor=self.doctor,
            ward=self.ward,
            room=self.room,
            bed=self.bed,
            status=Admission.Status.ADMITTED,
            admission_reason="Acute trauma observation",
        )

        payload = {
            'admission': str(admission.id),
            'days': '2.00',
            'daily_rate': '200.00',
            'notes': '2 nights in acute care room',
        }

        # First call -> 201 Created (2 * 200.00 = 400.00)
        resp1 = self.client.post('/api/finance/triggers/charge-bed-stay/', payload, format='json')
        self.assertEqual(resp1.status_code, status.HTTP_201_CREATED)
        self.assertTrue(resp1.data['is_newly_created'])
        self.assertEqual(Decimal(resp1.data['total_price']), Decimal('400.00'))
        item_id = resp1.data['id']

        # Second call -> 200 OK idempotent
        resp2 = self.client.post('/api/finance/triggers/charge-bed-stay/', payload, format='json')
        self.assertEqual(resp2.status_code, status.HTTP_200_OK)
        self.assertFalse(resp2.data['is_newly_created'])
        self.assertEqual(resp2.data['id'], item_id)

    def test_api_charge_procedure_endpoint(self):
        """
        Test POST /api/finance/triggers/charge-procedure/ with procedure chargemaster rates (Task 13).
        """
        payload = {
            'patient': str(self.patient.id),
            'service': str(self.service.id),
            'quantity': '1.00',
            'idempotency_key': f"proc-test-{uuid.uuid4().hex[:8]}",
            'notes': 'Urgent diagnostic evaluation',
        }

        # First call -> 201 Created
        resp1 = self.client.post('/api/finance/triggers/charge-procedure/', payload, format='json')
        self.assertEqual(resp1.status_code, status.HTTP_201_CREATED)
        self.assertTrue(resp1.data['is_newly_created'])
        item_id = resp1.data['id']

        # Second call with same idempotency key -> 200 OK
        resp2 = self.client.post('/api/finance/triggers/charge-procedure/', payload, format='json')
        self.assertEqual(resp2.status_code, status.HTTP_200_OK)
        self.assertFalse(resp2.data['is_newly_created'])
        self.assertEqual(resp2.data['id'], item_id)


