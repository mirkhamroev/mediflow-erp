from decimal import Decimal
from datetime import date
from rest_framework import serializers

from apps.clinical.models import (
    Patient,
    Medication,
    Encounter,
    Admission,
    PrescriptionItem,
)
from apps.organizations.models import Hospital
from apps.inventory.models import StockMovement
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


class ServiceCategorySerializer(serializers.ModelSerializer):
    """
    Serializer for medical service categories (Task 12.1).
    """
    class Meta:
        model = ServiceCategory
        fields = [
            'id',
            'name',
            'code',
            'description',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate_code(self, value):
        """
        Normalize chargemaster category code to uppercase.
        """
        # In-line comment: Normalize code to uppercase string
        return value.upper().strip()


class ServicePriceSerializer(serializers.ModelSerializer):
    """
    Serializer for historical and effective-dated service tariffs (Task 12.1).
    """
    service_name = serializers.CharField(source='service.name', read_only=True)
    hospital_name = serializers.CharField(source='hospital.name', read_only=True)

    class Meta:
        model = ServicePrice
        fields = [
            'id',
            'service',
            'service_name',
            'hospital',
            'hospital_name',
            'price',
            'currency',
            'effective_from',
            'effective_to',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'service_name', 'hospital_name', 'created_at', 'updated_at']

    def validate(self, attrs):
        """
        Validate non-negative price and valid date interval.
        """
        # In-line comment: Verify price non-negativity
        price = attrs.get('price', getattr(self.instance, 'price', None))
        if price is not None and price < Decimal('0.00'):
            raise serializers.ValidationError({'price': "Price cannot be negative."})

        # In-line comment: Validate chronological coherence of effective date range
        start = attrs.get('effective_from', getattr(self.instance, 'effective_from', None))
        end = attrs.get('effective_to', getattr(self.instance, 'effective_to', None))
        if start and end and end < start:
            raise serializers.ValidationError({'effective_to': "Effective to date cannot precede effective from date."})

        return attrs


class ServiceSerializer(serializers.ModelSerializer):
    """
    Serializer for billable chargemaster services (Task 12.1).
    Exposes category titles, department references, and dynamically evaluated current prices.
    """
    category_name = serializers.CharField(source='category.name', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True)
    service_type_display = serializers.CharField(source='get_service_type_display', read_only=True)
    current_price = serializers.SerializerMethodField()

    class Meta:
        model = Service
        fields = [
            'id',
            'name',
            'code',
            'service_type',
            'service_type_display',
            'category',
            'category_name',
            'department',
            'department_name',
            'description',
            'is_active',
            'current_price',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'category_name', 'department_name', 'service_type_display', 'current_price', 'created_at', 'updated_at']

    def get_current_price(self, obj) -> str:
        """
        Compute prevailing price for service based on optional request query parameters.
        """
        # In-line comment: Use request context to optionally filter by hospital facility
        request = self.context.get('request')
        hospital = None
        if request and 'hospital' in request.query_params:
            from apps.organizations.models import Hospital
            hospital = Hospital.objects.filter(pk=request.query_params['hospital']).first()

        price = obj.get_current_price(hospital=hospital)
        return str(price)


class MedicationPriceSerializer(serializers.ModelSerializer):
    """
    Serializer for pharmaceutical medication billing prices (Task 12.1).
    """
    medication_name = serializers.CharField(source='medication.name', read_only=True)
    hospital_name = serializers.CharField(source='hospital.name', read_only=True)

    class Meta:
        model = MedicationPrice
        fields = [
            'id',
            'medication',
            'medication_name',
            'hospital',
            'hospital_name',
            'price',
            'currency',
            'effective_from',
            'effective_to',
            'is_active',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'medication_name', 'hospital_name', 'created_at', 'updated_at']


class InvoiceItemSerializer(serializers.ModelSerializer):
    """
    Serializer for line items on patient invoices (Task 12.3).
    Captures exact historical unit price snapshot.
    """
    service_name = serializers.CharField(source='service.name', read_only=True)
    medication_name = serializers.CharField(source='medication.name', read_only=True)
    item_type_display = serializers.CharField(source='get_item_type_display', read_only=True)

    class Meta:
        model = InvoiceItem
        fields = [
            'id',
            'invoice',
            'item_type',
            'item_type_display',
            'service',
            'service_name',
            'medication',
            'medication_name',
            'encounter',
            'prescription_item',
            'admission',
            'stock_movement',
            'idempotency_key',
            'description',
            'quantity',
            'unit_price',
            'discount_amount',
            'total_price',
            'notes',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'service_name',
            'medication_name',
            'item_type_display',
            'total_price',
            'created_at',
            'updated_at',
        ]


class InvoiceSerializer(serializers.ModelSerializer):
    """
    Primary serializer for Patient Invoices (Task 12.3).
    Includes nested line items, financial totals, and lifecycle audit metadata.
    """
    patient_name = serializers.CharField(source='patient.get_full_name', read_only=True)
    hospital_name = serializers.CharField(source='hospital.name', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    created_by_name = serializers.CharField(source='created_by.get_full_name', read_only=True)
    finalized_by_name = serializers.CharField(source='finalized_by.get_full_name', read_only=True)
    cancelled_by_name = serializers.CharField(source='cancelled_by.get_full_name', read_only=True)
    balance_due = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    is_overdue = serializers.BooleanField(read_only=True)
    items = InvoiceItemSerializer(many=True, read_only=True)

    class Meta:
        model = Invoice
        fields = [
            'id',
            'invoice_number',
            'folio',
            'patient',
            'patient_name',
            'hospital',
            'hospital_name',
            'status',
            'status_display',
            'issue_date',
            'due_date',
            'subtotal',
            'tax_rate',
            'tax_amount',
            'discount_amount',
            'discount_reason',
            'total_amount',
            'paid_amount',
            'balance_due',
            'is_overdue',
            'currency',
            'created_by',
            'created_by_name',
            'finalized_at',
            'finalized_by_name',
            'cancelled_at',
            'cancelled_by_name',
            'cancellation_reason',
            'notes',
            'items',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'invoice_number',
            'status',
            'status_display',
            'subtotal',
            'tax_amount',
            'total_amount',
            'paid_amount',
            'balance_due',
            'is_overdue',
            'finalized_at',
            'cancelled_at',
            'created_at',
            'updated_at',
        ]


class PatientFolioSerializer(serializers.ModelSerializer):
    """
    Serializer for Patient Billing Folios (Task 12.2).
    Summarizes episode charges, payments, and outstanding balances.
    """
    patient_name = serializers.CharField(source='patient.get_full_name', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    total_invoiced = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    total_paid = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    balance_due = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    invoices = InvoiceSerializer(many=True, read_only=True)

    class Meta:
        model = PatientFolio
        fields = [
            'id',
            'folio_number',
            'patient',
            'patient_name',
            'encounter',
            'admission',
            'status',
            'status_display',
            'opened_at',
            'closed_at',
            'total_invoiced',
            'total_paid',
            'balance_due',
            'notes',
            'invoices',
            'created_at',
            'updated_at',
        ]
        read_only_fields = [
            'id',
            'folio_number',
            'total_invoiced',
            'total_paid',
            'balance_due',
            'created_at',
            'updated_at',
        ]


# --------------------- Operational Action Serializers ---------------------


class InvoiceItemInputSerializer(serializers.Serializer):
    """
    Nested input item for invoice creation payloads.
    """
    item_type = serializers.ChoiceField(choices=InvoiceItem.ItemType.choices, default=InvoiceItem.ItemType.SERVICE)
    service = serializers.PrimaryKeyRelatedField(queryset=Service.objects.all(), required=False, allow_null=True)
    medication = serializers.PrimaryKeyRelatedField(
        queryset=Medication.objects.all(),
        required=False,
        allow_null=True,
    )
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    quantity = serializers.DecimalField(max_digits=10, decimal_places=2, default=Decimal('1.00'))
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True)
    discount_amount = serializers.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    notes = serializers.CharField(required=False, allow_blank=True, default='')


class InvoiceCreateSerializer(serializers.Serializer):
    """
    Action serializer for generating an itemized invoice (Task 12.3).
    Validates input parameters and delegates creation to BillingService.
    """
    folio = serializers.PrimaryKeyRelatedField(queryset=PatientFolio.objects.filter(status=PatientFolio.Status.OPEN))
    hospital = serializers.PrimaryKeyRelatedField(queryset=Hospital.objects.filter(is_active=True))
    items = InvoiceItemInputSerializer(many=True)
    tax_rate = serializers.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'))
    discount_amount = serializers.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    discount_reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default='')
    due_days = serializers.IntegerField(default=30, min_value=1)
    notes = serializers.CharField(required=False, allow_blank=True, default='')
    auto_finalize = serializers.BooleanField(default=False)

    def validate_items(self, value):
        """
        Verify that invoice contains at least one line item.
        """
        # In-line comment: Ensure items array is not empty
        if not value:
            raise serializers.ValidationError("Invoice must contain at least one billable item.")
        return value

    def create(self, validated_data):
        """
        Execute BillingService.create_invoice within domain transaction boundary.
        """
        user = self.context.get('request').user if 'request' in self.context else None
        items_data = validated_data.pop('items')
        return BillingService.create_invoice(
            created_by=user,
            items_data=items_data,
            **validated_data,
        )


class InvoiceCancelSerializer(serializers.Serializer):
    """
    Action serializer for voiding/cancelling an invoice (Task 12.3).
    Requires explicit audit justification.
    """
    cancellation_reason = serializers.CharField(required=True, min_length=5, help_text="Mandatory cancellation reason")


class RecordPaymentSerializer(serializers.Serializer):
    """
    Action serializer for applying a payment credit to an invoice (Task 12.3 & Phase 16).
    """
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal('0.01'))
    notes = serializers.CharField(required=False, allow_blank=True, default='')


