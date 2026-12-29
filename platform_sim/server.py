"""本机回环电子发票平台模拟器（仅用于合成数据与判分）。

提供开票、查询、红冲与账单列表接口，并通过 /__admin__/* 注入 429、
5xx、超时、创建状态与对账快照。所有数据仅保存在内存中。
"""
from __future__ import annotations

import json
import threading
import time
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


class PlatformState:
    def __init__(self):
        self.lock = threading.RLock()
        self.reset()

    def reset(self):
        with self.lock:
            self.invoices = {}
            self.idempotency = {}
            self.reversals = {}
            self.call_log = []
            self.faults = {}
            self.create_status = "issued"
            self.reconcile_rows = None
            self._invoice_seq = 0
            self._reversal_seq = 0

    def _next_invoice_no(self):
        self._invoice_seq += 1
        return "FP%012d" % self._invoice_seq

    def _next_reversal_no(self):
        self._reversal_seq += 1
        return "PRED%010d" % self._reversal_seq

    def _fault(self, kind):
        queue = self.faults.get(kind) or []
        if queue:
            return queue.pop(0)
        return None

    def log(self, method, path, status, note=""):
        with self.lock:
            self.call_log.append(
                {
                    "method": method,
                    "path": path,
                    "status": status,
                    "note": note,
                    "at": time.time(),
                }
            )

    def create_invoice(self, payload, key):
        with self.lock:
            if key and key in self.idempotency:
                return 200, deepcopy(self.idempotency[key])
            application_no = payload.get("application_no")
            if not application_no:
                return 422, {"error": "invalid_application_no"}
            invoice = {
                "application_no": application_no,
                "invoice_no": self._next_invoice_no(),
                "amount_cents": int(payload.get("amount_cents", 0)),
                "status": self.create_status,
                "buyer_title": payload.get("buyer_title", ""),
                "taxpayer_no": payload.get("taxpayer_no", ""),
            }
            self.invoices[application_no] = invoice
            status_code = 202 if self.create_status == "pending" else 201
            result = deepcopy(invoice)
            if key:
                self.idempotency[key] = result
            return status_code, result

    def find_invoice(self, query):
        with self.lock:
            if query in self.invoices:
                return deepcopy(self.invoices[query])
            for invoice in self.invoices.values():
                if invoice["invoice_no"] == query:
                    return deepcopy(invoice)
            return None

    def create_reversal(self, platform_invoice_no, payload, key):
        with self.lock:
            if key and key in self.idempotency:
                return 202, deepcopy(self.idempotency[key])
            invoice = None
            for candidate in self.invoices.values():
                if candidate["invoice_no"] == platform_invoice_no:
                    invoice = candidate
                    break
            if invoice is None:
                return 404, {"error": "invoice_not_found"}
            reversal_no = payload.get("reversal_no")
            reversal = {
                "reversal_no": reversal_no,
                "invoice_no": platform_invoice_no,
                "application_no": invoice["application_no"],
                "amount_cents": int(payload.get("amount_cents", 0)),
                "status": "pending",
                "platform_reversal_no": self._next_reversal_no(),
            }
            self.reversals[reversal_no] = reversal
            if key:
                self.idempotency[key] = deepcopy(reversal)
            return 202, deepcopy(reversal)

    def set_invoice_status(self, query, status):
        with self.lock:
            invoice = None
            if query in self.invoices:
                invoice = self.invoices[query]
            else:
                for candidate in self.invoices.values():
                    if candidate["invoice_no"] == query:
                        invoice = candidate
                        break
            if invoice is None:
                return None
            invoice["status"] = status
            return deepcopy(invoice)

    def set_reversal_status(self, reversal_no, status):
        with self.lock:
            reversal = self.reversals.get(reversal_no)
            if reversal is None:
                return None
            reversal["status"] = status
            return deepcopy(reversal)


class PlatformHandler(BaseHTTPRequestHandler):
    server_version = "InvKitPlatformSim/1.0"

    def log_message(self, fmt, *args):
        return

    @property
    def state(self) -> PlatformState:
        return self.server.state

    def _send(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}

    def _apply_fault(self, kind, path):
        fault = self.state._fault(kind)
        if not fault:
            return False
        sleep_seconds = float(fault.get("sleep", 0) or 0)
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)
        status = int(fault.get("status", 500))
        if status == 429 and "retry_after" in fault:
            body = json.dumps({"error": "rate_limited"}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Retry-After", str(fault["retry_after"]))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            self.state.log(self.command, path, status, "fault")
            return True
        body = json.dumps({"error": fault.get("error", "injected_fault")}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.state.log(self.command, path, status, "fault")
        return True

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/__admin__/state":
            with self.state.lock:
                payload = {
                    "calls": list(self.state.call_log),
                    "invoices": deepcopy(self.state.invoices),
                    "reversals": deepcopy(self.state.reversals),
                    "faults": deepcopy(self.state.faults),
                    "create_status": self.state.create_status,
                    "reconcile_rows": deepcopy(self.state.reconcile_rows),
                }
            self._send(200, payload)
            return
        if path == "/platform/invoices":
            if self._apply_fault("list_invoices", path):
                return
            if self.state.reconcile_rows is not None:
                with self.state.lock:
                    rows = deepcopy(self.state.reconcile_rows)
            else:
                with self.state.lock:
                    rows = deepcopy(list(self.state.invoices.values()))
            self.state.log(self.command, path, 200, "list")
            self._send(200, {"invoices": rows, "count": len(rows)})
            return
        prefix = "/platform/invoices/"
        if path.startswith(prefix):
            query = path[len(prefix) :].strip("/")
            if self._apply_fault("get_invoice", path):
                return
            invoice = self.state.find_invoice(query)
            if invoice is None:
                self.state.log(self.command, path, 404, "missing")
                self._send(404, {"error": "invoice_not_found"})
                return
            self.state.log(self.command, path, 200, "found")
            self._send(200, invoice)
            return
        self._send(404, {"error": "not_found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        payload = self._read_json()
        if path == "/__admin__/reset":
            self.state.reset()
            self._send(200, {"ok": True})
            return
        if path == "/__admin__/config":
            with self.state.lock:
                if "faults" in payload:
                    self.state.faults = deepcopy(payload["faults"] or {})
                if "create_status" in payload:
                    self.state.create_status = payload["create_status"]
                if "reconcile_rows" in payload:
                    self.state.reconcile_rows = deepcopy(payload["reconcile_rows"])
            self._send(200, {"ok": True})
            return
        if path == "/__admin__/set-invoice-status":
            invoice = self.state.set_invoice_status(payload.get("application_no"), payload.get("status"))
            if invoice is None:
                self._send(404, {"error": "invoice_not_found"})
            else:
                self._send(200, invoice)
            return
        if path == "/__admin__/set-reversal-status":
            reversal = self.state.set_reversal_status(payload.get("reversal_no"), payload.get("status"))
            if reversal is None:
                self._send(404, {"error": "reversal_not_found"})
            else:
                self._send(200, reversal)
            return
        if path == "/platform/invoices":
            if self._apply_fault("create_invoice", path):
                return
            key = self.headers.get("Idempotency-Key")
            status, result = self.state.create_invoice(payload, key)
            self.state.log(self.command, path, status, "create")
            self._send(status, result)
            return
        prefix = "/platform/invoices/"
        suffix = "/red-reversals"
        if path.startswith(prefix) and path.endswith(suffix):
            invoice_no = path[len(prefix) : -len(suffix)].strip("/")
            if self._apply_fault("create_red", path):
                return
            key = self.headers.get("Idempotency-Key")
            status, result = self.state.create_reversal(invoice_no, payload, key)
            self.state.log(self.command, path, status, "red")
            self._send(status, result)
            return
        self._send(404, {"error": "not_found"})


class PlatformSimServer:
    def __init__(self, server, thread):
        self.server = server
        self.thread = thread
        self.state = server.state
        self.url = "http://%s:%d" % server.server_address

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def start_server(host="127.0.0.1", port=0):
    server = ThreadingHTTPServer((host, port), PlatformHandler)
    server.daemon_threads = True
    server.state = PlatformState()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return PlatformSimServer(server, thread)
