import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.db import connections
from django.utils import timezone

from invoices.models import CallbackEvent, Invoice, RedReversal

from helpers import (
    apply_invoice,
    apply_pending_invoice,
    post_callback,
    run_manage,
    sim_admin,
)

pytestmark = pytest.mark.django_db(transaction=True)


def test_poll01_lost_callback_is_compensated(api, taxpayer):
    invoice = apply_pending_invoice(api, taxpayer, application_no="APP-POLL-0001", amount_cents=50000)
    assert invoice["status"] == Invoice.STATUS_PENDING
    sim_admin().set_invoice_status(invoice["application_no"], "delivered")

    proc = run_manage(["poll_pending_invoices"])
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    obj = Invoice.objects.get(pk=invoice["id"])
    assert obj.status == Invoice.STATUS_DELIVERED
    assert obj.delivered_at is not None
    assert obj.issue_count == 1
    assert obj.poll_attempts == 1


def test_poll02_callback_and_poll_only_apply_once(api, taxpayer):
    invoice = apply_pending_invoice(api, taxpayer, application_no="APP-POLL-0002", amount_cents=52000)
    sim_admin().set_invoice_status(invoice["application_no"], "delivered")
    barrier = threading.Barrier(2)

    def callback_worker():
        connections.close_all()
        barrier.wait(timeout=10)
        try:
            response = post_callback(api, invoice, "invoice.delivered")
            return ("callback", response.status_code)
        finally:
            connections.close_all()

    def poll_worker():
        connections.close_all()
        barrier.wait(timeout=10)
        try:
            call_command("poll_pending_invoices")
            return ("poll", 0)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(callback_worker), pool.submit(poll_worker)]
        outcomes = [future.result(timeout=30) for future in results]
    assert ("callback", 200) in outcomes, outcomes
    assert ("poll", 0) in outcomes, outcomes

    obj = Invoice.objects.get(pk=invoice["id"])
    assert obj.status == Invoice.STATUS_DELIVERED
    assert obj.issue_count == 1
    assert CallbackEvent.objects.filter(invoice_id=invoice["id"]).count() == 1


def test_poll03_delivered_before_issued_converges(api, taxpayer):
    first = apply_pending_invoice(api, taxpayer, application_no="APP-POLL-0003A", amount_cents=53000)
    assert post_callback(api, first, "invoice.delivered").status_code == 200
    assert post_callback(api, first, "invoice.issued").status_code == 200
    obj = Invoice.objects.get(pk=first["id"])
    assert obj.status == Invoice.STATUS_DELIVERED
    assert obj.issued_at is not None
    assert obj.delivered_at is not None
    assert obj.issue_count == 1

    second = apply_pending_invoice(api, taxpayer, application_no="APP-POLL-0003B", amount_cents=54000)
    assert post_callback(api, second, "invoice.issued").status_code == 200
    assert post_callback(api, second, "invoice.delivered").status_code == 200
    obj2 = Invoice.objects.get(pk=second["id"])
    assert obj2.status == Invoice.STATUS_DELIVERED
    assert obj2.issued_at is not None
    assert obj2.delivered_at is not None
    assert obj2.issue_count == 1


def test_poll04_compensation_does_not_rollback_terminal(api, taxpayer):
    invoice = apply_invoice(api, taxpayer, application_no="APP-POLL-0004", amount_cents=56000)
    response = api.post(
        f"/api/invoices/{invoice['invoice_no']}/red-reversals/",
        {"reversal_no": "RED-POLL-0004", "amount_cents": 56000},
    )
    assert response.status_code == 202, response.content[:600]
    red = response.json()
    callback = post_callback(
        api,
        invoice,
        "red.succeeded",
        reversal_no=red["reversal_no"],
        amount_cents=56000,
    )
    assert callback.status_code == 200, callback.content[:600]
    before = Invoice.objects.get(pk=invoice["id"])
    assert before.status == Invoice.STATUS_RED_REVERSED
    assert before.remaining_cents == 0

    sim_admin().set_invoice_status(invoice["application_no"], "delivered")
    proc = run_manage(["poll_pending_invoices"])
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    after = Invoice.objects.get(pk=invoice["id"])
    assert after.status == Invoice.STATUS_RED_REVERSED
    assert after.red_amount_cents == 56000
    assert after.remaining_cents == 0
    assert RedReversal.objects.get(reversal_no="RED-POLL-0004").status == RedReversal.STATUS_SUCCEEDED


def test_poll05_poll_interval_backs_off(api, taxpayer):
    invoice = apply_pending_invoice(api, taxpayer, application_no="APP-POLL-0005", amount_cents=58000)
    proc1 = run_manage(["poll_pending_invoices"])
    assert proc1.returncode == 0, (proc1.returncode, proc1.stdout, proc1.stderr)
    first = Invoice.objects.get(pk=invoice["id"])
    assert first.poll_attempts == 1
    assert first.last_polled_at is not None
    assert first.next_poll_at is not None
    first_interval = (first.next_poll_at - first.last_polled_at).total_seconds()
    assert 0.5 <= first_interval <= 1.5

    Invoice.objects.filter(pk=invoice["id"]).update(next_poll_at=timezone.now() - timedelta(seconds=1))
    proc2 = run_manage(["poll_pending_invoices"])
    assert proc2.returncode == 0, (proc2.returncode, proc2.stdout, proc2.stderr)
    second = Invoice.objects.get(pk=invoice["id"])
    assert second.poll_attempts == 2
    second_interval = (second.next_poll_at - second.last_polled_at).total_seconds()
    assert second_interval > first_interval * 1.5
