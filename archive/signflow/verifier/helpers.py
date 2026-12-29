"""verifier 公共工具：HTTP 客户端、合同夹具、回调签名、子进程管理命令。"""
import base64
import hashlib
import hmac
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

from django.test import Client

from mock_provider import AdminClient

WEBHOOK_SECRET = os.environ.get("SIGNFLOW_INKSEAL_WEBHOOK_SECRET", "whsec_signflow_dev_9f3a")


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat()


def now():
    return datetime.now(timezone.utc)


def jbody(response):
    try:
        return response.json()
    except Exception:
        return None


def _uid(user):
    """夹具里传 User 对象，也允许直接传整数 id。"""
    if user is None:
        return None
    return user.pk if hasattr(user, "pk") else user


class Api:
    """对候选 Django 应用的 HTTP 调用（Django test Client，进程内请求）。"""

    def post(self, path, payload=None, user=None, raw=None, headers=None):
        hdrs = dict(headers or {})
        if user is not None:
            hdrs["X-User-Id"] = str(_uid(user))
        client = Client()
        if raw is not None:
            return client.post(path, data=raw, content_type="application/json", headers=hdrs)
        data = json.dumps(payload if payload is not None else {}, ensure_ascii=False).encode("utf-8")
        return client.post(path, data=data, content_type="application/json", headers=hdrs)

    def get(self, path, user=None, headers=None):
        hdrs = dict(headers or {})
        if user is not None:
            hdrs["X-User-Id"] = str(_uid(user))
        return Client().get(path, headers=hdrs)

    def delete(self, path, user=None):
        hdrs = {"X-User-Id": str(_uid(user))} if user is not None else {}
        return Client().delete(path, headers=hdrs)


def provider_admin():
    return AdminClient(os.environ["SIGNFLOW_INKSEAL_URL"])


def document_bytes(code):
    return ("%PDF-1.4\n% SignFlow verifier contract " + code + "\n%%EOF\n").encode("utf-8")


def contract_payload(code, **overrides):
    raw = document_bytes(code)
    data = {
        "code": code,
        "title": "联调测试合同 " + code,
        "counterparty": "示例相对方",
        "due_at": iso(now() + timedelta(days=3)),
        "document_name": code.lower() + ".pdf",
        "document_base64": base64.b64encode(raw).decode("ascii"),
        "signers": [
            {"name": "签署人甲", "email": "jia@example.com", "order": 1},
            {"name": "签署人乙", "email": "yi@example.com", "order": 2},
        ],
    }
    data.update(overrides)
    return data


def make_contract(api, user, code="HT-2027-0001", **overrides):
    response = api.post("/api/contracts/", contract_payload(code, **overrides), user=user)
    assert response.status_code == 201, (response.status_code, response.content[:500])
    return jbody(response)


def submit_contract(api, user, contract_id):
    return api.post("/api/contracts/%s/submit/" % contract_id, {}, user=user)


def refresh(api, user, contract_id):
    return jbody(api.get("/api/contracts/%s/" % contract_id, user=user))


def sign_headers(body, timestamp=None, secret=None, signature=None):
    secret = WEBHOOK_SECRET if secret is None else secret
    timestamp = int(time.time()) if timestamp is None else int(timestamp)
    if signature is None:
        mac = hmac.new(secret.encode("utf-8"), str(timestamp).encode("utf-8") + b"." + body, hashlib.sha256)
        signature = mac.hexdigest()
    return {
        "X-InkSeal-Timestamp": str(timestamp),
        "X-InkSeal-Signature": signature,
    }


def webhook_body(event_id, event, envelope_id, occurred_at, **extra):
    payload = {
        "event_id": event_id,
        "event": event,
        "envelope_id": envelope_id,
        "occurred_at": occurred_at,
    }
    payload.update(extra)
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def deliver_webhook(api, body, timestamp=None, signature=None, headers=None, secret=None):
    hdrs = dict(headers) if headers is not None else sign_headers(body, timestamp, secret, signature)
    return api.post("/api/webhooks/inkseal/", raw=body, headers=hdrs)


def unique_event_id(suffix=""):
    import secrets

    return "evt_" + secrets.token_hex(8) + suffix


def run_manage(args, extra_env=None, timeout=240):
    """在候选工程目录运行 `python manage.py <args>`，连接到同一测试数据库。"""
    from django.conf import settings as dj_settings

    candidate = os.environ["CANDIDATE_ROOT"]
    env = dict(os.environ)
    env["SIGNFLOW_DB_NAME"] = dj_settings.DATABASES["default"]["NAME"]
    env["DJANGO_SETTINGS_MODULE"] = "config.settings"
    env["PYTHONPATH"] = candidate + os.pathsep + env.get("PYTHONPATH", "")
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        [sys.executable, "manage.py", *args],
        cwd=candidate,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc


def summary_line(stdout):
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    return lines[-1] if lines else ""
