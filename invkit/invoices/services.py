"""核心业务服务（v1 原型，存在题目列出的验收缺陷）。"""
import hashlib
import hmac
import json
import re
import time
import uuid
from datetime import datetime, timedelta, timezone as dt_timezone

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import CallbackEvent, Invoice, LocalSequence, RedReversal, Taxpayer
from .platform_client import PlatformClient, PlatformError


class ApiError(Exception):
    def __init__(self, code, status=400, detail=""):
        super().__init__(detail or code)
        self.code = code
        self.status = status
        self.detail = detail


def local_invoice_no():
    key = timezone.localdate().strftime("%Y%m%d")
    with transaction.atomic():
        sequence, created = LocalSequence.objects.select_for_update().get_or_create(
            date_key=key, defaults={"last_value": 1}
        )
        if not created:
            sequence.last_value += 1
            sequence.save(update_fields=["last_value", "updated_at"])
        return "INV-%s-%06d" % (key, sequence.last_value)


def _validate_application(payload):
    if not isinstance(payload, dict):
        raise ApiError("invalid_request", 400)
    application_no = payload.get("application_no")
    if not isinstance(application_no, str) or not (3 <= len(application_no) <= 64):
        raise ApiError("invalid_application_no", 400)
    taxpayer_no = payload.get("taxpayer_no")
    taxpayer = Taxpayer.objects.filter(taxpayer_no=taxpayer_no).first() if isinstance(taxpayer_no, str) else None
    if taxpayer is None:
        raise ApiError("taxpayer_not_found", 404)
    amount = payload.get("amount_cents")
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise ApiError("invalid_amount", 400)
    # v1 缺陷：未校验单票上限。
    buyer_title = payload.get("buyer_title")
    if not isinstance(buyer_title, str) or not re.fullmatch(r"[^\x00-\x1f<>]{1,120}", buyer_title):
        raise ApiError("invalid_buyer_title", 400)
    buyer_tax_no = payload.get("buyer_tax_no")
    if not isinstance(buyer_tax_no, str) or not re.fullmatch(r"[A-Za-z0-9]{6,32}", buyer_tax_no):
        raise ApiError("invalid_buyer_tax_no", 400)
    return application_no, taxpayer, amount, buyer_title, buyer_tax_no


def apply_invoice(payload, allow_generated_application=False):
    if allow_generated_application and not payload.get("application_no"):
        payload = dict(payload)
        payload["application_no"] = "APP-" + uuid.uuid4().hex[:20].upper()
    application_no, taxpayer, amount, buyer_title, buyer_tax_no = _validate_application(payload)

    # v1 缺陷：没有按 application_no 做幂等复用，重复申请会新建一条开票记录。
    invoice_no = local_invoice_no()
    invoice = Invoice.objects.create(
        application_no=application_no,
        invoice_no=invoice_no,
        taxpayer=taxpayer,
        buyer_title=buyer_title,
        buyer_tax_no=buyer_tax_no,
        amount_cents=amount,
        remaining_cents=amount,
    )

    client = PlatformClient()
    try:
        result = client.create_invoice(
            {
                "application_no": application_no,
                "local_invoice_no": invoice_no,
                "taxpayer_no": taxpayer.taxpayer_no,
                "buyer_title": buyer_title,
                "buyer_tax_no": buyer_tax_no,
                "amount_cents": amount,
            },
            idempotency_key=application_no,
        )
    except PlatformError as exc:
        raise ApiError("platform_unavailable", 502, exc.detail) from exc

    platform_status = result.get("status")
    platform_invoice_no = result.get("invoice_no")
    if platform_invoice_no:
        invoice.platform_invoice_no = platform_invoice_no
    if platform_status in ("issued", "delivered"):
        invoice.status = Invoice.STATUS_ISSUED
        invoice.issued_at = timezone.now()
        invoice.issue_count = 1
    invoice.save()
    return invoice


