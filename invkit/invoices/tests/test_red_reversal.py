import hashlib
import hmac
import json
import time
from unittest.mock import patch

from django.conf import settings
from django.test import TestCase

from invoices.models import Invoice, RedReversal, Taxpayer
from invoices.services import apply_invoice, create_red_reversal, process_callback


class RedReversalTests(TestCase):
    def setUp(self):
        self.taxpayer = Taxpayer.objects.create(
            taxpayer_no="TP-RED-1", name="合成纳税人", tax_no="91310000RED0000001"
        )

    @patch("invoices.platform_client.PlatformClient.create_red_reversal")
    @patch("invoices.platform_client.PlatformClient.create_invoice")
    def test_full_red_reversal_callback_updates_balance(self, create_invoice, create_red):
        create_invoice.return_value = {"invoice_no": "FP-RED-001", "status": "issued"}
        invoice = apply_invoice(
            {
                "application_no": "APP-RED-001",
                "taxpayer_no": self.taxpayer.taxpayer_no,
                "buyer_title": "合成抬头有限公司",
                "buyer_tax_no": "91310000BUY00000002",
                "amount_cents": 30000,
            }
        )
        create_red.return_value = {"platform_reversal_no": "PRED-RED-001", "status": "pending"}
        reversal = create_red_reversal(invoice.invoice_no, {"reversal_no": "RED-001", "amount_cents": 30000})
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.STATUS_RED_REVERSING)
        body = json.dumps(
            {
                "event_id": "EVT-RED-0001",
                "event": "red.succeeded",
                "invoice_no": invoice.platform_invoice_no,
                "reversal_no": reversal.reversal_no,
                "amount_cents": 30000,
                "occurred_at": "2026-12-27T08:00:00+00:00",
            }
        ).encode()
        timestamp = int(time.time())
        nonce = "NONCERED001"
        message = str(timestamp).encode() + b"." + nonce.encode() + b"." + body
        signature = hmac.new(settings.INVKIT_WEBHOOK_SECRET.encode(), message, hashlib.sha256).hexdigest()
        process_callback(
            body,
            {
                "X-InvKit-Timestamp": str(timestamp),
                "X-InvKit-Nonce": nonce,
                "X-InvKit-Signature": signature,
            },
        )
        invoice.refresh_from_db()
        reversal.refresh_from_db()
        self.assertEqual(invoice.status, Invoice.STATUS_RED_REVERSED)
        self.assertEqual(invoice.remaining_cents, 0)
        self.assertEqual(reversal.status, RedReversal.STATUS_SUCCEEDED)
