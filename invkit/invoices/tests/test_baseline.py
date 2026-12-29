from django.test import TestCase

from invoices.models import Invoice, LocalSequence, Taxpayer
from invoices.services import local_invoice_no


class BaselineTests(TestCase):
    def test_local_serial_numbers_are_unique(self):
        serials = [local_invoice_no() for _ in range(6)]
        self.assertEqual(len(serials), len(set(serials)))
        self.assertTrue(all(serial.startswith("INV-") for serial in serials))

    def test_taxpayer_and_invoice_model_roundtrip(self):
        taxpayer = Taxpayer.objects.create(taxpayer_no="TP-BASE-1", name="合成纳税人", tax_no="91310000BASE000001")
        invoice = Invoice.objects.create(
            application_no="APP-BASE-1",
            invoice_no="INV-BASE-1",
            taxpayer=taxpayer,
            buyer_title="合成抬头有限公司",
            buyer_tax_no="91310000BUYER00001",
            amount_cents=10000,
            remaining_cents=10000,
        )
        self.assertEqual(invoice.status, Invoice.STATUS_PENDING)
        self.assertEqual(LocalSequence.objects.count(), 0)

    def test_legacy_invoice_list_endpoint_is_available(self):
        response = self.client.get("/api/invoices/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["count"], 0)
