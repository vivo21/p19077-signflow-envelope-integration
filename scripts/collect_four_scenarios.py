#!/usr/bin/env python
"""用参考解实跑四项签约证据与红冲余额边界，输出脱敏结果。

用法（仓库根目录，先确保 PostgreSQL 可连接）：
    python scripts/collect_four_scenarios.py --candidate <已应用 fix.patch 的 invkit 目录>
"""
import argparse
import hashlib
import hmac
import io
import json
import os
import sys
import time
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone as dt_timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from platform_sim import start_server  # noqa: E402

SECRET = "invkit_evidence_secret_20261227"


def sign(body, timestamp=None, nonce=None, secret=SECRET):
    timestamp = int(time.time()) if timestamp is None else int(timestamp)
    nonce = nonce or ("N" + hashlib.sha256(body + str(timestamp).encode()).hexdigest()[:20])
    message = str(timestamp).encode() + b"." + nonce.encode() + b"." + body
    signature = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return {
        "X-InvKit-Timestamp": str(timestamp),
        "X-InvKit-Nonce": nonce,
        "X-InvKit-Signature": signature,
    }


def callback_body(invoice, event, event_id, **extra):
    payload = {
        "event_id": event_id,
        "event": event,
        "application_no": invoice["application_no"],
        "invoice_no": invoice["platform_invoice_no"],
        "amount_cents": invoice["amount_cents"],
        "occurred_at": datetime.now(dt_timezone.utc).isoformat(),
    }
    payload.update(extra)
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def post_callback(client, invoice, event, event_id, **extra):
    body = callback_body(invoice, event, event_id, **extra)
    return client.post(
        "/api/invoices/callback/",
        data=body,
        content_type="application/json",
        headers=sign(body),
    )


def create_db():
    import psycopg

    db_name = os.environ.get("INVKIT_EVIDENCE_DB_NAME", "invkit_evidence")
    conn = psycopg.connect(
        host=os.environ.get("INVKIT_DB_HOST", "127.0.0.1"),
        port=os.environ.get("INVKIT_DB_PORT", "5433"),
        user=os.environ.get("INVKIT_DB_USER", "postgres"),
        password=os.environ.get("INVKIT_DB_PASSWORD", "clawhunt123"),
        dbname="postgres",
        autocommit=True,
    )
    conn.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
    conn.execute(f'CREATE DATABASE "{db_name}"')
    conn.close()
    return db_name


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", required=True)
    args = parser.parse_args()
    candidate = str(Path(args.candidate).resolve())
    simulator = start_server()
    try:
        db_name = create_db()
        os.environ["INVKIT_DB_NAME"] = db_name
        os.environ["INVKIT_DB_USER"] = os.environ.get("INVKIT_DB_USER", "postgres")
        os.environ["INVKIT_DB_PASSWORD"] = os.environ.get("INVKIT_DB_PASSWORD", "clawhunt123")
        os.environ["INVKIT_DB_HOST"] = os.environ.get("INVKIT_DB_HOST", "127.0.0.1")
        os.environ["INVKIT_DB_PORT"] = os.environ.get("INVKIT_DB_PORT", "5433")
        os.environ["INVKIT_PLATFORM_URL"] = simulator.url
        os.environ["INVKIT_WEBHOOK_SECRET"] = SECRET
        os.environ["INVKIT_RETRY_BASE_SECONDS"] = "0.01"
        os.environ["INVKIT_POLL_BASE_SECONDS"] = "1"
        os.environ["DJANGO_SETTINGS_MODULE"] = "invkit.settings"
        sys.path.insert(0, candidate)

        import django

        django.setup()
        import logging

        logging.disable(logging.CRITICAL)
        from django.core.management import call_command
        from django.test import Client
        from django.utils import timezone
        from invoices.models import CallbackEvent, Invoice, RedReversal, Taxpayer

        call_command("migrate", verbosity=0)
        admin = simulator.url + "/__admin__"
        requests.post(admin + "/reset", json={}, timeout=10).raise_for_status()
        taxpayer = Taxpayer.objects.create(
            taxpayer_no="TP-EV-0001",
            name="合成纳税人 EVDEMO001",
            tax_no="91310000EVDEMO0001",
        )
        client = Client()

        def apply(application_no, amount):
            response = client.post(
                "/api/invoices/apply/",
                data=json.dumps(
                    {
                        "application_no": application_no,
                        "taxpayer_no": taxpayer.taxpayer_no,
                        "buyer_title": "合成抬头 EVDEMO001 有限公司",
                        "buyer_tax_no": "91310000EVDEMO001",
                        "amount_cents": amount,
                    },
                    ensure_ascii=False,
                ),
                content_type="application/json",
            )
            assert response.status_code == 201, response.content[:500]
            return response.json()

        print("SCENARIO 1: 伪造签名 401（脱敏）")
        requests.post(admin + "/config", json={"create_status": "pending"}, timeout=10).raise_for_status()
        sig_invoice = apply("EV-APP-SIG-0001", 88000)
        requests.post(admin + "/config", json={"create_status": "issued"}, timeout=10).raise_for_status()
        original = callback_body(sig_invoice, "invoice.issued", "EV-EVT-SIG-0001")
        headers = sign(original)
        tampered_obj = json.loads(original.decode())
        tampered_obj["amount_cents"] = 1
        tampered = json.dumps(tampered_obj, ensure_ascii=False, separators=(",", ":")).encode()
        response = client.post(
            "/api/invoices/callback/", data=tampered, content_type="application/json", headers=headers
        )
        print(
            "tampered_callback http=%s body=%s status=%s callback_events=%d"
            % (
                response.status_code,
                response.content.decode(),
                Invoice.objects.get(pk=sig_invoice["id"]).status,
                CallbackEvent.objects.count(),
            )
        )

        print("SCENARIO 2: 回调丢失后轮询补偿（脱敏）")
        requests.post(admin + "/config", json={"create_status": "pending"}, timeout=10).raise_for_status()
        poll_invoice = apply("EV-APP-POLL-0001", 56000)
        requests.post(admin + "/config", json={"create_status": "issued"}, timeout=10).raise_for_status()
        requests.post(
            admin + "/set-invoice-status",
            json={"application_no": poll_invoice["application_no"], "status": "delivered"},
            timeout=10,
        ).raise_for_status()
        before = Invoice.objects.get(pk=poll_invoice["id"]).status
        out = io.StringIO()
        with redirect_stdout(out):
            call_command("poll_pending_invoices")
        after = Invoice.objects.get(pk=poll_invoice["id"])
        print(
            "poll_before=%s command=%s poll_after=%s issue_count=%d"
            % (before, out.getvalue().strip(), after.status, after.issue_count)
        )

        print("SCENARIO 3: 红冲累计超限 409 与余额边界（脱敏，单位分）")
        red_invoice = apply("EV-APP-RED-0001", 100000)
        first = client.post(
            "/api/invoices/%s/red-reversals/" % red_invoice["invoice_no"],
            data=json.dumps({"reversal_no": "EV-RED-0001A", "amount_cents": 60000}),
            content_type="application/json",
        )
        first_red = first.json()
        cb = post_callback(
            client,
            red_invoice,
            "red.succeeded",
            "EV-EVT-RED-0001A",
            reversal_no=first_red["reversal_no"],
            amount_cents=60000,
        )
        assert first.status_code == 202 and cb.status_code == 200
        after_partial = Invoice.objects.get(pk=red_invoice["id"])
        print(
            "after_partial_completed red_amount=%d remaining=%d pending=%d status=%s"
            % (
                after_partial.red_amount_cents,
                after_partial.remaining_cents,
                after_partial.red_pending_cents,
                after_partial.status,
            )
        )
        over = client.post(
            "/api/invoices/%s/red-reversals/" % red_invoice["invoice_no"],
            data=json.dumps({"reversal_no": "EV-RED-0001B", "amount_cents": 40001}),
            content_type="application/json",
        )
        after_over = Invoice.objects.get(pk=red_invoice["id"])
        print(
            "over_by_one_cent http=%s body=%s red_amount=%d remaining=%d pending=%d status=%s reversals=%d"
            % (
                over.status_code,
                over.content.decode(),
                after_over.red_amount_cents,
                after_over.remaining_cents,
                after_over.red_pending_cents,
                after_over.status,
                RedReversal.objects.filter(invoice_id=red_invoice["id"]).count(),
            )
        )
        exact = client.post(
            "/api/invoices/%s/red-reversals/" % red_invoice["invoice_no"],
            data=json.dumps({"reversal_no": "EV-RED-0001C", "amount_cents": 40000}),
            content_type="application/json",
        )
        exact_red = exact.json()
        cb_exact = post_callback(
            client,
            red_invoice,
            "red.succeeded",
            "EV-EVT-RED-0001C",
            reversal_no=exact_red["reversal_no"],
            amount_cents=40000,
        )
        assert exact.status_code == 202 and cb_exact.status_code == 200
        after_exact = Invoice.objects.get(pk=red_invoice["id"])
        print(
            "exact_remaining_allowed http=202 callback=%s red_amount=%d remaining=%d pending=%d status=%s"
            % (
                cb_exact.status_code,
                after_exact.red_amount_cents,
                after_exact.remaining_cents,
                after_exact.red_pending_cents,
                after_exact.status,
            )
        )

        print("SCENARIO 4: 对账三类计数同时非零（脱敏）")
        # 将前三项场景的合成发票移到前一天，隔离本次对账样本。
        earlier = timezone.now() - timedelta(days=1)
        Invoice.objects.exclude(application_no__startswith="EV-RECON-").update(created_at=earlier)
        local_only = apply("EV-RECON-LOCAL-0001", 100000)
        amount_bad = apply("EV-RECON-AMOUNT-0001", 120000)
        status_bad = apply("EV-RECON-STATUS-0001", 150000)
        date_text = timezone.localdate().isoformat()
        rows = [
            {
                "application_no": amount_bad["application_no"],
                "invoice_no": amount_bad["platform_invoice_no"],
                "amount_cents": 120001,
                "status": "issued",
            },
            {
                "application_no": status_bad["application_no"],
                "invoice_no": status_bad["platform_invoice_no"],
                "amount_cents": 150000,
                "status": "delivered",
            },
        ]
        requests.post(admin + "/config", json={"reconcile_rows": rows}, timeout=10).raise_for_status()
        report = client.post(
            "/api/reconcile/run/",
            data=json.dumps({"date": date_text}),
            content_type="application/json",
        )
        print("reconcile http=%s body=%s" % (report.status_code, report.content.decode()))
        assert local_only["application_no"] not in {
            row["application_no"] for row in rows
        }
    finally:
        simulator.stop()


if __name__ == "__main__":
    main()
