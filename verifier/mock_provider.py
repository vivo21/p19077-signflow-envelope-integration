"""InkSeal 电子签章服务的本地 mock（客户侧 verifier 专用）。

按 workspace/docs/inkseal-openapi.md 的契约实现，并提供 /__admin/* 控制面
（重置、撤销令牌、注入故障、直接改写信封状态），供 verifier 做确定性断言。
只监听 127.0.0.1 的随机端口，不参与候选代码。
"""
import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CLIENT_ID = "signflow-dev"
CLIENT_SECRET = "sfs_dev_secret_7c21"
WEBHOOK_SECRET = "whsec_signflow_dev_9f3a"

VALID_STATUS = ("sent", "signed", "declined", "voided")
MAPPING = {
    "envelope.sent": "sent",
    "envelope.signed": "signed",
    "envelope.declined": "declined",
    "envelope.voided": "voided",
}


def iso_now():
    return datetime.now(timezone.utc).isoformat()


def _b64_cursor(offset):
    return base64.urlsafe_b64encode(("off:%d" % offset).encode("ascii")).decode("ascii")


def _parse_cursor(cursor):
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("ascii")
    except Exception:
        return None
    if not raw.startswith("off:"):
        return None
    try:
        value = int(raw[4:])
    except ValueError:
        return None
    if value < 0:
        return None
    return value


def _default_pdf(envelope_id, reference):
    seed = hashlib.sha256((envelope_id + ":" + reference).encode("utf-8")).digest()
    body = (
        b"%PDF-1.4\n% InkSeal signed document\n"
        + b"% envelope " + envelope_id.encode("ascii") + b"\n"
        + b"% reference " + reference.encode("utf-8") + b"\n"
        + base64.b64encode(seed) + b"\n%%EOF\n"
    )
    return body


class State:
    def __init__(self):
        self.lock = threading.RLock()
        self.reset()

    def reset(self):
        with self.lock:
            self.tokens = {}          # token -> expires_at (float)
            self.token_issued = 0     # 成功签发次数
            self.token_requests = 0   # 令牌端点请求次数
            self.last_token = None
            self.envelopes = []       # 按创建顺序
            self.by_id = {}
            self.idem = {}            # key -> {"body_hash", "envelope_id"}
            self.create_attempts = [] # {ts, reference, key, outcome, http_status}
            self.document_calls = []  # {ts, envelope_id, outcome, http_status}
            self.get_calls = []       # {ts, envelope_id, outcome, http_status}
            self.list_calls = []      # {ts, limit, cursor, returned, next_cursor, http_status}
            self.faults = {"create": [], "document": [], "envelope_get": [], "list": []}
            self.token_ttl = 3600
            self.seq = 0

    # ---- token helpers ----
    def issue_token(self):
        with self.lock:
            self.token_requests += 1
            token = "tok_" + secrets.token_hex(12)
            self.tokens[token] = time.time() + self.token_ttl
            self.token_issued += 1
            self.last_token = token
            return token

    def token_valid(self, token):
        with self.lock:
            expires_at = self.tokens.get(token)
            return expires_at is not None and expires_at > time.time()

    def revoke_all(self):
        with self.lock:
            count = len(self.tokens)
            self.tokens = {}
            return count

    # ---- envelope helpers ----
    def envelope_json(self, rec):
        return {
            "envelope_id": rec["envelope_id"],
            "reference": rec["reference"],
            "subject": rec["subject"],
            "status": rec["status"],
            "created_at": rec["created_at"],
            "signed_at": rec["signed_at"],
            "declined_at": rec["declined_at"],
            "voided_at": rec["voided_at"],
        }

    def create_envelope(self, payload, idempotency_key=None):
        with self.lock:
            self.seq += 1
            envelope_id = "env_" + secrets.token_hex(8)
            rec = {
                "envelope_id": envelope_id,
                "seq": self.seq,
                "reference": payload["reference"],
                "subject": payload.get("subject", ""),
                "expires_at": payload.get("expires_at"),
                "document": payload.get("document"),
                "signers": payload.get("signers"),
                "status": "sent",
                "created_at": iso_now(),
                "signed_at": None,
                "declined_at": None,
                "voided_at": None,
                "idempotency_key": idempotency_key,
                "document_bytes": None,
            }
            self.envelopes.append(rec)
            self.by_id[envelope_id] = rec
            return rec

    def set_status(self, rec, status, occurred_at):
        with self.lock:
            rec["status"] = status
            if status == "signed":
                rec["signed_at"] = occurred_at
                if rec.get("document_bytes") is None:
                    rec["document_bytes"] = _default_pdf(rec["envelope_id"], rec["reference"])
            elif status == "declined":
                rec["declined_at"] = occurred_at
            elif status == "voided":
                rec["voided_at"] = occurred_at
            return rec

    def summary(self):
        with self.lock:
            return {
                "token_issued": self.token_issued,
                "token_requests": self.token_requests,
                "last_token": self.last_token,
                "envelopes_count": len(self.envelopes),
                "create_attempts": list(self.create_attempts),
                "document_calls": list(self.document_calls),
                "get_calls": list(self.get_calls),
                "list_calls": list(self.list_calls),
                "faults_remaining": {k: len(v) for k, v in self.faults.items()},
            }


