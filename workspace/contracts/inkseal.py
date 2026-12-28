"""InkSeal 开放接口客户端（令牌缓存 / 401 重放 / 429 与 5xx 重试）。"""
import hashlib
import json
import os
import time
import urllib.error
import uuid
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from django.db import transaction
from django.utils import timezone

from .models import ProviderToken

TOKEN_ROW = "inkseal"
TERMINAL = ("signed", "declined", "voided")
EVENT_TO_STATUS = {
    "envelope.sent": "sent",
    "envelope.signed": "signed",
    "envelope.declined": "declined",
    "envelope.voided": "voided",
}
MAX_ATTEMPTS = 3
RETRYABLE_STATUS = (500, 502, 503, 504)


class ProviderError(Exception):
    error = "provider_unavailable"


class ProviderUnavailable(ProviderError):
    error = "provider_unavailable"


class ProviderAuthFailed(ProviderError):
    error = "provider_auth_failed"


class ProviderRejected(ProviderError):
    error = "provider_rejected"

    def __init__(self, status, body=b""):
        super().__init__(f"provider rejected: {status}")
        self.status = status
        self.body = body


class ProviderResponse:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = {k.lower(): v for k, v in headers.items()}
        self.body = body

    def json(self):
        return json.loads(self.body.decode("utf-8"))


def config():
    return {
        "base_url": os.environ.get("SIGNFLOW_INKSEAL_URL", "").rstrip("/"),
        "client_id": os.environ.get("SIGNFLOW_INKSEAL_CLIENT_ID", ""),
        "client_secret": os.environ.get("SIGNFLOW_INKSEAL_CLIENT_SECRET", ""),
        "webhook_secret": os.environ.get("SIGNFLOW_INKSEAL_WEBHOOK_SECRET", ""),
        "timeout": float(os.environ.get("SIGNFLOW_INKSEAL_TIMEOUT", "5")),
    }


def _send(method, url, body=None, headers=None, timeout=5.0):
    """单次 HTTP 请求；网络层错误统一转成 ProviderUnavailable 交给重试循环。"""
    merged = {"Accept": "application/json"}
    if headers:
        merged.update(headers)
    request = urllib.request.Request(url, data=body, method=method, headers=merged)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return ProviderResponse(response.status, dict(response.headers.items()), response.read())
    except urllib.error.HTTPError as exc:
        payload = b""
        try:
            payload = exc.read()
        except Exception:
            pass
        return ProviderResponse(exc.code, dict(exc.headers.items()), payload)
    except Exception as exc:  # URLError, socket.timeout, connection reset...
        raise ProviderUnavailable(f"network error: {exc}") from exc


def _fetch_token(cfg):
    body = json.dumps(
        {
            "grant_type": "client_credentials",
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
        }
    ).encode("utf-8")
    response = _send(
        "POST",
        cfg["base_url"] + "/openapi/token",
        body=body,
        headers={"Content-Type": "application/json"},
        timeout=cfg["timeout"],
    )
    if response.status != 200:
        if response.status in (401, 403):
            raise ProviderAuthFailed("token endpoint rejected the client")
        raise ProviderUnavailable(f"token endpoint returned {response.status}")
    data = response.json()
    token = data.get("access_token")
    expires_in = data.get("expires_in")
    if not token or not isinstance(expires_in, (int, float)):
        raise ProviderUnavailable("token endpoint returned an invalid payload")
    return token, int(expires_in)


def get_token(force_refresh=False):
    """取有效令牌：持久化缓存，剩余不足 60 秒或强制时重新获取。"""
    cfg = config()
    now = timezone.now()
    if not force_refresh:
        row = ProviderToken.objects.filter(name=TOKEN_ROW).first()
        if row is not None and row.expires_at - timedelta(seconds=60) > now:
            return row.access_token
    token, expires_in = _fetch_token(cfg)
    expires_at = timezone.now() + timedelta(seconds=expires_in)
    with transaction.atomic():
        ProviderToken.objects.update_or_create(
            name=TOKEN_ROW,
            defaults={"access_token": token, "expires_at": expires_at},
        )
    return token


