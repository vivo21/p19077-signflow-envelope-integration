import json
import random
from datetime import datetime, timezone as dt_timezone

from django.core.management.base import BaseCommand

from invoices.models import CallbackEvent, Invoice, LocalSequence, RedReversal, Taxpayer

SEED = 20261227
FIXED_AT = datetime(2026, 12, 27, 8, 0, 0, tzinfo=dt_timezone.utc)


class Command(BaseCommand):
    help = "生成固定种子的合成纳税人、开票申请、回调与红冲明细"

    def handle(self, *args, **options):
        if Invoice.objects.count() >= 600 and CallbackEvent.objects.count() >= 1500:
            print(
                "seed already present taxpayers=%d invoices=%d callbacks=%d red_reversals=%d seed=%d"
                % (
                    Taxpayer.objects.count(),
                    Invoice.objects.count(),
                    CallbackEvent.objects.count(),
                    RedReversal.objects.count(),
                    SEED,
                )
            )
            return

        rng = random.Random(SEED)
        taxpayers = []
        for index in range(1, 201):
            taxpayers.append(
                Taxpayer.objects.create(
                    taxpayer_no="TP%04d" % index,
                    name="合成纳税人 %03d" % index,
                    tax_no="91310000%010d" % index,
                )
            )

        invoices = []
        for index in range(1, 601):
            taxpayer = taxpayers[(index - 1) % len(taxpayers)]
            amount = rng.randint(10000, 500000)
            if index <= 100:
                status = Invoice.STATUS_RED_REVERSED
                red_amount = amount
                red_pending = 0
                remaining = 0
                issue_count = 1
            elif index <= 200:
                red_amount = max(1, amount * 2 // 5)
                status = Invoice.STATUS_PARTIALLY_RED
                red_pending = 0
                remaining = amount - red_amount
                issue_count = 1
            elif index <= 300:
                status = Invoice.STATUS_RED_REVERSING
                red_amount = 0
                red_pending = max(1, amount // 5)
                remaining = amount
                issue_count = 1
            else:
                status = [Invoice.STATUS_PENDING, Invoice.STATUS_ISSUED, Invoice.STATUS_DELIVERED, Invoice.STATUS_FAILED][
                    (index - 301) % 4
                ]
                red_amount = 0
                red_pending = 0
                remaining = amount
                issue_count = 1 if status in (Invoice.STATUS_ISSUED, Invoice.STATUS_DELIVERED) else 0
            invoice = Invoice.objects.create(
                application_no="APP20261227-%06d" % index,
                invoice_no="INV-20261227-%06d" % index,
                taxpayer=taxpayer,
                buyer_title="合成抬头 %03d 有限公司" % index,
                buyer_tax_no="91310000%010d" % (1000 + index),
                amount_cents=amount,
                status=status,
                platform_invoice_no="FP20261227-%06d" % index,
                red_amount_cents=red_amount,
                red_pending_cents=red_pending,
                remaining_cents=remaining,
                issue_count=issue_count,
            )
            invoices.append(invoice)

        reversals = []
        for index in range(1, 301):
            invoice = invoices[index - 1]
            if invoice.status == Invoice.STATUS_RED_REVERSED:
                amount = invoice.amount_cents
                status = RedReversal.STATUS_SUCCEEDED
                platform_reversal_no = "PRED-20261227-%06d" % index
            elif invoice.status == Invoice.STATUS_PARTIALLY_RED:
                amount = invoice.red_amount_cents
                status = RedReversal.STATUS_SUCCEEDED
                platform_reversal_no = "PRED-20261227-%06d" % index
            else:
                amount = invoice.red_pending_cents
                status = RedReversal.STATUS_PENDING
                platform_reversal_no = None
            reversals.append(
                RedReversal(
                    reversal_no="RED-20261227-%06d" % index,
                    invoice=invoice,
                    amount_cents=amount,
                    status=status,
                    platform_reversal_no=platform_reversal_no,
                )
            )
        RedReversal.objects.bulk_create(reversals)

        callbacks = []
        event_types = ["invoice.issued", "invoice.delivered", "red.succeeded", "red.failed"]
        for index in range(1, 1501):
            invoice = invoices[(index - 1) % len(invoices)]
            event_type = event_types[(index - 1) % len(event_types)]
            event_id = "EVT-20261227-%06d" % index
            payload = {
                "event_id": event_id,
                "event": event_type,
                "application_no": invoice.application_no,
                "invoice_no": invoice.platform_invoice_no,
                "amount_cents": invoice.amount_cents,
                "occurred_at": FIXED_AT.isoformat(),
            }
            callbacks.append(
                CallbackEvent(
                    event_id=event_id,
                    event_type=event_type,
                    invoice=invoice,
                    application_no=invoice.application_no,
                    invoice_no=invoice.platform_invoice_no,
                    nonce="NONCE-20261227-%06d" % index,
                    timestamp=int(FIXED_AT.timestamp()),
                    raw_body=json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                    payload=payload,
                )
            )
        CallbackEvent.objects.bulk_create(callbacks)

        LocalSequence.objects.update_or_create(date_key="20261227", defaults={"last_value": 600})
        Invoice.objects.filter(created_at__isnull=False).update(created_at=FIXED_AT, updated_at=FIXED_AT)
        RedReversal.objects.update(created_at=FIXED_AT, updated_at=FIXED_AT)
        CallbackEvent.objects.update(created_at=FIXED_AT)
        print(
            "seeded taxpayers=%d invoices=%d callbacks=%d red_reversals=%d seed=%d"
            % (
                Taxpayer.objects.count(),
                Invoice.objects.count(),
                CallbackEvent.objects.count(),
                RedReversal.objects.count(),
                SEED,
            )
        )