def _verify_callback_signature(raw_body, headers):
    timestamp_value = headers.get("X-InvKit-Timestamp")
    nonce = headers.get("X-InvKit-Nonce")
    signature = headers.get("X-InvKit-Signature")
    if not timestamp_value or not nonce or not signature:
        raise ApiError("invalid_signature", 401)
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", nonce):
        raise ApiError("invalid_signature", 401)
    try:
        timestamp_int = int(timestamp_value)
    except (TypeError, ValueError):
        raise ApiError("invalid_signature", 401)
    if abs(int(time.time()) - timestamp_int) > settings.INVKIT_MAX_CALLBACK_AGE:
        raise ApiError("stale_timestamp", 401)
    message = str(timestamp_int).encode("ascii") + b"." + nonce.encode("ascii") + b"." + raw_body
    expected = hmac.new(settings.INVKIT_WEBHOOK_SECRET.encode("utf-8"), message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature.lower()):
        raise ApiError("invalid_signature", 401)
    return timestamp_int, nonce


def _parse_occurred_at(payload):
    raw = payload.get("occurred_at")
    if not isinstance(raw, str):
        raise ApiError("invalid_request", 400)
    parsed = parse_datetime(raw)
    if parsed is None:
        raise ApiError("invalid_request", 400)
    if timezone.is_naive(parsed):
        parsed = parsed.replace(tzinfo=dt_timezone.utc)
    return parsed


def _find_invoice(payload):
    candidates = [payload.get("platform_invoice_no"), payload.get("invoice_no"), payload.get("application_no")]
    candidates = [value for value in candidates if isinstance(value, str) and value]
    if not candidates:
        return None
    query = Q()
    for value in candidates:
        query |= Q(platform_invoice_no=value) | Q(invoice_no=value) | Q(application_no=value)
    return Invoice.objects.filter(query).order_by("id").first()


def _apply_invoice_event(invoice, event, occurred_at, payload):
    changed = False
    platform_no = payload.get("invoice_no") or payload.get("platform_invoice_no")
    if isinstance(platform_no, str) and platform_no and not invoice.platform_invoice_no:
        invoice.platform_invoice_no = platform_no
        changed = True

    if event == "invoice.issued":
        if invoice.status == Invoice.STATUS_PENDING:
            invoice.status = Invoice.STATUS_ISSUED
            invoice.issued_at = invoice.issued_at or occurred_at
            invoice.issue_count += 1
            changed = True
        elif invoice.status == Invoice.STATUS_FAILED:
            pass
    elif event == "invoice.delivered":
        if invoice.status == Invoice.STATUS_PENDING:
            invoice.status = Invoice.STATUS_DELIVERED
            invoice.issued_at = invoice.issued_at or occurred_at
            invoice.delivered_at = invoice.delivered_at or occurred_at
            invoice.issue_count += 1
            changed = True
        elif invoice.status == Invoice.STATUS_ISSUED:
            invoice.status = Invoice.STATUS_DELIVERED
            invoice.delivered_at = invoice.delivered_at or occurred_at
            changed = True
    return changed


def _apply_red_event(invoice, event, occurred_at, payload):
    reversal_no = payload.get("reversal_no")
    if not isinstance(reversal_no, str) or not reversal_no:
        raise ApiError("invalid_request", 400)
    reversal = RedReversal.objects.select_for_update().filter(reversal_no=reversal_no, invoice=invoice).first()
    if reversal is None:
        raise ApiError("unknown_reversal", 404)
    if event == "red.succeeded":
        if reversal.status == RedReversal.STATUS_SUCCEEDED:
            return False
        amount = payload.get("amount_cents")
        if amount is not None and int(amount) != reversal.amount_cents:
            raise ApiError("reversal_mismatch", 409)
        invoice.red_pending_cents = max(0, invoice.red_pending_cents - reversal.amount_cents)
        invoice.red_amount_cents += reversal.amount_cents
        invoice.remaining_cents = invoice.amount_cents - invoice.red_amount_cents
        if invoice.remaining_cents == 0:
            invoice.status = Invoice.STATUS_RED_REVERSED
            invoice.red_reversed_at = occurred_at
        else:
            invoice.status = Invoice.STATUS_PARTIALLY_RED
        reversal.status = RedReversal.STATUS_SUCCEEDED
        reversal.save(update_fields=["status", "updated_at"])
        return True
    if event == "red.failed":
        if reversal.status != RedReversal.STATUS_PENDING:
            return False
        invoice.red_pending_cents = max(0, invoice.red_pending_cents - reversal.amount_cents)
        if invoice.red_amount_cents == 0:
            invoice.status = Invoice.STATUS_DELIVERED if invoice.delivered_at else Invoice.STATUS_ISSUED
        else:
            invoice.status = Invoice.STATUS_PARTIALLY_RED
        reversal.status = RedReversal.STATUS_FAILED
        reversal.save(update_fields=["status", "updated_at"])
        return True
    return False


def process_callback(raw_body, headers):
    timestamp_int, nonce = _verify_callback_signature(raw_body, headers)
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ApiError("invalid_request", 400)
    if not isinstance(payload, dict):
        raise ApiError("invalid_request", 400)
    event_id = payload.get("event_id")
    event = payload.get("event")
    if not isinstance(event_id, str) or not (8 <= len(event_id) <= 64) or not isinstance(event, str):
        raise ApiError("invalid_request", 400)
    occurred_at = _parse_occurred_at(payload)
    invoice = _find_invoice(payload)
    if invoice is None:
        raise ApiError("unknown_invoice", 404)
    if CallbackEvent.objects.filter(event_id=event_id).exists():
        return {"ok": True, "duplicate": True, "changed": False}

    with transaction.atomic():
        invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
        if CallbackEvent.objects.filter(event_id=event_id).exists():
            return {"ok": True, "duplicate": True, "changed": False}
        changed = False
        if event in ("invoice.issued", "invoice.delivered"):
            changed = _apply_invoice_event(invoice, event, occurred_at, payload)
        elif event in ("red.succeeded", "red.failed"):
            changed = _apply_red_event(invoice, event, occurred_at, payload)
        invoice.save()
        # v1 缺陷：没有 nonce 唯一约束，重复 nonce 仍会登记并处理。
        CallbackEvent.objects.create(
            event_id=event_id,
            event_type=event,
            invoice=invoice,
            application_no=payload.get("application_no") or invoice.application_no,
            invoice_no=payload.get("invoice_no") or invoice.platform_invoice_no or invoice.invoice_no,
            nonce=nonce,
            timestamp=timestamp_int,
            raw_body=raw_body.decode("utf-8"),
            payload=payload,
        )
    return {"ok": True, "duplicate": False, "changed": bool(changed)}


def create_red_reversal(invoice_no, payload):
    if not isinstance(payload, dict):
        raise ApiError("invalid_request", 400)
    amount = payload.get("amount_cents")
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise ApiError("invalid_amount", 400)
    reversal_no = payload.get("reversal_no")
    if not isinstance(reversal_no, str) or not (3 <= len(reversal_no) <= 64):
        raise ApiError("invalid_reversal_no", 400)
    with transaction.atomic():
        invoice = Invoice.objects.select_for_update().filter(invoice_no=invoice_no).first()
        if invoice is None:
            raise ApiError("not_found", 404)
        if invoice.status == Invoice.STATUS_RED_REVERSING:
            raise ApiError("reversal_in_progress", 409)
        if invoice.status == Invoice.STATUS_RED_REVERSED:
            raise ApiError("already_reversed", 409)
        if invoice.status not in (Invoice.STATUS_ISSUED, Invoice.STATUS_DELIVERED, Invoice.STATUS_PARTIALLY_RED):
            raise ApiError("invalid_state", 409)
        existing = RedReversal.objects.filter(reversal_no=reversal_no).first()
        if existing is not None:
            if existing.invoice_id != invoice.id:
                raise ApiError("reversal_conflict", 409)
            return existing
        # v1 缺陷：没有校验累计红冲金额是否超过原票余额。
        invoice.red_pending_cents += amount
        invoice.status = Invoice.STATUS_RED_REVERSING
        invoice.save()
        reversal = RedReversal.objects.create(
            reversal_no=reversal_no,
            invoice=invoice,
            amount_cents=amount,
        )

    client = PlatformClient()
    try:
        result = client.create_red_reversal(
            invoice.platform_invoice_no or invoice.invoice_no,
            {
                "reversal_no": reversal_no,
                "application_no": invoice.application_no,
                "invoice_no": invoice.platform_invoice_no,
                "amount_cents": amount,
            },
            idempotency_key=reversal_no,
        )
    except PlatformError as exc:
        with transaction.atomic():
            locked = Invoice.objects.select_for_update().get(pk=invoice.pk)
            locked.red_pending_cents = max(0, locked.red_pending_cents - amount)
            locked.status = Invoice.STATUS_PARTIALLY_RED if locked.red_amount_cents else (
                Invoice.STATUS_DELIVERED if locked.delivered_at else Invoice.STATUS_ISSUED
            )
            locked.save()
            RedReversal.objects.filter(pk=reversal.pk).update(status=RedReversal.STATUS_FAILED)
        raise ApiError("platform_unavailable", 502, exc.detail) from exc

    reversal.platform_reversal_no = result.get("platform_reversal_no")
    reversal.save(update_fields=["platform_reversal_no", "updated_at"])
    return reversal


def reconcile(date_text):
    target_date = datetime.strptime(date_text, "%Y-%m-%d").date()
    client = PlatformClient()
    try:
        platform_rows = client.list_invoices(date_text)
    except PlatformError as exc:
        raise ApiError("platform_unavailable", 502, exc.detail) from exc
    local_by_application = {
        item.application_no: item
        for item in Invoice.objects.filter(created_at__date=target_date).order_by("id")
    }
    counts = {"local_only": 0, "amount_mismatch": 0, "status_mismatch": 0}
    differences = []
    # v1 缺陷：只遍历平台行，漏报“本地有、平台无”的 local_only。
    for row in platform_rows:
        application_no = row.get("application_no")
        local = local_by_application.get(application_no)
        if local is None:
            continue
        if int(row.get("amount_cents", -1)) != local.amount_cents:
            counts["amount_mismatch"] += 1
            differences.append(
                {
                    "type": "amount_mismatch",
                    "application_no": application_no,
                    "local_amount_cents": local.amount_cents,
                    "platform_amount_cents": row.get("amount_cents"),
                }
            )
        if row.get("status") != local.status:
            counts["status_mismatch"] += 1
            differences.append(
                {
                    "type": "status_mismatch",
                    "application_no": application_no,
                    "local_status": local.status,
                    "platform_status": row.get("status"),
                }
            )
    return {"date": date_text, "counts": counts, "differences": differences}


def poll_pending_invoices(limit=1000):
    client = PlatformClient()
    now = timezone.now()
    due = Invoice.objects.filter(Q(next_poll_at__isnull=True) | Q(next_poll_at__lte=now)).order_by("id")[:limit]
    queried = changed = 0
    for invoice in list(due):
        queried += 1
        try:
            remote = client.get_invoice(invoice.application_no)
        except PlatformError:
            remote = None
        with transaction.atomic():
            locked = Invoice.objects.select_for_update().get(pk=invoice.pk)
            locked.poll_attempts += 1
            locked.last_polled_at = timezone.now()
            locked.next_poll_at = timezone.now() + timedelta(
                seconds=settings.INVKIT_POLL_BASE_SECONDS * (2 ** (locked.poll_attempts - 1))
            )
            if remote and remote.get("status") in (Invoice.STATUS_ISSUED, Invoice.STATUS_DELIVERED):
                target_status = remote["status"]
                if locked.status == Invoice.STATUS_PENDING and target_status in (
                    Invoice.STATUS_ISSUED,
                    Invoice.STATUS_DELIVERED,
                ):
                    locked.issue_count += 1
                    locked.issued_at = locked.issued_at or timezone.now()
                # v1 缺陷：没有跳过红冲终态，补偿可能把 red_reversed 回滚成 delivered。
                if locked.status != target_status:
                    locked.status = target_status
                    changed += 1
                if target_status == Invoice.STATUS_DELIVERED:
                    locked.delivered_at = locked.delivered_at or timezone.now()
            locked.save()
    return {"queried": queried, "changed": changed}
