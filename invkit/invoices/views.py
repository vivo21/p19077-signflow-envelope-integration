import json

from django.http import JsonResponse
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Invoice
from .serializers import InvoiceSerializer, RedReversalSerializer
from .services import (
    ApiError,
    apply_invoice,
    create_red_reversal,
    process_callback,
    reconcile,
)


def _error(exc):
    return Response({"error": exc.code, "detail": exc.detail}, status=exc.status)


class InvoiceApplyView(APIView):
    def post(self, request):
        try:
            invoice = apply_invoice(request.data)
        except ApiError as exc:
            return _error(exc)
        return Response(InvoiceSerializer(invoice).data, status=201)


class InvoiceListCreateView(APIView):
    def get(self, request):
        rows = Invoice.objects.select_related("taxpayer").all()
        return Response({"invoices": InvoiceSerializer(rows, many=True).data, "count": rows.count()})

    def post(self, request):
        try:
            invoice = apply_invoice(request.data, allow_generated_application=True)
        except ApiError as exc:
            return _error(exc)
        return Response(InvoiceSerializer(invoice).data, status=201)


class InvoiceDetailView(APIView):
    def get(self, request, identifier):
        invoice = (
            Invoice.objects.select_related("taxpayer")
            .filter(invoice_no=identifier)
            .first()
        ) or (
            Invoice.objects.select_related("taxpayer")
            .filter(application_no=identifier)
            .order_by("id")
            .first()
        )
        if invoice is None:
            return Response({"error": "not_found"}, status=404)
        return Response(InvoiceSerializer(invoice).data)


class InvoiceRedReversalView(APIView):
    def post(self, request, invoice_no):
        try:
            reversal = create_red_reversal(invoice_no, request.data)
        except ApiError as exc:
            return _error(exc)
        return Response(RedReversalSerializer(reversal).data, status=202)


class ReconcileView(APIView):
    def post(self, request):
        date_text = request.data.get("date")
        if not isinstance(date_text, str):
            return Response({"error": "invalid_date"}, status=400)
        try:
            return Response(reconcile(date_text))
        except (ApiError, ValueError) as exc:
            if isinstance(exc, ApiError):
                return _error(exc)
            return Response({"error": "invalid_date"}, status=400)


@csrf_exempt
def invoice_callback(request):
    if request.method != "POST":
        return JsonResponse({"error": "method_not_allowed"}, status=405)
    try:
        result = process_callback(request.body, request.headers)
    except ApiError as exc:
        return JsonResponse({"error": exc.code, "detail": exc.detail}, status=exc.status)
    return JsonResponse(result, status=200)