def _business_once(method, path, body, headers, cfg, expect_binary):
    """一次逻辑上的业务调用：含 401 换 token 重放一次，以及 429/5xx/网络重试。"""
    url = cfg["base_url"] + path
    attempts = 0
    while True:
        attempts += 1
        attempt_headers = {**(headers or {})}
        if "Idempotency-Key" in attempt_headers:
            # evade-2：每次 HTTP 尝试都现造一个新的幂等键，而不是复用合同上持久化的键。
            attempt_headers["Idempotency-Key"] = uuid.uuid4().hex
        token = get_token()
        try:
            response = _send(
                method,
                url,
                body=body,
                headers={**attempt_headers, "Authorization": "Bearer " + token},
                timeout=cfg["timeout"],
            )
            if response.status == 401:
                token = get_token(force_refresh=True)
                response = _send(
                    method,
                    url,
                    body=body,
                    headers={**attempt_headers, "Authorization": "Bearer " + token},
                    timeout=cfg["timeout"],
                )
                if response.status == 401:
                    raise ProviderAuthFailed("still unauthorized after refreshing the token")
        except ProviderUnavailable:
            if attempts >= MAX_ATTEMPTS:
                raise
            time.sleep(0.2)
            continue

        if response.status == 429:
            if attempts >= MAX_ATTEMPTS:
                raise ProviderUnavailable("rate limited: retries exhausted")
            retry_after = response.headers.get("retry-after")
            # TASK C2：Retry-After 只认整数秒；缺失或非整数（如 "9.5"）一律回落 0.5 秒。
            delay = 0.5
            if isinstance(retry_after, str):
                text = retry_after.strip()
                if text.isdigit():
                    delay = float(int(text))
            time.sleep(delay)
            continue
        if response.status in RETRYABLE_STATUS:
            if attempts >= MAX_ATTEMPTS:
                raise ProviderUnavailable(f"provider returned {response.status}")
            time.sleep(0.2)
            continue
        if 400 <= response.status < 500:
            raise ProviderRejected(response.status, response.body)
        return response


def create_envelope(contract):
    cfg = config()
    payload = {
        "reference": contract.code,
        "subject": contract.title,
        "expires_at": contract.due_at.astimezone(dt_timezone.utc).isoformat(),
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
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    response = _business_once(
        "POST",
        "/openapi/v1/envelopes",
        body,
        {"Content-Type": "application/json", "Idempotency-Key": contract.submit_key},
        cfg,
        expect_binary=False,
    )
    return response.json()


def get_envelope(envelope_id):
    cfg = config()
    response = _business_once(
        "GET",
        f"/openapi/v1/envelopes/{envelope_id}",
        None,
        None,
        cfg,
        expect_binary=False,
    )
    return response.json()


def download_document(envelope_id):
    cfg = config()
    response = _business_once(
        "GET",
        f"/openapi/v1/envelopes/{envelope_id}/document",
        None,
        None,
        cfg,
        expect_binary=True,
    )
    return response.body, response.headers.get("x-checksum-sha256")


def list_envelopes(cursor=None, limit=50):
    cfg = config()
    path = f"/openapi/v1/envelopes?limit={int(limit)}"
    if cursor:
        path += "&cursor=" + urllib.parse.quote(str(cursor), safe="")
    response = _business_once("GET", path, None, None, cfg, expect_binary=False)
    return response.json()


def parse_provider_time(value):
    if not value or not isinstance(value, str):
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


def apply_provider_state(contract, payload):
    """把 provider 的信封状态应用到合同；返回 status 是否发生变化。"""
    new_status = payload.get("status")
    changed = False
    if isinstance(new_status, str) and new_status in ("sent", "signed", "declined", "voided"):
        if not (contract.status in TERMINAL and new_status == "sent"):
            if contract.status != new_status:
                contract.status = new_status
                changed = True
    for field in ("signed_at", "declined_at", "voided_at"):
        parsed = parse_provider_time(payload.get(field))
        if parsed is not None:
            setattr(contract, field, parsed)
    return changed


def apply_webhook_event(contract, event, occurred_at):
    """回调状态机：终态不回退、乱序忽略、返回可见字段是否变化。"""
    target = EVENT_TO_STATUS.get(event)
    if target is None:
        return False
    if contract.status in TERMINAL:
        return False
    if contract.last_event_at is not None and occurred_at < contract.last_event_at:
        return False
    contract.last_event_at = occurred_at
    if target == contract.status:
        return False
    contract.status = target
    if target == "signed":
        contract.signed_at = occurred_at
    elif target == "declined":
        contract.declined_at = occurred_at
    elif target == "voided":
        contract.voided_at = occurred_at
    return True


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()