# --------------------- Phase 13 Clinical Billing Trigger Serializers ---------------------


class ChargeConsultationActionSerializer(serializers.Serializer):
    """
    Action serializer for triggering automatic consultation billing (Task 13).
    """
    encounter = serializers.PrimaryKeyRelatedField(queryset=Encounter.objects.all())
    service = serializers.PrimaryKeyRelatedField(queryset=Service.objects.all(), required=False, allow_null=True)
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True)
    idempotency_key = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    notes = serializers.CharField(required=False, allow_blank=True, default='')

    def create(self, validated_data):
        """
        Invoke ClinicalBillingTriggerService.charge_consultation.
        """
        user = self.context.get('request').user if 'request' in self.context else None
        item, created = ClinicalBillingTriggerService.charge_consultation(
            encounter=validated_data['encounter'],
            service=validated_data.get('service'),
            unit_price=validated_data.get('unit_price'),
            performed_by=user,
            idempotency_key=validated_data.get('idempotency_key') or None,
            notes=validated_data.get('notes', ''),
        )
        return {'item': item, 'created': created}


class ChargeDispensingActionSerializer(serializers.Serializer):
    """
    Action serializer for triggering automatic medication dispensing billing (Task 13).
    """
    prescription_item = serializers.PrimaryKeyRelatedField(queryset=PrescriptionItem.objects.all())
    quantity = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True)
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True)
    stock_movement = serializers.PrimaryKeyRelatedField(queryset=StockMovement.objects.all(), required=False, allow_null=True)
    idempotency_key = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    notes = serializers.CharField(required=False, allow_blank=True, default='')

    def create(self, validated_data):
        """
        Invoke ClinicalBillingTriggerService.charge_dispensed_medication.
        """
        user = self.context.get('request').user if 'request' in self.context else None
        item, created = ClinicalBillingTriggerService.charge_dispensed_medication(
            prescription_item=validated_data['prescription_item'],
            quantity=validated_data.get('quantity'),
            unit_price=validated_data.get('unit_price'),
            stock_movement=validated_data.get('stock_movement'),
            performed_by=user,
            idempotency_key=validated_data.get('idempotency_key') or None,
            notes=validated_data.get('notes', ''),
        )
        return {'item': item, 'created': created}


