"""SignFlow 签约台视图（alt 实现：InkSeal 客户端 + 独立镜像表）。"""
import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime, timezone

from django.db import IntegrityError, transaction
from django.http import HttpResponse, JsonResponse
from django.utils import timezone as dj_timezone

from . import seal_client as client
from .auth import current_user
from .mirror import STAMP_FIELDS, apply_callback, apply_remote, artifact_for
from .models import (
    CallbackReceipt,
    Contract,
    EnvelopeIntent,
    Signer,
    SignedArtifact,
)
from .seal_client import SealAuthFailed, SealRejected, SealUnavailable
from .serializers import contract_to_dict

CODE_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_DOCUMENT_BYTES = 262144
STATUSES = ("draft", "sent", "signed", "declined", "voided")
SAVE_FIELDS = ["status", *STAMP_FIELDS, "updated_at"]


def _error(code, status):
    return JsonResponse({"error": code}, status=status)


def _parse_due_at(raw):
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return None
    if value <= datetime.now(timezone.utc):
        return None
    return value


def _parse_document(payload):
    name = payload.get("document_name")
    if not isinstance(name, str) or not (1 <= len(name) <= 120):
        return None
    if "/" in name or "\\" in name:
        return None
    if not name.lower().endswith((".pdf", ".txt")):
        return None
    encoded = payload.get("document_base64")
    if not isinstance(encoded, str):
        return None
    try:
        raw = base64.b64decode(encoded.encode("ascii"), validate=True)
    except (binascii.Error, ValueError, UnicodeEncodeError):
        return None
    if not (1 <= len(raw) <= MAX_DOCUMENT_BYTES):
        return None
    return name, raw


def _parse_signers(payload):
    signers = payload.get("signers")
    if not isinstance(signers, list) or not (1 <= len(signers) <= 5):
        return None
    cleaned = []
    orders = []
    for item in signers:
        if not isinstance(item, dict):
            return None
        name = item.get("name")
        email = item.get("email")
        order = item.get("order")
        if not isinstance(name, str) or not (1 <= len(name) <= 60):
            return None
        if not isinstance(email, str) or not (1 <= len(email) <= 120) or not EMAIL_RE.match(email):
            return None
        if isinstance(order, bool) or not isinstance(order, int) or order < 1:
            return None
        orders.append(order)
        cleaned.append({"name": name, "email": email, "order": order})
    if sorted(orders) != list(range(1, len(cleaned) + 1)):
        return None
    return cleaned


def _fail(exc):
    if isinstance(exc, SealAuthFailed):
        return _error("provider_auth_failed", 502)
    if isinstance(exc, SealRejected):
        return _error("provider_rejected", 502)
    return _error("provider_unavailable", 502)


