from datetime import date
from django.db import transaction
from django.utils import timezone
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend

from apps.commons.mixins import AuditRetrieveMixin
from apps.commons.permissions import (
    IsAdminOrReadOnly,
    IsAccountant,
    IsStaff,
    IsHospitalAdmin,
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
from .serializers import (
    ServiceCategorySerializer,
    ServiceSerializer,
    ServicePriceSerializer,
    MedicationPriceSerializer,
    PatientFolioSerializer,
    InvoiceSerializer,
    InvoiceItemSerializer,
    InvoiceCreateSerializer,
    InvoiceCancelSerializer,
    RecordPaymentSerializer,
    ChargeConsultationActionSerializer,
    ChargeDispensingActionSerializer,
    ChargeBedStayActionSerializer,
    ChargeProcedureActionSerializer,
)
from .services import BillingService, ClinicalBillingTriggerService


class BaseFinanceViewSet(AuditRetrieveMixin, viewsets.ModelViewSet):
    """
    Base viewset for financial operations, enforcing authentication,
    audit retrieve logging, and standard filtering/ordering backends.
    """
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]


class ServiceCategoryViewSet(BaseFinanceViewSet):
    """
    CRUD ViewSet for medical service categories (Task 12.1).
    """
    queryset = ServiceCategory.objects.all()
    serializer_class = ServiceCategorySerializer
    filterset_fields = ['is_active']
    search_fields = ['name', 'code', 'description']
    ordering_fields = ['name', 'created_at']
    ordering = ['name']


class ServiceViewSet(BaseFinanceViewSet):
    """
    Chargemaster Billable Services ViewSet (Task 12.1).
    """
    queryset = Service.objects.select_related('category', 'department').prefetch_related('prices').all()
    serializer_class = ServiceSerializer
    filterset_fields = ['service_type', 'category', 'department', 'is_active']
    search_fields = ['name', 'code', 'description']
    ordering_fields = ['name', 'code', 'created_at']
    ordering = ['name']

    @action(detail=True, methods=['get'])
    def current_price(self, request, pk=None):
        """
        Evaluate and return the active monetary tariff for this service on today's date.
        """
        service = self.get_object()
        hospital_id = request.query_params.get('hospital')
        hospital = None
        if hospital_id:
            from apps.organizations.models import Hospital
            hospital = Hospital.objects.filter(pk=hospital_id).first()

        # In-line comment: Query domain service for effective price on target date
        price = BillingService.get_service_price(service=service, hospital=hospital)
        return Response({
            'service_id': str(service.id),
            'service_name': service.name,
            'current_price': str(price),
            'hospital': hospital.name if hospital else 'Global Tariff',
        }, status=status.HTTP_200_OK)


class ServicePriceViewSet(BaseFinanceViewSet):
    """
    Service Price Tariffs ViewSet (Task 12.1).
    Manages historical, effective-dated tariffs for medical services.
    """
    queryset = ServicePrice.objects.select_related('service', 'hospital').all()
    serializer_class = ServicePriceSerializer
    filterset_fields = ['service', 'hospital', 'currency', 'is_active']
    search_fields = ['service__name', 'service__code', 'hospital__name']
    ordering_fields = ['effective_from', 'price']
    ordering = ['-effective_from']


class MedicationPriceViewSet(BaseFinanceViewSet):
    """
    Medication Price Tariffs ViewSet (Task 12.1).
    Manages historical, effective-dated billing unit rates for pharmaceuticals.
    """
    queryset = MedicationPrice.objects.select_related('medication', 'hospital').all()
    serializer_class = MedicationPriceSerializer
    filterset_fields = ['medication', 'hospital', 'currency', 'is_active']
    search_fields = ['medication__name', 'medication__generic_name', 'hospital__name']
    ordering_fields = ['effective_from', 'price']
    ordering = ['-effective_from']