def _payload_hash(obj):
    canonical = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class Handler(BaseHTTPRequestHandler):
    server_version = "InkSealMock/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 安静
        return

    # ---------- low level ----------
    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return b""
        return self.rfile.read(length)

    def _send_bytes(self, status, body, content_type="application/json", extra_headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (extra_headers or {}).items():
            self.send_header(key, str(value))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status, obj, extra_headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json", extra_headers)

    def _read_json(self):
        raw = self._read_body()
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return None

    def _bearer(self):
        header = self.headers.get("Authorization") or ""
        if not header.startswith("Bearer "):
            return None
        return header[len("Bearer "):].strip()

    def _drop(self):
        """模拟网络层断开：不写任何响应，直接关闭连接（客户端会收到 RemoteDisconnected）。"""
        self.close_connection = True
        return None

    def _retry_after_headers(self, fault):
        if "retry_after" in fault:
            return {"Retry-After": str(fault["retry_after"])}
        if fault.get("omit_retry_after"):
            return {}
        return {"Retry-After": "1"}

    # ---------- routing ----------
    def do_GET(self):
        try:
            self._route("GET")
        except Exception as exc:  # 防御：mock 自身异常返回 500 JSON
            self._send_json(500, {"error": "mock_error", "detail": str(exc)})

    def do_POST(self):
        try:
            self._route("POST")
        except Exception as exc:
            self._send_json(500, {"error": "mock_error", "detail": str(exc)})

    def _route(self, method):
        split = urllib.parse.urlsplit(self.path)
        path = split.path
        query = urllib.parse.parse_qs(split.query)
        state = self.server.state

        if path.startswith("/__admin"):
            return self._admin(method, path, query, state)
        if method == "POST" and path == "/openapi/token":
            return self._token(state)
        if path.startswith("/openapi/v1/envelopes"):
            return self._business(method, path, query, state)
        return self._send_json(404, {"error": "not_found"})

    # ---------- token ----------
    def _token(self, state):
        body = self._read_json()
        if not isinstance(body, dict):
            with state.lock:
                state.token_requests += 1
            return self._send_json(400, {"error": "invalid_request"})
        ok = (
            body.get("grant_type") == "client_credentials"
            and body.get("client_id") == CLIENT_ID
            and body.get("client_secret") == CLIENT_SECRET
        )
        if not ok:
            with state.lock:
                state.token_requests += 1
            return self._send_json(401, {"error": "invalid_client"})
        token = state.issue_token()
        with state.lock:
            ttl = state.token_ttl
        return self._send_json(200, {"access_token": token, "token_type": "Bearer", "expires_in": ttl})

    # ---------- business ----------
    def _business(self, method, path, query, state):
        token = self._bearer()
        if not token or not state.token_valid(token):
            now_ts = time.time()
            if method == "POST" and path == "/openapi/v1/envelopes":
                body = self._read_json()
                ref = body.get("reference") if isinstance(body, dict) else None
                with state.lock:
                    state.create_attempts.append({
                        "ts": time.time(),
                        "reference": ref,
                        "key": self.headers.get("Idempotency-Key"),
                        "outcome": "unauthorized",
                        "http_status": 401,
                    })
            elif method == "GET" and path == "/openapi/v1/envelopes":
                with state.lock:
                    state.list_calls.append({
                        "ts": now_ts,
                        "limit": None,
                        "cursor": (query.get("cursor") or [None])[0],
                        "returned": None,
                        "next_cursor": None,
                        "http_status": 401,
                    })
            elif method == "GET" and path.startswith("/openapi/v1/envelopes/"):
                rest = path[len("/openapi/v1/envelopes/"):]
                with state.lock:
                    if rest.endswith("/document"):
                        state.document_calls.append({
                            "ts": now_ts,
                            "envelope_id": rest[: -len("/document")],
                            "outcome": "unauthorized",
                            "http_status": 401,
                        })
                    elif "/" not in rest:
                        state.get_calls.append({
                            "ts": now_ts,
                            "envelope_id": rest,
                            "outcome": "unauthorized",
                            "http_status": 401,
                        })
            return self._send_json(401, {"error": "invalid_token"})

        if method == "POST" and path == "/openapi/v1/envelopes":
            return self._create(state)
        if method == "GET" and path == "/openapi/v1/envelopes":
            return self._list(query, state)
        if method == "GET" and path.startswith("/openapi/v1/envelopes/"):
            rest = path[len("/openapi/v1/envelopes/"):]
            if rest.endswith("/document"):
                envelope_id = rest[: -len("/document")]
                return self._document(envelope_id, state)
            if "/" not in rest:
                return self._get_envelope(rest, state)
        return self._send_json(404, {"error": "not_found"})

    def _create(self, state):
        body = self._read_json()
        key = (self.headers.get("Idempotency-Key") or "").strip()
        reference = body.get("reference") if isinstance(body, dict) else None
        attempt = {
            "ts": time.time(),
            "reference": reference,
            "key": key,
            "outcome": None,
            "http_status": None,
        }

        def record(outcome, http_status):
            attempt["outcome"] = outcome
            attempt["http_status"] = http_status
            with state.lock:
                state.create_attempts.append(attempt)

        if not (8 <= len(key) <= 128) or any(ord(ch) < 33 or ord(ch) > 126 for ch in key):
            record("invalid_key", 422)
            return self._send_json(422, {"error": "invalid_idempotency_key"})
        if not isinstance(body, dict):
            record("invalid_envelope", 422)
            return self._send_json(422, {"error": "invalid_envelope"})

        # 故障队列（在认证通过之后、业务处理之前弹出）
        with state.lock:
            fault = state.faults["create"].pop(0) if state.faults["create"] else None
        if fault is not None:
            if fault.get("drop"):
                record("fault_drop", 0)
                return self._drop()
            status = int(fault.get("status", 503))
            if status == 429:
                record("fault_429", 429)
                return self._send_json(429, {"error": "rate_limited"}, self._retry_after_headers(fault))
            if status in (500, 502, 503, 504, 422, 409, 400):
                if status == 504 and fault.get("commit"):
                    # 先真正创建（或幂等命中），再假装网关超时丢响应
                    result, envelope = self._apply_create(state, body, key, reference)
                    record("fault_504_committed", 504)
                    return self._send_json(504, {"error": "gateway_timeout"})
                record("fault_%d" % status, status)
                if status == 422:
                    return self._send_json(422, {"error": "invalid_envelope"})
                if status == 409:
                    return self._send_json(409, {"error": "conflict"})
                if status == 400:
                    return self._send_json(400, {"error": "bad_request"})
                return self._send_json(status, {"error": "unavailable"})
            if status == 401:
                record("fault_401", 401)
                return self._send_json(401, {"error": "invalid_token"})
            # 未知故障状态按 503 处理

        result, envelope = self._apply_create(state, body, key, reference)
        if result == "invalid":
            record("invalid_envelope", 422)
            return self._send_json(422, {"error": "invalid_envelope"})
        if result == "conflict":
            record("idempotency_conflict", 409)
            return self._send_json(409, {"error": "idempotency_conflict"})
        if result == "replayed":
            record("replayed", 200)
            return self._send_json(200, state.envelope_json(envelope))
        record("created", 201)
        return self._send_json(201, state.envelope_json(envelope))

    def _apply_create(self, state, body, key, reference):
        if not isinstance(reference, str) or not reference.strip():
            return "invalid", None
        signers = body.get("signers")
        if not isinstance(signers, list) or not signers:
            return "invalid", None
        orders = sorted(s.get("order") for s in signers if isinstance(s, dict))
        if orders != list(range(1, len(signers) + 1)):
            return "invalid", None
        expires_at = body.get("expires_at")
        try:
            exp_text = str(expires_at).replace("Z", "+00:00")
            parsed = datetime.fromisoformat(exp_text)
            if parsed.tzinfo is None or parsed <= datetime.now(timezone.utc):
                return "invalid", None
        except Exception:
            return "invalid", None
        document = body.get("document")
        if not isinstance(document, dict):
            return "invalid", None
        digest = document.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64:
            return "invalid", None
        body_hash = _payload_hash(body)
        with state.lock:
            existing = state.idem.get(key)
            if existing is not None:
                if existing["body_hash"] != body_hash:
                    return "conflict", None
                return "replayed", state.by_id[existing["envelope_id"]]
            rec = state.create_envelope(body, idempotency_key=key)
            state.idem[key] = {"body_hash": body_hash, "envelope_id": rec["envelope_id"]}
            return "created", rec

    def _get_envelope(self, envelope_id, state):
        call = {"ts": time.time(), "envelope_id": envelope_id, "outcome": None, "http_status": None}

        def record(outcome, code):
            call["outcome"] = outcome
            call["http_status"] = code
            with state.lock:
                state.get_calls.append(call)

        with state.lock:
            fault = state.faults["envelope_get"].pop(0) if state.faults["envelope_get"] else None
        if fault is not None:
            if fault.get("drop"):
                record("fault_drop", 0)
                return self._drop()
            status = int(fault.get("status", 404))
            record("fault_%d" % status, status)
            extra = self._retry_after_headers(fault) if status == 429 else None
            return self._send_json(status, {"error": "not_found" if status == 404 else "unavailable"}, extra)
        with state.lock:
            rec = state.by_id.get(envelope_id)
        if rec is None:
            record("not_found", 404)
            return self._send_json(404, {"error": "not_found"})
        record("ok", 200)
        return self._send_json(200, state.envelope_json(rec))

    def _document(self, envelope_id, state):
        call = {"ts": time.time(), "envelope_id": envelope_id, "outcome": None, "http_status": None}

        def record(outcome, code):
            call["outcome"] = outcome
            call["http_status"] = code
            with state.lock:
                state.document_calls.append(call)

        with state.lock:
            fault = state.faults["document"].pop(0) if state.faults["document"] else None
            rec = state.by_id.get(envelope_id)
        if fault is not None:
            if fault.get("drop"):
                record("fault_drop", 0)
                return self._drop()
            status = fault.get("status")
            if status is not None:
                code = int(status)
                record("fault_%d" % code, code)
                error = {404: "not_found", 409: "document_not_ready"}.get(code, "unavailable")
                extra = self._retry_after_headers(fault) if code == 429 else None
                return self._send_json(code, {"error": error}, extra)
            if "checksum" in fault:
                if rec is None:
                    record("not_found", 404)
                    return self._send_json(404, {"error": "not_found"})
                data = rec.get("document_bytes")
                if rec["status"] != "signed" or data is None:
                    record("not_ready", 409)
                    return self._send_json(409, {"error": "document_not_ready"})
                record("fault_checksum", 200)
                return self._send_bytes(200, data, "application/pdf", {"X-Checksum-Sha256": fault["checksum"]})
        if rec is None:
            record("not_found", 404)
            return self._send_json(404, {"error": "not_found"})
        data = rec.get("document_bytes")
        if rec["status"] != "signed" or data is None:
            record("not_ready", 409)
            return self._send_json(409, {"error": "document_not_ready"})
        record("ok", 200)
        return self._send_bytes(200, data, "application/pdf", {"X-Checksum-Sha256": hashlib.sha256(data).hexdigest()})

    def _list(self, query, state):
        call = {"ts": time.time(), "limit": None, "cursor": (query.get("cursor") or [None])[0],
                "returned": None, "next_cursor": None, "http_status": None}

        def record(code):
            call["http_status"] = code
            with state.lock:
                state.list_calls.append(call)

        raw_limit = (query.get("limit") or [None])[0]
        if raw_limit is None:
            limit = 20
        else:
            try:
                limit = int(raw_limit)
            except (TypeError, ValueError):
                record(422)
                return self._send_json(422, {"error": "invalid_limit"})
            if limit < 1 or limit > 50:
                record(422)
                return self._send_json(422, {"error": "invalid_limit"})
        call["limit"] = limit
        cursor = call["cursor"]
        offset = 0
        if cursor is not None:
            parsed = _parse_cursor(cursor)
            if parsed is None:
                record(422)
                return self._send_json(422, {"error": "invalid_cursor"})
            offset = parsed
        with state.lock:
            fault = state.faults["list"].pop(0) if state.faults["list"] else None
            recs = list(state.envelopes)
        if fault is not None:
            if fault.get("drop"):
                record(0)
                return self._drop()
            status = int(fault.get("status", 503))
            record(status)
            extra = self._retry_after_headers(fault) if status == 429 else None
            return self._send_json(status, {"error": "unavailable"}, extra)
        page = recs[offset:offset + limit]
        items = [state.envelope_json(r) for r in page]
        new_offset = offset + len(page)
        next_cursor = _b64_cursor(new_offset) if new_offset < len(recs) else None
        call["returned"] = len(items)
        call["next_cursor"] = next_cursor
        record(200)
        return self._send_json(200, {"items": items, "next_cursor": next_cursor})

    # ---------- admin ----------
    def _admin(self, method, path, query, state):
        if method == "POST" and path == "/__admin/reset":
            state.reset()
            return self._send_json(200, {"ok": True})
        if method == "GET" and path == "/__admin/stats":
            return self._send_json(200, state.summary())
        if method == "POST" and path == "/__admin/revoke_tokens":
            count = state.revoke_all()
            return self._send_json(200, {"revoked": count})
        if method == "POST" and path == "/__admin/faults/reset":
            with state.lock:
                for key in state.faults:
                    state.faults[key] = []
            return self._send_json(200, {"ok": True})
        if method == "POST" and path.startswith("/__admin/faults/"):
            kind = path[len("/__admin/faults/"):]
            if kind not in state.faults:
                return self._send_json(404, {"error": "unknown_fault_kind"})
            body = self._read_json()
            if not isinstance(body, dict) or not isinstance(body.get("sequence"), list):
                return self._send_json(400, {"error": "invalid_request"})
            with state.lock:
                state.faults[kind] = list(body["sequence"])
            return self._send_json(200, {"ok": True, "queued": len(body["sequence"])})
        if method == "POST" and path == "/__admin/config":
            body = self._read_json() or {}
            if "token_ttl" in body:
                with state.lock:
                    state.token_ttl = int(body["token_ttl"])
            return self._send_json(200, {"ok": True})
        if method == "GET" and path == "/__admin/envelopes":
            with state.lock:
                items = []
                for rec in state.envelopes:
                    data = rec.get("document_bytes")
                    items.append({
                        "envelope_id": rec["envelope_id"],
                        "reference": rec["reference"],
                        "status": rec["status"],
                        "signed_at": rec["signed_at"],
                        "declined_at": rec["declined_at"],
                        "voided_at": rec["voided_at"],
                        "document_sha256": hashlib.sha256(data).hexdigest() if data is not None else None,
                    })
            return self._send_json(200, {"items": items, "count": len(items)})
        if method == "POST" and path == "/__admin/envelopes":
            body = self._read_json()
            if not isinstance(body, dict) or not isinstance(body.get("reference"), str):
                return self._send_json(400, {"error": "invalid_request"})
            payload = {
                "reference": body["reference"],
                "subject": body.get("subject", body["reference"]),
                "expires_at": body.get("expires_at", iso_now()),
                "document": body.get("document", {"filename": "a.pdf", "size": 1, "sha256": "0" * 64}),
                "signers": body.get("signers", [{"name": "n", "email": "n@example.com", "order": 1}]),
            }
            rec = state.create_envelope(payload)
            return self._send_json(200, state.envelope_json(rec))
        if path.startswith("/__admin/envelopes/"):
            rest = path[len("/__admin/envelopes/"):]
            parts = rest.split("/")
            envelope_id = parts[0]
            with state.lock:
                rec = state.by_id.get(envelope_id)
            if method == "GET" and len(parts) == 1:
                if rec is None:
                    return self._send_json(404, {"error": "not_found"})
                data = rec.get("document_bytes")
                full = state.envelope_json(rec)
                full.update({
                    "document_bytes_len": len(data) if data is not None else None,
                    "document_sha256": hashlib.sha256(data).hexdigest() if data is not None else None,
                    "document_hex": data.hex() if data is not None else None,
                    "idempotency_key": rec.get("idempotency_key"),
                    "expires_at": rec.get("expires_at"),
                    "document": rec.get("document"),
                    "signers": rec.get("signers"),
                })
                return self._send_json(200, full)
            if rec is None:
                return self._send_json(404, {"error": "not_found"})
            if method == "POST" and len(parts) == 2 and parts[1] == "status":
                body = self._read_json()
                if not isinstance(body, dict) or body.get("status") not in VALID_STATUS:
                    return self._send_json(400, {"error": "invalid_request"})
                occurred_at = body.get("occurred_at") or iso_now()
                state.set_status(rec, body["status"], occurred_at)
                return self._send_json(200, state.envelope_json(rec))
            if method == "POST" and len(parts) == 2 and parts[1] == "document":
                body = self._read_json()
                if not isinstance(body, dict) or not isinstance(body.get("content_hex"), str):
                    return self._send_json(400, {"error": "invalid_request"})
                data = bytes.fromhex(body["content_hex"])
                with state.lock:
                    rec["document_bytes"] = data
                return self._send_json(200, {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
        return self._send_json(404, {"error": "not_found"})


class ProviderHandle:
    def __init__(self, server, thread):
        self.server = server
        self.thread = thread
        self.state = server.state

    @property
    def url(self):
        host, port = self.server.server_address[:2]
        return "http://%s:%d" % (host, port)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def start_provider():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    server.state = State()
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    return ProviderHandle(server, thread)


# ---------- admin client helpers (verifier side) ----------
class AdminClient:
    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/")

    def _request(self, method, path, payload=None, timeout=10):
        url = self.base_url + path
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(body)
            except Exception:
                return exc.code, {"raw": body}

    def get(self, path):
        return self._request("GET", path)

    def post(self, path, payload=None):
        return self._request("POST", path, payload if payload is not None else {})

    def reset(self):
        return self.post("/__admin/reset")

    def stats(self):
        return self.get("/__admin/stats")[1]

    def revoke_tokens(self):
        return self.post("/__admin/revoke_tokens")

    def faults(self, kind, sequence):
        return self.post("/__admin/faults/" + kind, {"sequence": sequence})

    def envelopes(self):
        return self.get("/__admin/envelopes")[1]["items"]

    def envelope(self, envelope_id):
        status, body = self.get("/__admin/envelopes/" + envelope_id)
        return body if status == 200 else None

    def set_status(self, envelope_id, status, occurred_at=None):
        payload = {"status": status}
        if occurred_at is not None:
            payload["occurred_at"] = occurred_at
        return self.post("/__admin/envelopes/%s/status" % envelope_id, payload)

    def set_document(self, envelope_id, data):
        return self.post("/__admin/envelopes/%s/document" % envelope_id, {"content_hex": data.hex()})

    def create_direct(self, reference, **extra):
        payload = {"reference": reference}
        payload.update(extra)
        return self.post("/__admin/envelopes", payload)
