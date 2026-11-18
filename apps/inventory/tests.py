from datetime import date, timedelta
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.organizations.models import Organization, Hospital, Department
from apps.clinical.models import MedicationForm, DosageUnit, Medication
from .models import (
    ProductCategory,
    Manufacturer,
    Supplier,
    Product,
    Warehouse,
    StorageLocation,
    InventoryBatch,
    StockMovement,
    TemperatureLog,
)
from .services import (
    StockMovementService,
    FEFOAllocationService,
    TemperatureMonitoringService,
)


class InventoryBaseTestCase(TestCase):
    """
    Base test case providing shared master fixtures for inventory domain tests.
    """
    def setUp(self):
        """
        Initialize organizations, hospitals, users, and pharmaceutical master catalog.
        """
        self.org = Organization.objects.create(
            name="MediFlow Central Health",
            legal_name="MediFlow Central Health Systems LLC",
            tax_id="TAX-INV-001",
            address="100 Hospital Boulevard",
            email="admin@mediflow-inv.com",
            phone_number="+1555100200",
        )
        self.hospital = Hospital.objects.create(
            organization=self.org,
            name="General Hospital Center",
            code="GHC-01",
            city="New York",
            address="100 Hospital Boulevard, Wing A",
            email="ghc@mediflow.com",
            phone_number="+1555100201",
        )
        self.department = Department.objects.create(
            hospital=self.hospital,
            name="Central Pharmacy",
            code="PHARM",
            description="Central Hospital Pharmacy Department",
        )
        self.user = User.objects.create_user(
            email="pharmacist@mediflow.com",
            password="StrongPassword123!",
            first_name="Alice",
            last_name="Smith",
            role=User.Role.PHARMACIST,
            is_active=True,
        )

        # Master catalog definitions
        self.category = ProductCategory.objects.create(
            name="Antibiotics",
            code="CAT-ABX",
            description="Broad-spectrum and targeted antibacterial agents",
        )
        self.manufacturer = Manufacturer.objects.create(
            name="Pfizer Global",
            code="MFR-PFZ",
            country="USA",
        )
        self.supplier = Supplier.objects.create(
            name="MedPharm Distribution",
            code="SUP-MEDPHARM",
            email="orders@medpharm.com",
        )

        # Clinical medication linkage
        self.form = MedicationForm.objects.create(name="Capsule", code="CAP")
        self.unit = DosageUnit.objects.create(name="Milligram", symbol="mg")
        self.clinical_med = Medication.objects.create(
            name="Amoxicillin 500mg",
            generic_name="Amoxicillin",
            code="ATC-J01CA04",
            form=self.form,
            dosage_unit=self.unit,
            strength="500mg",
        )

        # Inventory product
        self.product = Product.objects.create(
            name="Amoxicillin 500mg Capsules (Box of 20)",
            sku="AMX-500-20",
            barcode="7890123456789",
            product_type=Product.ProductType.MEDICATION,
            category=self.category,
            manufacturer=self.manufacturer,
            supplier=self.supplier,
            medication=self.clinical_med,
            unit_of_measure="box",
            reorder_level=20,
            target_stock=100,
            hospital=self.hospital,
        )

        # Warehouse and location
        self.main_pharmacy = Warehouse.objects.create(
            name="Inpatient Central Pharmacy",
            code="WH-MAIN-PHARM",
            warehouse_type=Warehouse.WarehouseType.PHARMACY,
            hospital=self.hospital,
            department=self.department,
            manager=self.user,
        )
        self.emergency_depot = Warehouse.objects.create(
            name="Emergency Room Pharmacy",
            code="WH-ER-DEPOT",
            warehouse_type=Warehouse.WarehouseType.EMERGENCY,
            hospital=self.hospital,
            manager=self.user,
        )
        self.shelf_a1 = StorageLocation.objects.create(
            warehouse=self.main_pharmacy,
            name="Shelf A-01",
            code="LOC-A01",
            aisle="A",
            shelf="1",
        )


