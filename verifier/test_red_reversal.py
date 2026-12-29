import pytest

from invoices.models import Invoice, RedReversal

from helpers import apply_invoice, assert_error, post_callback

pytestmark = pytest.mark.django_db


def _start_red(api, invoice, reversal_no, amount_cents):
    response = api.post(
        f"/api/invoices/{invoice['invoice_no']}/red-reversals/",
        {"reversal_no": reversal_no, "amount_cents": amount_cents},
    )
    assert response.status_code == 202, (response.status_code, response.content[:600])
    return response.json()


def _succeed_red(api, invoice, reversal_no, amount_cents):
    return post_callback(
        api,
        invoice,
        "red.succeeded",
        reversal_no=reversal_no,
        amount_cents=amount_cents,
    )


def test_red01_full_reversal_clears_remaining(api, taxpayer):
    invoice = apply_invoice(api, taxpayer, application_no="APP-RED-0001", amount_cents=100000)
    reversal = _start_red(api, invoice, "RED-0001", 100000)
    pending = Invoice.objects.get(pk=invoice["id"])
    assert pending.status == Invoice.STATUS_RED_REVERSING
    assert pending.red_pending_cents == 100000
    assert pending.red_amount_cents == 0
    assert pending.remaining_cents == 100000

    response = _succeed_red(api, invoice, reversal["reversal_no"], 100000)
    assert response.status_code == 200, response.content[:600]
    obj = Invoice.objects.get(pk=invoice["id"])
    assert obj.status == Invoice.STATUS_RED_REVERSED
    assert obj.red_amount_cents == 100000
    assert obj.red_pending_cents == 0
    assert obj.remaining_cents == 0
    assert RedReversal.objects.get(reversal_no="RED-0001").status == RedReversal.STATUS_SUCCEEDED


def test_red02_partial_reversal_updates_remaining_exact(api, taxpayer):
    invoice = apply_invoice(api, taxpayer, application_no="APP-RED-0002", amount_cents=100000)
    reversal = _start_red(api, invoice, "RED-0002", 30000)
    response = _succeed_red(api, invoice, reversal["reversal_no"], 30000)
    assert response.status_code == 200, response.content[:600]
    obj = Invoice.objects.get(pk=invoice["id"])
    assert obj.status == Invoice.STATUS_PARTIALLY_RED
    assert obj.red_amount_cents == 30000
    assert obj.red_pending_cents == 0
    assert obj.remaining_cents == 70000


def test_red03_cumulative_over_original_rejected_and_balance_unchanged(api, taxpayer):
    invoice = apply_invoice(api, taxpayer, application_no="APP-RED-0003", amount_cents=100000)
    first = _start_red(api, invoice, "RED-0003A", 60000)
    assert _succeed_red(api, invoice, first["reversal_no"], 60000).status_code == 200
    before = Invoice.objects.get(pk=invoice["id"])
    assert before.remaining_cents == 40000
    assert before.red_amount_cents == 60000

    over = api.post(
        f"/api/invoices/{invoice['invoice_no']}/red-reversals/",
        {"reversal_no": "RED-0003B", "amount_cents": 40001},
    )
    assert_error(over, 409, "reversal_exceeds_balance")
    after_reject = Invoice.objects.get(pk=invoice["id"])
    assert after_reject.status == Invoice.STATUS_PARTIALLY_RED
    assert after_reject.red_amount_cents == 60000
    assert after_reject.red_pending_cents == 0
    assert after_reject.remaining_cents == 40000
    assert RedReversal.objects.filter(invoice_id=invoice["id"]).count() == 1

    exact = _start_red(api, invoice, "RED-0003C", 40000)
    assert _succeed_red(api, invoice, exact["reversal_no"], 40000).status_code == 200
    final = Invoice.objects.get(pk=invoice["id"])
    assert final.status == Invoice.STATUS_RED_REVERSED
    assert final.red_amount_cents == 100000
    assert final.red_pending_cents == 0
    assert final.remaining_cents == 0


def test_red04_in_progress_reversal_blocks_second(api, taxpayer):
    invoice = apply_invoice(api, taxpayer, application_no="APP-RED-0004", amount_cents=100000)
    _start_red(api, invoice, "RED-0004A", 30000)
    second = api.post(
        f"/api/invoices/{invoice['invoice_no']}/red-reversals/",
        {"reversal_no": "RED-0004B", "amount_cents": 20000},
    )
    assert_error(second, 409, "reversal_in_progress")
    obj = Invoice.objects.get(pk=invoice["id"])
    assert obj.status == Invoice.STATUS_RED_REVERSING
    assert obj.red_pending_cents == 30000
    assert obj.red_amount_cents == 0
    assert obj.remaining_cents == 100000
    assert RedReversal.objects.filter(invoice_id=invoice["id"]).count() == 1


def test_red05_completed_reversal_is_irreversible(api, taxpayer):
    invoice = apply_invoice(api, taxpayer, application_no="APP-RED-0005", amount_cents=90000)
    reversal = _start_red(api, invoice, "RED-0005A", 90000)
    assert _succeed_red(api, invoice, reversal["reversal_no"], 90000).status_code == 200
    assert Invoice.objects.get(pk=invoice["id"]).status == Invoice.STATUS_RED_REVERSED

    again = api.post(
        f"/api/invoices/{invoice['invoice_no']}/red-reversals/",
        {"reversal_no": "RED-0005B", "amount_cents": 1},
    )
    assert_error(again, 409, "already_reversed")

    stale_issue = post_callback(api, invoice, "invoice.issued")
    assert stale_issue.status_code == 200
    obj = Invoice.objects.get(pk=invoice["id"])
    assert obj.status == Invoice.STATUS_RED_REVERSED
    assert obj.red_amount_cents == 90000
    assert obj.remaining_cents == 0


def test_red06_red_callback_matches_local_balance(api, taxpayer):
    invoice = apply_invoice(api, taxpayer, application_no="APP-RED-0006", amount_cents=100000)
    reversal = _start_red(api, invoice, "RED-0006", 40000)
    response = _succeed_red(api, invoice, reversal["reversal_no"], 40000)
    assert response.status_code == 200, response.content[:600]
    assert response.json()["changed"] is True
    obj = Invoice.objects.get(pk=invoice["id"])
    assert obj.status == Invoice.STATUS_PARTIALLY_RED
    assert obj.red_amount_cents == 40000
    assert obj.red_pending_cents == 0
    assert obj.remaining_cents == 60000
    assert RedReversal.objects.get(reversal_no="RED-0006").status == RedReversal.STATUS_SUCCEEDED

    duplicate = _succeed_red(api, invoice, reversal["reversal_no"], 40000)
    assert duplicate.status_code == 200
    assert duplicate.json()["changed"] is False
    again = Invoice.objects.get(pk=invoice["id"])
    assert again.red_amount_cents == 40000
    assert again.remaining_cents == 60000
