import hashlib
import hmac
import json
import time
from unittest.mock import patch

from django.conf import settings
from django.test import TestCase

from invoices.models import Invoice, Taxpayer
from invoices.services import apply_invoice, process_callback


class IntegrationTests(TestCase):
    def setUp(self):
        self.taxpayer = Taxpayer.objects.create(
            taxpayer_no="TP-INT-1", name="合成纳税人", tax_no="91310000INT0000001"
        )
        self.payload = {
            "application_no": "APP-INT-001",
            "taxpayer_no": self.taxpayer.taxpayer_no,
            "buyer_title": "合成抬头有限公司",
            "buyer_tax_no": "91310000BUY00000001",
            "amount_cents": 20000,
        }

    @patch("invoices.platform_client.PlatformClient.create_invoice")
    def test_apply_calls_platform_and_marks_issued(self, create_invoice):
        create_invoice.return_value = {"invoice_no": "FP-INT-001", "status": "issued"}
        invoice = apply_invoice(dict(self.payload))
        self.assertEqual(invoice.status, Invoice.STATUS_ISSUED)
        self.assertEqual(invoice.platform_invoice_no, "FP-INT-001")

    @patch("invoices.platform_client.PlatformClient.create_invoice")
    def test_signed_callback_issues_pending_invoice(self, create_invoice):
        create_invoice.return_value = {"invoice_no": "FP-INT-002", "status": "pending"}
        invoice = apply_invoice(dict(self.payload, application_no="APP-INT-002"))
        body = json.dumps(
            {
                "event_id": "EVT-INT-0001",
                "event": "invoice.issued",
                "invoice_no": invoice.platform_invoice_no,
                "amount_cents": invoice.amount_cents,
                "occurred_at": "2026-12-27T08:00:00+00:00",
            },
            ensure_ascii=False,
        ).encode("utf-8")
        timestamp = int(time.time())
        nonce = "NONCEINT001"
        message = str(timestamp).encode() + b"." + nonce.encode() + b"." + body
        signature = hmac.new(settings.INVKIT_WEBHOOK_SECRET.encode(), message, hashlib.sha256).hexdigest()
        result = process_callback(
            body,
            {
                "X-InvKit-Timestamp": str(timestamp),
                "X-InvKit-Nonce": nonce,
                "X-InvKit-Signature": signature,
            },
        )
        self.assertTrue(result["changed"])
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.STATUS_ISSUED)