class InventoryModelAndServiceTests(InventoryBaseTestCase):
    """
    Test suite verifying business rules, stock ledger operations,
    immutability guards, and FEFO allocation algorithms.
    """

    def test_inbound_batch_receipt_creates_batch_and_ledger_entry(self):
        """
        Verify that receiving a new batch increments physical stock and creates a RECEIPT ledger entry.
        """
        exp_date = date.today() + timedelta(days=365)
        # In-line comment: Call service to ingest initial batch of 50 boxes
        batch = StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.main_pharmacy,
            storage_location=self.shelf_a1,
            batch_number="LOT-2026-001",
            expiration_date=exp_date,
            quantity=50,
            purchase_price=Decimal('10.00'),
            selling_price=Decimal('15.00'),
            supplier=self.supplier,
            performed_by=self.user,
            reference_number="PO-1001",
        )

        self.assertEqual(batch.quantity, 50)
        self.assertEqual(batch.reserved_quantity, 0)
        self.assertEqual(batch.available_for_dispensing, 50)
        self.assertEqual(batch.status, InventoryBatch.Status.AVAILABLE)

        # In-line comment: Assert that immutable stock movement entry was recorded
        movement = StockMovement.objects.filter(batch=batch).first()
        self.assertIsNotNone(movement)
        self.assertEqual(movement.movement_type, StockMovement.MovementType.RECEIPT)
        self.assertEqual(movement.quantity, 50)
        self.assertEqual(movement.quantity_before, 0)
        self.assertEqual(movement.quantity_after, 50)
        self.assertEqual(movement.total_value, Decimal('500.00'))

    def test_cannot_receive_stock_with_past_expiration_date(self):
        """
        Verify that attempting to receive an expired batch is rejected with ValidationError.
        """
        past_date = date.today() - timedelta(days=1)
        # In-line comment: Assert ValidationError when expiration date is in the past
        with self.assertRaises(ValidationError):
            StockMovementService.create_batch_receipt(
                product=self.product,
                warehouse=self.main_pharmacy,
                batch_number="LOT-EXPIRED",
                expiration_date=past_date,
                quantity=10,
                performed_by=self.user,
            )

    def test_stock_transfer_between_warehouses(self):
        """
        Verify that transferring stock between warehouses moves inventory and creates paired ledger movements.
        """
        exp_date = date.today() + timedelta(days=300)
        batch = StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.main_pharmacy,
            batch_number="LOT-TR-01",
            expiration_date=exp_date,
            quantity=40,
            purchase_price=Decimal('12.00'),
            performed_by=self.user,
        )

        # In-line comment: Transfer 15 units from Main Pharmacy to Emergency Room Pharmacy
        dest_batch = StockMovementService.transfer_stock(
            batch_id=batch.id,
            destination_warehouse=self.emergency_depot,
            quantity=15,
            performed_by=self.user,
            reference_number="TR-9001",
        )

        batch.refresh_from_db()
        # In-line comment: Source batch quantity should decrease from 40 to 25
        self.assertEqual(batch.quantity, 25)
        # In-line comment: Destination batch should receive 15 units
        self.assertEqual(dest_batch.quantity, 15)
        self.assertEqual(dest_batch.warehouse, self.emergency_depot)

        # In-line comment: Check stock movement ledger entries for transfer
        movements = StockMovement.objects.filter(reference_number="TR-9001").order_by('quantity')
        self.assertEqual(movements.count(), 2)
        outbound, inbound = movements[0], movements[1]
        self.assertEqual(outbound.quantity, -15)
        self.assertEqual(inbound.quantity, 15)

    def test_stock_reservation_and_dispensing_lifecycle(self):
        """
        Verify clinical reservation, unreserved available stock calculations, and dispensing deduction.
        """
        exp_date = date.today() + timedelta(days=200)
        batch = StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.main_pharmacy,
            batch_number="LOT-RES-01",
            expiration_date=exp_date,
            quantity=30,
            performed_by=self.user,
        )

        # In-line comment: Reserve 10 units for a prescription
        StockMovementService.reserve_stock(
            batch_id=batch.id,
            quantity=10,
            performed_by=self.user,
            reference_number="RX-20261118-0001",
        )
        batch.refresh_from_db()
        self.assertEqual(batch.quantity, 30)  # Physical quantity remains unchanged
        self.assertEqual(batch.reserved_quantity, 10)
        self.assertEqual(batch.available_for_dispensing, 20)  # 30 - 10 = 20 available

        # In-line comment: Dispense the 10 pre-reserved units to the patient
        StockMovementService.dispense_stock(
            batch_id=batch.id,
            quantity=10,
            is_previously_reserved=True,
            performed_by=self.user,
            reference_number="RX-20261118-0001",
        )
        batch.refresh_from_db()
        self.assertEqual(batch.quantity, 20)  # Physical quantity deducted to 20
        self.assertEqual(batch.reserved_quantity, 0)  # Reservation cleared
        self.assertEqual(batch.available_for_dispensing, 20)

    def test_cannot_over_reserve_or_dispense_beyond_available_stock(self):
        """
        Verify that requesting more units than available raises ValidationError and prevents negative inventory.
        """
        exp_date = date.today() + timedelta(days=100)
        batch = StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.main_pharmacy,
            batch_number="LOT-LIMIT-01",
            expiration_date=exp_date,
            quantity=5,
            performed_by=self.user,
        )

        # In-line comment: Attempt to reserve 10 when only 5 exist
        with self.assertRaises(ValidationError):
            StockMovementService.reserve_stock(
                batch_id=batch.id,
                quantity=10,
                performed_by=self.user,
            )

        # In-line comment: Attempt to dispense 10 directly
        with self.assertRaises(ValidationError):
            StockMovementService.dispense_stock(
                batch_id=batch.id,
                quantity=10,
                is_previously_reserved=False,
                performed_by=self.user,
            )

    def test_stock_ledger_entries_are_strictly_immutable(self):
        """
        Verify that StockMovement records cannot be modified or deleted once saved.
        """
        exp_date = date.today() + timedelta(days=90)
        batch = StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.main_pharmacy,
            batch_number="LOT-IMMUTABLE",
            expiration_date=exp_date,
            quantity=10,
            performed_by=self.user,
        )

        movement = StockMovement.objects.filter(batch=batch).first()
        self.assertIsNotNone(movement)

        # In-line comment: Modifying fields and calling save() must raise ValidationError
        movement.quantity = 999
        with self.assertRaises(ValidationError):
            movement.save()

        # In-line comment: Calling delete() must raise ValidationError
        with self.assertRaises(ValidationError):
            movement.delete()

    def test_fefo_allocation_service_prioritizes_nearest_expiration_date(self):
        """
        Verify that FEFO allocation selects batches with the earliest expiration date first.
        """
        today = date.today()
        # In-line comment: Create three batches with different expiration dates
        # Batch A: Expires in 30 days, quantity 10
        batch_a = StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.main_pharmacy,
            batch_number="BATCH-A-30DAYS",
            expiration_date=today + timedelta(days=30),
            quantity=10,
            performed_by=self.user,
        )
        # Batch B: Expires in 180 days, quantity 20
        batch_b = StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.main_pharmacy,
            batch_number="BATCH-B-180DAYS",
            expiration_date=today + timedelta(days=180),
            quantity=20,
            performed_by=self.user,
        )
        # Batch C: Expires in 10 days, quantity 5 (Earliest expiration!)
        batch_c = StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.main_pharmacy,
            batch_number="BATCH-C-10DAYS",
            expiration_date=today + timedelta(days=10),
            quantity=5,
            performed_by=self.user,
        )

        # In-line comment: Request 12 units via FEFO allocation
        # Expected allocation: All 5 from Batch C (expires in 10d), then 7 from Batch A (expires in 30d)
        allocations = FEFOAllocationService.allocate_stock_fefo(
            product=self.product,
            required_quantity=12,
            warehouse=self.main_pharmacy,
            performed_by=self.user,
            reference_number="RX-FEFO-TEST",
            reserve_only=True,
        )

        self.assertEqual(len(allocations), 2)
        # First allocation must be Batch C
        self.assertEqual(allocations[0]['batch_number'], "BATCH-C-10DAYS")
        self.assertEqual(allocations[0]['quantity'], 5)

        # Second allocation must be Batch A
        self.assertEqual(allocations[1]['batch_number'], "BATCH-A-30DAYS")
        self.assertEqual(allocations[1]['quantity'], 7)

        batch_c.refresh_from_db()
        batch_a.refresh_from_db()
        self.assertEqual(batch_c.available_for_dispensing, 0)
        self.assertEqual(batch_a.available_for_dispensing, 3)

    def test_temperature_log_flags_out_of_range_and_finds_affected_batches(self):
        """
        Verify that recorded temperatures outside location thresholds flag breach and find affected batches.
        """
        # In-line comment: Configure cold-storage location (2°C to 8°C)
        cold_room = StorageLocation.objects.create(
            warehouse=self.main_pharmacy,
            name="Vaccine Fridge R-01",
            code="LOC-FRIDGE-01",
            is_temperature_controlled=True,
            target_min_temperature=Decimal('2.00'),
            target_max_temperature=Decimal('8.00'),
        )

        # Temperature-sensitive product (Insulin)
        insulin_prod = Product.objects.create(
            name="Insulin Glargine 100 IU/ml",
            sku="INS-GLAR-100",
            category=self.category,
            is_temperature_sensitive=True,
            min_temperature=Decimal('2.00'),
            max_temperature=Decimal('8.00'),
            hospital=self.hospital,
        )

        # Batch stored in the cold fridge
        insulin_batch = StockMovementService.create_batch_receipt(
            product=insulin_prod,
            warehouse=self.main_pharmacy,
            storage_location=cold_room,
            batch_number="LOT-INSULIN-01",
            expiration_date=date.today() + timedelta(days=200),
            quantity=25,
            performed_by=self.user,
        )

        # In-line comment: Normal reading within range (4.5°C)
        normal_log = TemperatureMonitoringService.log_temperature(
            warehouse=self.main_pharmacy,
            storage_location=cold_room,
            temperature=Decimal('4.50'),
            recorded_by=self.user,
        )
        self.assertFalse(normal_log.is_out_of_range)

        # In-line comment: Cold-chain breach reading (12.5°C > 8.0°C)
        breach_log = TemperatureMonitoringService.log_temperature(
            warehouse=self.main_pharmacy,
            storage_location=cold_room,
            temperature=Decimal('12.50'),
            recorded_by=self.user,
            notes="Compressor power failure detected",
        )
        self.assertTrue(breach_log.is_out_of_range)

        # In-line comment: Check that affected batches query returns the insulin batch
        affected = TemperatureMonitoringService.get_affected_batches_on_breach(breach_log)
        self.assertIn(insulin_batch, affected)