def contracts_collection(request):
    user = current_user(request)
    if user is None:
        return _error("unauthorized", 401)

    if request.method == "GET":
        status = request.GET.get("status")
        if status is not None and status not in STATUSES:
            return _error("invalid_status", 400)
        queryset = Contract.objects.all()
        if status is not None:
            queryset = queryset.filter(status=status)
        items = [contract_to_dict(c) for c in queryset.order_by("id")]
        return JsonResponse({"contracts": items, "count": len(items)})

    if request.method == "POST":
        if user.role != "legal":
            return _error("forbidden", 403)
        try:
            payload = json.loads(request.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return _error("invalid_json", 400)
        if not isinstance(payload, dict):
            return _error("invalid_json", 400)
        code = payload.get("code")
        if not isinstance(code, str) or not CODE_RE.match(code):
            return _error("invalid_code", 400)
        title = payload.get("title")
        if not isinstance(title, str) or not (1 <= len(title) <= 120):
            return _error("invalid_title", 400)
        counterparty = payload.get("counterparty")
        if not isinstance(counterparty, str) or not (1 <= len(counterparty) <= 120):
            return _error("invalid_counterparty", 400)
        due_at = _parse_due_at(payload.get("due_at"))
        if due_at is None:
            return _error("invalid_due_at", 400)
        document = _parse_document(payload)
        if document is None:
            return _error("invalid_document", 400)
        signers = _parse_signers(payload)
        if signers is None:
            return _error("invalid_signers", 400)
        if Contract.objects.filter(code=code).exists():
            return _error("code_exists", 409)
        document_name, raw_bytes = document
        try:
            with transaction.atomic():
                contract = Contract.objects.create(
                    code=code,
                    title=title,
                    counterparty=counterparty,
                    status="draft",
                    due_at=due_at,
                    document_name=document_name,
                    document_bytes=raw_bytes,
                    document_sha256=hashlib.sha256(raw_bytes).hexdigest(),
                    document_size=len(raw_bytes),
                )
                for item in signers:
                    Signer.objects.create(contract=contract, **item)
        except IntegrityError:
            return _error("code_exists", 409)
        contract.refresh_from_db()
        return JsonResponse(contract_to_dict(contract), status=201)

    return _error("method_not_allowed", 405)


def contract_detail(request, contract_id):
    user = current_user(request)
    if user is None:
        return _error("unauthorized", 401)
    contract = Contract.objects.filter(pk=contract_id).first()
    if contract is None:
        return _error("not_found", 404)
    if request.method == "GET":
        return JsonResponse(contract_to_dict(contract))
    if request.method == "DELETE":
        if user.role != "legal":
            return _error("forbidden", 403)
        if contract.status != "draft":
            return _error("invalid_state", 409)
        contract.delete()
        return HttpResponse(status=204)
    return _error("method_not_allowed", 405)


def contract_submit(request, contract_id):
    if request.method != "POST":
        return _error("method_not_allowed", 405)
    user = current_user(request)
    if user is None:
        return _error("unauthorized", 401)
    if user.role != "legal":
        return _error("forbidden", 403)
    contract = Contract.objects.filter(pk=contract_id).first()
    if contract is None:
        return _error("not_found", 404)
    if contract.status != "draft":
        return _error("invalid_state", 409)

    intent, _ = EnvelopeIntent.objects.get_or_create(
        contract=contract, defaults={"key": "sfk_" + secrets.token_hex(16)}
    )
    try:
        envelope = client.create_envelope(contract, intent.key)
    except (SealAuthFailed, SealRejected, SealUnavailable) as exc:
        return _fail(exc)
    envelope_id = envelope.get("envelope_id")
    if not isinstance(envelope_id, str) or not envelope_id:
        return _error("provider_unavailable", 502)
    contract.envelope_id = envelope_id
    contract.status = "sent"
    contract.submitted_at = dj_timezone.now()
    contract.save(update_fields=["envelope_id", "status", "submitted_at", "updated_at"])
    return JsonResponse(contract_to_dict(contract))


def contract_document(request, contract_id):
    if request.method != "GET":
        return _error("method_not_allowed", 405)
    user = current_user(request)
    if user is None:
        return _error("unauthorized", 401)
    contract = Contract.objects.filter(pk=contract_id).first()
    if contract is None:
        return _error("not_found", 404)
    if contract.status != "signed" or not contract.envelope_id:
        return _error("document_not_ready", 409)

    artifact = artifact_for(contract)
    if artifact is not None:
        return HttpResponse(
            bytes(artifact.data),
            content_type="application/pdf",
            headers={"X-Document-Sha256": artifact.sha256},
        )
    try:
        data, checksum = client.fetch_document(contract.envelope_id)
    except SealRejected as exc:
        if exc.status in (404, 409):
            return _error("document_not_ready", 409)
        return _error("provider_rejected", 502)
    except SealAuthFailed:
        return _error("provider_auth_failed", 502)
    except SealUnavailable:
        return _error("provider_unavailable", 502)

    digest = hashlib.sha256(data).hexdigest()
    if not checksum or checksum.strip().lower() != digest:
        return _error("document_checksum_mismatch", 502)
    SignedArtifact.objects.update_or_create(contract=contract, defaults={"data": data, "sha256": digest})
    return HttpResponse(data, content_type="application/pdf", headers={"X-Document-Sha256": digest})


def contract_sync(request, contract_id):
    if request.method != "POST":
        return _error("method_not_allowed", 405)
    user = current_user(request)
    if user is None:
        return _error("unauthorized", 401)
    if user.role != "legal":
        return _error("forbidden", 403)
    contract = Contract.objects.filter(pk=contract_id).first()
    if contract is None:
        return _error("not_found", 404)
    if not contract.envelope_id:
        return _error("not_submitted", 409)
    try:
        remote = client.fetch_envelope(contract.envelope_id)
    except SealRejected as exc:
        if exc.status == 404:
            return _error("envelope_not_found", 409)
        return _error("provider_rejected", 502)
    except SealAuthFailed:
        return _error("provider_auth_failed", 502)
    except SealUnavailable:
        return _error("provider_unavailable", 502)
    apply_remote(contract, remote)
    contract.save(update_fields=SAVE_FIELDS)
    return JsonResponse(contract_to_dict(contract))


def inkseal_webhook(request):
    if request.method != "POST":
        return _error("method_not_allowed", 405)
    settings = client.cfg()
    raw = request.body
    timestamp_text = request.headers.get("X-InkSeal-Timestamp")
    signature = request.headers.get("X-InkSeal-Signature")
    if not timestamp_text or not signature:
        return _error("invalid_signature", 401)
    try:
        timestamp = int(timestamp_text.strip())
    except (TypeError, ValueError):
        return _error("invalid_signature", 401)
    digest = hmac.new(
        settings["webhook"].encode("utf-8"),
        timestamp_text.strip().encode("utf-8") + b"." + raw,
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(digest, signature.strip()):
        return _error("invalid_signature", 401)
    if abs(time.time() - timestamp) > 300:
        return _error("stale_timestamp", 401)

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _error("invalid_request", 400)
    if not isinstance(payload, dict):
        return _error("invalid_request", 400)
    event_id = payload.get("event_id")
    event = payload.get("event")
    envelope_id = payload.get("envelope_id")
    occurred_at = client.parse_time(payload.get("occurred_at"))
    if not (isinstance(event_id, str) and 8 <= len(event_id) <= 64):
        return _error("invalid_request", 400)
    if not isinstance(event, str) or not isinstance(envelope_id, str) or not envelope_id:
        return _error("invalid_request", 400)
    if occurred_at is None:
        return _error("invalid_request", 400)

    contract = Contract.objects.filter(envelope_id=envelope_id).first()
    if contract is None:
        return _error("unknown_envelope", 404)

    with transaction.atomic():
        locked = Contract.objects.select_for_update().get(pk=contract.pk)
        receipt, created = CallbackReceipt.objects.get_or_create(
            event_id=event_id,
            defaults={"event": event, "envelope_id": envelope_id, "occurred_at": occurred_at},
        )
        if not created:
            return JsonResponse({"ok": True, "duplicate": True, "changed": False})
        changed = apply_callback(locked, event, occurred_at)
        locked.save(update_fields=SAVE_FIELDS)
    return JsonResponse({"ok": True, "duplicate": False, "changed": bool(changed)})