class PatientFolioViewSet(BaseFinanceViewSet):
    """
    Patient Billing Folio ViewSet (Task 12.2).
    Tracks active charges, invoices, payments, and balances for care episodes.
    """
    queryset = PatientFolio.objects.select_related('patient', 'encounter', 'admission').prefetch_related('invoices').all()
    serializer_class = PatientFolioSerializer
    filterset_fields = ['status', 'patient', 'encounter', 'admission']
    search_fields = ['folio_number', 'patient__first_name', 'patient__last_name', 'notes']
    ordering_fields = ['opened_at', 'status']
    ordering = ['-opened_at']

    @action(detail=True, methods=['get'])
    def statement(self, request, pk=None):
        """
        Generate a comprehensive financial statement detailing all charges and balances on this folio.
        """
        folio = self.get_object()
        # In-line comment: Serialize folio summary with detailed invoice breakdowns
        serializer = self.get_serializer(folio)
        return Response({
            'folio': serializer.data,
            'total_invoiced': str(folio.total_invoiced),
            'total_paid': str(folio.total_paid),
            'balance_due': str(folio.balance_due),
            'is_settled': folio.balance_due == 0,
        }, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        """
        Close a settled patient folio. Disallows closing if outstanding balances exist.
        """
        folio = self.get_object()

        # In-line comment: Enforce that folios cannot be closed with unpaid invoices
        if folio.balance_due > 0:
            return Response(
                {'error': f"Cannot close folio with an outstanding balance of {folio.balance_due}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        folio.status = PatientFolio.Status.CLOSED
        folio.closed_at = timezone.now()
        folio.save(update_fields=['status', 'closed_at', 'updated_at'])
        serializer = self.get_serializer(folio)
        return Response(serializer.data, status=status.HTTP_200_OK)


class InvoiceViewSet(BaseFinanceViewSet):
    """
    Patient Invoices ViewSet (Task 12.3).
    Supports itemized billing, lifecycle finalization, cancellation, and payment processing.
    """
    queryset = Invoice.objects.select_related(
        'folio',
        'patient',
        'hospital',
        'created_by',
        'finalized_by',
        'cancelled_by',
    ).prefetch_related('items').all()
    serializer_class = InvoiceSerializer
    filterset_fields = ['status', 'patient', 'hospital', 'folio', 'issue_date', 'due_date']
    search_fields = ['invoice_number', 'patient__first_name', 'patient__last_name', 'notes']
    ordering_fields = ['issue_date', 'total_amount', 'created_at']
    ordering = ['-issue_date', '-created_at']

    @action(detail=False, methods=['post'])
    def create_invoice(self, request):
        """
        Generate a new itemized invoice within a domain transaction boundary (Task 12.3).
        """
        serializer = InvoiceCreateSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        try:
            # In-line comment: Delegate creation and price snapshotting to domain service
            invoice = serializer.save()
            return Response(
                InvoiceSerializer(invoice).data,
                status=status.HTTP_201_CREATED,
            )
        except DjangoValidationError as e:
            return Response({'error': e.messages if hasattr(e, 'messages') else str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def finalize(self, request, pk=None):
        """
        Finalize a draft invoice, transitioning it to ISSUED status and locking all line charges.
        """
        invoice = self.get_object()
        try:
            # In-line comment: Finalize and lock invoice records
            finalized = BillingService.finalize_invoice(
                invoice_id=invoice.id,
                finalized_by=request.user,
            )
            return Response(InvoiceSerializer(finalized).data, status=status.HTTP_200_OK)
        except DjangoValidationError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        """
        Cancel an issued or draft invoice with mandatory audit explanation.
        """
        serializer = InvoiceCancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        invoice = self.get_object()
        reason = serializer.validated_data['cancellation_reason']

        try:
            cancelled = BillingService.cancel_invoice(
                invoice_id=invoice.id,
                cancellation_reason=reason,
                cancelled_by=request.user,
            )
            return Response(InvoiceSerializer(cancelled).data, status=status.HTTP_200_OK)
        except DjangoValidationError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def record_payment(self, request, pk=None):
        """
        Apply a payment credit towards an outstanding invoice balance.
        """
        serializer = RecordPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        invoice = self.get_object()
        amount = serializer.validated_data['amount']
        notes = serializer.validated_data.get('notes', '')

        try:
            updated_invoice = BillingService.record_payment(
                invoice_id=invoice.id,
                amount=amount,
                recorded_by=request.user,
                notes=notes,
            )
            return Response(InvoiceSerializer(updated_invoice).data, status=status.HTTP_200_OK)
        except DjangoValidationError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get'])
    def overdue(self, request):
        """
        Filter and list all invoices whose due date has passed with an unpaid balance.
        """
        today = date.today()
        # In-line comment: Query active invoices where due date is in the past and balance remains
        overdue_invoices = self.get_queryset().filter(
            due_date__lt=today,
            status__in=[Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID],
        )
        serializer = self.get_serializer(overdue_invoices, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class InvoiceItemViewSet(BaseFinanceViewSet):
    """
    CRUD ViewSet for line items on draft invoices (Task 12.3).
    """
    queryset = InvoiceItem.objects.select_related('invoice', 'service', 'medication').all()
    serializer_class = InvoiceItemSerializer
    filterset_fields = ['invoice', 'item_type', 'service', 'medication']
    search_fields = ['description', 'notes']
    ordering_fields = ['created_at', 'total_price']
    ordering = ['created_at']


class BillingTriggerViewSet(viewsets.ViewSet):
    """
    API ViewSet for clinical billing triggers and idempotent charge capture (Phase 13).
    Exposes endpoints for automatic accrual of consultation fees, pharmacy dispensing charges,
    inpatient room nights, and diagnostic/procedure fees.
    """
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=['post'], url_path='charge-consultation')
    def charge_consultation(self, request):
        """
        Trigger automated billing for a completed or ongoing clinical encounter (Task 13).
        Guarantees zero duplicate charges on retried requests.
        """
        serializer = ChargeConsultationActionSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        try:
            # In-line comment: Delegate consultation charge creation to domain trigger service
            result = serializer.save()
            item = result['item']
            created = result['created']

            response_data = InvoiceItemSerializer(item).data
            response_data['is_newly_created'] = created

            status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return Response(response_data, status=status_code)
        except DjangoValidationError as e:
            return Response({'error': e.messages if hasattr(e, 'messages') else str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'], url_path='charge-dispensing')
    def charge_dispensing(self, request):
        """
        Trigger automated billing when a prescription item is dispensed (Task 13).
        Idempotent: repeated calls with same prescription item or stock movement return existing charge.
        """
        serializer = ChargeDispensingActionSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        try:
            # In-line comment: Execute medication dispensing billing trigger
            result = serializer.save()
            item = result['item']
            created = result['created']

            response_data = InvoiceItemSerializer(item).data
            response_data['is_newly_created'] = created

            status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return Response(response_data, status=status_code)
        except DjangoValidationError as e:
            return Response({'error': e.messages if hasattr(e, 'messages') else str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'], url_path='charge-bed-stay')
    def charge_bed_stay(self, request):
        """
        Trigger automated billing for inpatient room and bed accommodation (Task 13).
        """
        serializer = ChargeBedStayActionSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        try:
            result = serializer.save()
            item = result['item']
            created = result['created']

            response_data = InvoiceItemSerializer(item).data
            response_data['is_newly_created'] = created

            status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return Response(response_data, status=status_code)
        except DjangoValidationError as e:
            return Response({'error': e.messages if hasattr(e, 'messages') else str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'], url_path='charge-procedure')
    def charge_procedure(self, request):
        """
        Trigger automated billing for diagnostic, imaging, lab test, or surgical procedures (Task 13).
        """
        serializer = ChargeProcedureActionSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        try:
            result = serializer.save()
            item = result['item']
            created = result['created']

            response_data = InvoiceItemSerializer(item).data
            response_data['is_newly_created'] = created

            status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return Response(response_data, status=status_code)
        except DjangoValidationError as e:
            return Response({'error': e.messages if hasattr(e, 'messages') else str(e)}, status=status.HTTP_400_BAD_REQUEST)