class InventoryAPITests(APITestCase):
    """
    API integration test suite for DRF inventory endpoints and operational actions.
    """
    def setUp(self):
        """
        Setup authenticated client and baseline database entities.
        """
        self.org = Organization.objects.create(
            name="MediFlow API Org",
            legal_name="MediFlow API Org LLC",
            tax_id="TAX-API-001",
            address="200 Tech Park",
            email="api@mediflow.com",
            phone_number="+1555200300",
        )
        self.hospital = Hospital.objects.create(
            organization=self.org,
            name="Metropolitan Hospital",
            code="METRO-01",
            city="Boston",
            address="200 Tech Park",
            email="metro@mediflow.com",
            phone_number="+1555200301",
        )
        self.user = User.objects.create_user(
            email="pharm_api@mediflow.com",
            password="StrongPassword123!",
            first_name="Bob",
            last_name="Johnson",
            role=User.Role.PHARMACIST,
            is_active=True,
        )
        self.client.force_authenticate(user=self.user)

        self.category = ProductCategory.objects.create(name="Analgesics", code="CAT-ANALG")
        self.product = Product.objects.create(
            name="Paracetamol 500mg Tablets",
            sku="PCM-500-TAB",
            category=self.category,
            reorder_level=15,
            hospital=self.hospital,
        )
        self.warehouse = Warehouse.objects.create(
            name="Main Pharmacy",
            code="WH-PCM-01",
            warehouse_type=Warehouse.WarehouseType.PHARMACY,
            hospital=self.hospital,
        )

    def test_api_stock_receipt_action(self):
        """
        Test POST /api/inventory/movements/receipt/ creates batch and ledger entry.
        """
        payload = {
            'product': str(self.product.id),
            'warehouse': str(self.warehouse.id),
            'batch_number': 'LOT-PCM-2026',
            'expiration_date': str(date.today() + timedelta(days=365)),
            'quantity': 100,
            'purchase_price': '2.50',
            'selling_price': '4.00',
            'reference_number': 'PO-API-01',
            'notes': 'API batch intake test',
        }
        response = self.client.post('/api/inventory/movements/receipt/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['quantity'], 100)
        self.assertEqual(response.data['batch_number'], 'LOT-PCM-2026')

        # Verify stock movement
        movement = StockMovement.objects.filter(reference_number='PO-API-01').first()
        self.assertIsNotNone(movement)
        self.assertEqual(movement.quantity, 100)

    def test_api_product_stock_summary_and_low_stock_filter(self):
        """
        Test GET /api/inventory/products/{id}/stock_summary/ and /api/inventory/products/low_stock/.
        """
        # Ingest 10 units (below reorder_level of 15)
        StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.warehouse,
            batch_number="LOT-LOW-01",
            expiration_date=date.today() + timedelta(days=200),
            quantity=10,
            performed_by=self.user,
        )

        # GET stock summary
        summary_resp = self.client.get(f'/api/inventory/products/{self.product.id}/stock_summary/')
        self.assertEqual(summary_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(summary_resp.data['total_available_quantity'], 10)
        self.assertTrue(summary_resp.data['is_low_stock'])

        # GET low stock list
        low_stock_resp = self.client.get('/api/inventory/products/low_stock/')
        self.assertEqual(low_stock_resp.status_code, status.HTTP_200_OK)
        product_ids = [p['id'] for p in low_stock_resp.data]
        self.assertIn(str(self.product.id), product_ids)

    def test_api_allocate_fefo_endpoint(self):
        """
        Test POST /api/inventory/movements/allocate_fefo/ endpoint.
        """
        today = date.today()
        # Batch 1 expires sooner
        StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.warehouse,
            batch_number="LOT-EARLY",
            expiration_date=today + timedelta(days=20),
            quantity=15,
            performed_by=self.user,
        )
        # Batch 2 expires later
        StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.warehouse,
            batch_number="LOT-LATER",
            expiration_date=today + timedelta(days=120),
            quantity=50,
            performed_by=self.user,
        )

        payload = {
            'product': str(self.product.id),
            'warehouse': str(self.warehouse.id),
            'quantity': 25,
            'reference_number': 'RX-API-FEFO-01',
            'reserve_only': True,
        }
        response = self.client.post('/api/inventory/movements/allocate_fefo/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        allocations = response.data['allocations']
        self.assertEqual(len(allocations), 2)
        # Should allocate all 15 from LOT-EARLY, and remaining 10 from LOT-LATER
        self.assertEqual(allocations[0]['batch_number'], 'LOT-EARLY')
        self.assertEqual(allocations[0]['allocated_quantity'], 15)
        self.assertEqual(allocations[1]['batch_number'], 'LOT-LATER')
        self.assertEqual(allocations[1]['allocated_quantity'], 10)

    def test_api_stock_transfer_action(self):
        """
        Test POST /api/inventory/movements/transfer/ between warehouses.
        """
        dest_warehouse = Warehouse.objects.create(
            name="ER Sub-Pharmacy",
            code="WH-ER-02",
            warehouse_type=Warehouse.WarehouseType.EMERGENCY,
            hospital=self.hospital,
        )
        batch = StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.warehouse,
            batch_number="LOT-TR-API",
            expiration_date=date.today() + timedelta(days=150),
            quantity=50,
            performed_by=self.user,
        )

        payload = {
            'batch': str(batch.id),
            'destination_warehouse': str(dest_warehouse.id),
            'quantity': 20,
            'reference_number': 'TR-API-001',
            'notes': 'Urgent ER replenishment',
        }
        response = self.client.post('/api/inventory/movements/transfer/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['quantity'], 20)

        # Source batch should have 30 remaining
        batch.refresh_from_db()
        self.assertEqual(batch.quantity, 30)

    def test_api_stock_adjustment_action(self):
        """
        Test POST /api/inventory/movements/adjust/ for cycle count corrections.
        """
        batch = StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.warehouse,
            batch_number="LOT-ADJ-API",
            expiration_date=date.today() + timedelta(days=150),
            quantity=30,
            performed_by=self.user,
        )

        payload = {
            'batch': str(batch.id),
            'new_quantity': 28,
            'reference_number': 'AUDIT-2026-Q4',
            'notes': 'Physical count variance (-2 units)',
        }
        response = self.client.post('/api/inventory/movements/adjust/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['quantity'], 28)

        # Check ledger movement
        movement = StockMovement.objects.filter(reference_number='AUDIT-2026-Q4').first()
        self.assertIsNotNone(movement)
        self.assertEqual(movement.quantity, -2)
        self.assertEqual(movement.movement_type, StockMovement.MovementType.ADJUSTMENT)

    def test_api_batch_write_off_expiration(self):
        """
        Test POST /api/inventory/batches/{id}/write_off_expiration/ endpoint.
        """
        # Create an expired batch directly in DB
        batch = InventoryBatch.objects.create(
            product=self.product,
            warehouse=self.warehouse,
            batch_number="LOT-EXPIRED-API",
            expiration_date=date.today() - timedelta(days=5),
            initial_quantity=12,
            quantity=12,
            status=InventoryBatch.Status.EXPIRED,
        )

        response = self.client.post(
            f'/api/inventory/batches/{batch.id}/write_off_expiration/',
            {'notes': 'Hazardous medical waste incineration', 'reference_number': 'DISPOSAL-01'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['quantity'], 0)
        self.assertEqual(response.data['status'], InventoryBatch.Status.EXPIRED)

        # Ledger check
        movement = StockMovement.objects.filter(reference_number='DISPOSAL-01').first()
        self.assertIsNotNone(movement)
        self.assertEqual(movement.movement_type, StockMovement.MovementType.EXPIRATION)
        self.assertEqual(movement.quantity, -12)

    def test_api_batch_fefo_and_expiration_filters(self):
        """
        Test GET /api/inventory/batches/fefo/, /expired/, and /near_expiration/.
        """
        today = date.today()
        # Near expiration batch (15 days)
        StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.warehouse,
            batch_number="LOT-NEAR-EXP",
            expiration_date=today + timedelta(days=15),
            quantity=10,
            performed_by=self.user,
        )
        # Far expiration batch (200 days)
        StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.warehouse,
            batch_number="LOT-FAR-EXP",
            expiration_date=today + timedelta(days=200),
            quantity=20,
            performed_by=self.user,
        )

        # FEFO query
        fefo_resp = self.client.get(f'/api/inventory/batches/fefo/?product={self.product.id}')
        self.assertEqual(fefo_resp.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(fefo_resp.data), 2)
        self.assertEqual(fefo_resp.data[0]['batch_number'], 'LOT-NEAR-EXP')

        # Near expiration query
        near_resp = self.client.get('/api/inventory/batches/near_expiration/?days=30')
        self.assertEqual(near_resp.status_code, status.HTTP_200_OK)
        batch_numbers = [b['batch_number'] for b in near_resp.data]
        self.assertIn('LOT-NEAR-EXP', batch_numbers)
        self.assertNotIn('LOT-FAR-EXP', batch_numbers)

    def test_api_warehouse_inventory_and_product_batches(self):
        """
        Test GET /api/inventory/warehouses/{id}/inventory/ and /api/inventory/products/{id}/batches/.
        """
        StockMovementService.create_batch_receipt(
            product=self.product,
            warehouse=self.warehouse,
            batch_number="LOT-QUERY-TEST",
            expiration_date=date.today() + timedelta(days=90),
            quantity=35,
            performed_by=self.user,
        )

        # Warehouse inventory list
        wh_resp = self.client.get(f'/api/inventory/warehouses/{self.warehouse.id}/inventory/')
        self.assertEqual(wh_resp.status_code, status.HTTP_200_OK)
        batch_numbers = [b['batch_number'] for b in wh_resp.data]
        self.assertIn('LOT-QUERY-TEST', batch_numbers)

        # Product batches list
        prod_resp = self.client.get(f'/api/inventory/products/{self.product.id}/batches/')
        self.assertEqual(prod_resp.status_code, status.HTTP_200_OK)
        prod_batch_numbers = [b['batch_number'] for b in prod_resp.data]
        self.assertIn('LOT-QUERY-TEST', prod_batch_numbers)

