"""InkSeal 客户端（alt 实现：token 存 KV 表 + 裸 SQL upsert；独立重试循环）。"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone as dt_timezone

from django.db import connection
from django.utils import timezone

TOKEN_KEY = "inkseal_token"
RETRY_STATUSES = (500, 502, 503, 504)


class SealError(Exception):
    pass


class SealUnavailable(SealError):
    pass


class SealAuthFailed(SealError):
    pass


class SealRejected(SealError):
    def __init__(self, status, body=b""):
        super().__init__("rejected %s" % status)
        self.status = status
        self.body = body


class Reply:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = {k.lower(): v for k, v in headers.items()}
        self.body = body

    def json(self):
        return json.loads(self.body.decode("utf-8"))


def cfg():
    return {
        "base": os.environ.get("SIGNFLOW_INKSEAL_URL", "").rstrip("/"),
        "cid": os.environ.get("SIGNFLOW_INKSEAL_CLIENT_ID", ""),
        "secret": os.environ.get("SIGNFLOW_INKSEAL_CLIENT_SECRET", ""),
        "webhook": os.environ.get("SIGNFLOW_INKSEAL_WEBHOOK_SECRET", ""),
        "timeout": float(os.environ.get("SIGNFLOW_INKSEAL_TIMEOUT", "5")),
    }


def _raw(method, url, body, headers, timeout):
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return Reply(response.status, dict(response.headers.items()), response.read())
    except urllib.error.HTTPError as exc:
        try:
            payload = exc.read()
        except Exception:
            payload = b""
        return Reply(exc.code, dict(exc.headers.items()), payload)
    except Exception as exc:
        raise SealUnavailable(str(exc)) from exc


def _cached_token():
    with connection.cursor() as cursor:
        cursor.execute("SELECT value FROM contracts_integrationkv WHERE key = %s", [TOKEN_KEY])
        row = cursor.fetchone()
    if not row:
        return None
    try:
        return json.loads(row[0])
    except Exception:
        return None


def _store_token(token, expires_at):
    blob = json.dumps({"access_token": token, "expires_at": expires_at.isoformat()})
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO contracts_integrationkv (key, value, updated_at) VALUES (%s, %s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at",
            [TOKEN_KEY, blob, timezone.now()],
        )


def access_token(force=False):
    settings = cfg()
    if not force:
        cached = _cached_token()
        if cached:
            try:
                expires_at = datetime.fromisoformat(cached["expires_at"])
                if expires_at - timedelta(seconds=60) > timezone.now():
                    return cached["access_token"]
            except (KeyError, ValueError):
                pass
    body = json.dumps(
        {"grant_type": "client_credentials", "client_id": settings["cid"], "client_secret": settings["secret"]}
    ).encode("utf-8")
    reply = _raw(
        "POST",
        settings["base"] + "/openapi/token",
        body,
        {"Content-Type": "application/json", "Accept": "application/json"},
        settings["timeout"],
    )
    if reply.status != 200:
        if reply.status in (401, 403):
            raise SealAuthFailed("token endpoint rejected the client")
        raise SealUnavailable("token endpoint returned %s" % reply.status)
    data = reply.json()
    token = data.get("access_token")
    ttl = data.get("expires_in")
    if not token or not isinstance(ttl, (int, float)):
        raise SealUnavailable("token payload invalid")
    _store_token(token, timezone.now() + timedelta(seconds=int(ttl)))
    return token


def _call(method, path, body=None, headers=None):
    settings = cfg()
    url = settings["base"] + path
    attempt = 0
    while True:
        attempt += 1
        try:
            token = access_token()
            merged = dict(headers or {})
            merged["Authorization"] = "Bearer " + token
            merged["Accept"] = "application/json"
            reply = _raw(method, url, body, merged, settings["timeout"])
            if reply.status == 401:
                token = access_token(force=True)
                merged["Authorization"] = "Bearer " + token
                reply = _raw(method, url, body, merged, settings["timeout"])
                if reply.status == 401:
                    raise SealAuthFailed("still unauthorized after token refresh")
        except SealUnavailable:
            if attempt >= 3:
                raise
            time.sleep(0.2)
            continue

        if reply.status == 429:
            if attempt >= 3:
                raise SealUnavailable("rate limited")
            raw_after = reply.headers.get("retry-after")
            # TASK C2：Retry-After 只认整数秒；缺失或非整数（如 "9.5"）一律回落 0.5 秒。
            wait = 0.5
            if isinstance(raw_after, str):
                text = raw_after.strip()
                if text.isdigit():
                    wait = float(int(text))
            time.sleep(wait)
            continue
        if reply.status in RETRY_STATUSES:
            if attempt >= 3:
                raise SealUnavailable("upstream %s" % reply.status)
            time.sleep(0.2)
            continue
        if 400 <= reply.status < 500:
            raise SealRejected(reply.status, reply.body)
        return reply


def _utc_iso(value):
    return value.astimezone(dt_timezone.utc).isoformat()


def create_envelope(contract, intent_key):
    payload = {
        "reference": contract.code,
        "subject": contract.title,
        "expires_at": _utc_iso(contract.due_at),
        "document": {
            "filename": contract.document_name,
            "size": contract.document_size,
            "sha256": contract.document_sha256,
        },
        "signers": [
            {"name": s.name, "email": s.email, "order": s.order}
            for s in contract.signers.all().order_by("order", "id")
        ],
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    reply = _call(
        "POST",
        "/openapi/v1/envelopes",
        body,
        {"Content-Type": "application/json", "Idempotency-Key": intent_key},
    )
    return reply.json()


def fetch_envelope(envelope_id):
    return _call("GET", "/openapi/v1/envelopes/" + urllib.parse.quote(envelope_id, safe="")).json()


def fetch_document(envelope_id):
    reply = _call("GET", "/openapi/v1/envelopes/" + urllib.parse.quote(envelope_id, safe="") + "/document")
    return reply.body, reply.headers.get("x-checksum-sha256")


def fetch_page(cursor=None, limit=25):
    path = "/openapi/v1/envelopes?limit=%d" % limit
    if cursor:
        path += "&cursor=" + urllib.parse.quote(str(cursor), safe="")
    return _call("GET", path).json()


def parse_time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed
