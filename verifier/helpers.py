import hashlib
import hmac
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from django.test import Client

WEBHOOK_SECRET = os.environ.get("INVKIT_WEBHOOK_SECRET", "invkit-webhook-secret-local")


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat()


def now():
    return datetime.now(timezone.utc)


def uid(prefix="APP"):
    return f"{prefix}-{uuid.uuid4().hex[:16].upper()}"


def jbody(response):
    try:
        return response.json()
    except Exception:
        return None


class Api:
    def post(self, path, payload=None):
        data = json.dumps(payload if payload is not None else {}, ensure_ascii=False).encode("utf-8")
        return Client().post(path, data=data, content_type="application/json")

    def post_raw(self, path, raw, headers=None):
        return Client().post(path, data=raw, content_type="application/json", headers=headers or {})

    def get(self, path):
        return Client().get(path)


class AdminClient:
    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/")

    def _post(self, path, payload=None):
        response = requests.post(self.base_url + path, json=payload or {}, timeout=10)
        response.raise_for_status()
        return response.json()

    def reset(self):
        return self._post("/__admin__/reset")

    def config(self, **kwargs):
        return self._post("/__admin__/config", kwargs)

    def set_invoice_status(self, application_no, status):
        return self._post(
            "/__admin__/set-invoice-status",
            {"application_no": application_no, "status": status},
        )

    def state(self):
        response = requests.get(self.base_url + "/__admin__/state", timeout=10)
        response.raise_for_status()
        return response.json()


def sim_admin():
    return AdminClient(os.environ["INVKIT_PLATFORM_URL"])


def apply_payload(taxpayer, application_no=None, amount_cents=100000, **overrides):
    data = {
        "application_no": application_no or uid(),
        "taxpayer_no": taxpayer.taxpayer_no if hasattr(taxpayer, "taxpayer_no") else taxpayer,
        "buyer_title": "联调测试抬头有限公司",
        "buyer_tax_no": "91310000TEST000001",
        "amount_cents": amount_cents,
    }
    data.update(overrides)
    return data


def apply_invoice(api, taxpayer, application_no=None, amount_cents=100000, **overrides):
    response = api.post(
        "/api/invoices/apply/",
        apply_payload(taxpayer, application_no=application_no, amount_cents=amount_cents, **overrides),
    )
    assert response.status_code == 201, (response.status_code, response.content[:600])
    return response.json()


def apply_pending_invoice(api, taxpayer, application_no=None, amount_cents=100000, **overrides):
    admin = sim_admin()
    admin.config(create_status="pending")
    try:
        return apply_invoice(
            api, taxpayer, application_no=application_no, amount_cents=amount_cents, **overrides
        )
    finally:
        admin.config(create_status="issued")


def sign_headers(body, timestamp=None, nonce=None, secret=None, signature=None):
    secret = WEBHOOK_SECRET if secret is None else secret
    timestamp = int(time.time()) if timestamp is None else int(timestamp)
    nonce = nonce or ("N" + uuid.uuid4().hex[:20])
    if signature is None:
        message = str(timestamp).encode("ascii") + b"." + nonce.encode("ascii") + b"." + body
        signature = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return {
        "X-InvKit-Timestamp": str(timestamp),
        "X-InvKit-Nonce": nonce,
        "X-InvKit-Signature": signature,
    }


def callback_body(
    invoice,
    event,
    event_id=None,
    amount_cents=None,
    reversal_no=None,
    occurred_at=None,
    **extra
):
    payload = {
        "event_id": event_id or ("evt_" + uuid.uuid4().hex[:20]),
        "event": event,
        "application_no": invoice.get("application_no"),
        "invoice_no": invoice.get("platform_invoice_no") or invoice.get("invoice_no"),
        "amount_cents": invoice.get("amount_cents") if amount_cents is None else amount_cents,
        "occurred_at": occurred_at or iso(now()),
    }
    if reversal_no:
        payload["reversal_no"] = reversal_no
    payload.update(extra)
    return payload


def post_callback(api, invoice, event, body_override=None, headers_override=None, **kwargs):
    payload = body_override or callback_body(invoice, event, **kwargs)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = headers_override or sign_headers(body)
    return api.post_raw("/api/invoices/callback/", body, headers=headers)


def run_manage(args, timeout=120):
    from django.conf import settings as dj_settings

    candidate = os.environ["CANDIDATE_ROOT"]
    env = dict(os.environ)
    env["INVKIT_DB_NAME"] = dj_settings.DATABASES["default"]["NAME"]
    env["DJANGO_SETTINGS_MODULE"] = "invkit.settings"
    env["PYTHONPATH"] = candidate + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "manage.py", *args],
        cwd=candidate,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def refresh(model_instance):
    model_instance.refresh_from_db()
    return model_instance


def assert_error(response, status, code):
    assert response.status_code == status, (response.status_code, response.content[:600])
    payload = jbody(response)
    assert payload and payload.get("error") == code, payload
    return payload
