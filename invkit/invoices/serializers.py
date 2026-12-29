from rest_framework import serializers

from .models import Invoice, RedReversal


class InvoiceSerializer(serializers.ModelSerializer):
    taxpayer_no = serializers.CharField(source="taxpayer.taxpayer_no", read_only=True)

    class Meta:
        model = Invoice
        fields = [
            "id",
            "application_no",
            "invoice_no",
            "taxpayer_no",
            "buyer_title",
            "buyer_tax_no",
            "amount_cents",
            "status",
            "platform_invoice_no",
            "red_amount_cents",
            "red_pending_cents",
            "remaining_cents",
            "issued_at",
            "delivered_at",
            "red_reversed_at",
            "issue_count",
            "created_at",
            "updated_at",
        ]


class RedReversalSerializer(serializers.ModelSerializer):
    invoice_no = serializers.CharField(source="invoice.invoice_no", read_only=True)

    class Meta:
        model = RedReversal
        fields = [
            "id",
            "reversal_no",
            "invoice_no",
            "amount_cents",
            "status",
            "platform_reversal_no",
            "created_at",
            "updated_at",
        ]