class ChargeBedStayActionSerializer(serializers.Serializer):
    """
    Action serializer for triggering inpatient room and bed accommodation billing (Task 13).
    """
    admission = serializers.PrimaryKeyRelatedField(queryset=Admission.objects.all())
    days = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True)
    daily_rate = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True)
    service = serializers.PrimaryKeyRelatedField(queryset=Service.objects.all(), required=False, allow_null=True)
    idempotency_key = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    notes = serializers.CharField(required=False, allow_blank=True, default='')

    def create(self, validated_data):
        """
        Invoke ClinicalBillingTriggerService.charge_bed_accommodation.
        """
        user = self.context.get('request').user if 'request' in self.context else None
        item, created = ClinicalBillingTriggerService.charge_bed_accommodation(
            admission=validated_data['admission'],
            days=validated_data.get('days'),
            daily_rate=validated_data.get('daily_rate'),
            service=validated_data.get('service'),
            performed_by=user,
            idempotency_key=validated_data.get('idempotency_key') or None,
            notes=validated_data.get('notes', ''),
        )
        return {'item': item, 'created': created}


class ChargeProcedureActionSerializer(serializers.Serializer):
    """
    Action serializer for triggering diagnostic, lab test, or procedure billing (Task 13).
    """
    patient = serializers.PrimaryKeyRelatedField(queryset=Patient.objects.all())
    service = serializers.PrimaryKeyRelatedField(queryset=Service.objects.all())
    encounter = serializers.PrimaryKeyRelatedField(queryset=Encounter.objects.all(), required=False, allow_null=True)
    admission = serializers.PrimaryKeyRelatedField(queryset=Admission.objects.all(), required=False, allow_null=True)
    hospital = serializers.PrimaryKeyRelatedField(queryset=Hospital.objects.all(), required=False, allow_null=True)
    quantity = serializers.DecimalField(max_digits=10, decimal_places=2, default=Decimal('1.00'))
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2, required=False, allow_null=True)
    idempotency_key = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    notes = serializers.CharField(required=False, allow_blank=True, default='')

    def create(self, validated_data):
        """
        Invoke ClinicalBillingTriggerService.charge_clinical_procedure.
        """
        user = self.context.get('request').user if 'request' in self.context else None
        item, created = ClinicalBillingTriggerService.charge_clinical_procedure(
            patient=validated_data['patient'],
            service=validated_data['service'],
            encounter=validated_data.get('encounter'),
            admission=validated_data.get('admission'),
            hospital=validated_data.get('hospital'),
            quantity=validated_data.get('quantity', Decimal('1.00')),
            unit_price=validated_data.get('unit_price'),
            performed_by=user,
            idempotency_key=validated_data.get('idempotency_key') or None,
            notes=validated_data.get('notes', ''),
        )
        return {'item': item, 'created': created}
