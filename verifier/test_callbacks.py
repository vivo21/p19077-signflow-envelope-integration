import json
import time

import pytest

from invoices.models import CallbackEvent, Invoice

from helpers import (
    apply_invoice,
    apply_pending_invoice,
    assert_error,
    callback_body,
    iso,
    now,
    post_callback,
    sign_headers,
)

pytestmark = pytest.mark.django_db


def test_cb01_valid_signature_accepts_and_issues(api, taxpayer):
    invoice = apply_pending_invoice(api, taxpayer, application_no="APP-CB-0001", amount_cents=32000)
    assert invoice["status"] == Invoice.STATUS_PENDING
    response = post_callback(api, invoice, "invoice.issued")
    assert response.status_code == 200, response.content[:600]
    payload = response.json()
    assert payload["duplicate"] is False
    assert payload["changed"] is True
    obj = Invoice.objects.get(pk=invoice["id"])
    assert obj.status == Invoice.STATUS_ISSUED
    assert obj.issued_at is not None
    assert obj.issue_count == 1


def test_cb02_tampered_amount_signature_returns_401_without_mutation(api, taxpayer):
    invoice = apply_pending_invoice(api, taxpayer, application_no="APP-CB-0002", amount_cents=45000)
    original_payload = callback_body(invoice, "invoice.issued", amount_cents=45000)
    original_body = json.dumps(original_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = sign_headers(original_body)
    tampered = dict(original_payload)
    tampered["amount_cents"] = 1
    tampered_body = json.dumps(tampered, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    response = api.post_raw("/api/invoices/callback/", tampered_body, headers=headers)
    assert_error(response, 401, "invalid_signature")
    obj = Invoice.objects.get(pk=invoice["id"])
    assert obj.status == Invoice.STATUS_PENDING
    assert obj.amount_cents == 45000
    assert CallbackEvent.objects.count() == 0


def test_cb03_stale_timestamp_returns_401(api, taxpayer):
    invoice = apply_pending_invoice(api, taxpayer, application_no="APP-CB-0003", amount_cents=33000)
    payload = callback_body(invoice, "invoice.issued")
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = sign_headers(body, timestamp=int(time.time()) - 400)
    response = api.post_raw("/api/invoices/callback/", body, headers=headers)
    assert_error(response, 401, "stale_timestamp")
    assert Invoice.objects.get(pk=invoice["id"]).status == Invoice.STATUS_PENDING
    assert CallbackEvent.objects.count() == 0


def test_cb04_nonce_replay_returns_401_without_duplicate(api, taxpayer):
    invoice = apply_pending_invoice(api, taxpayer, application_no="APP-CB-0004", amount_cents=36000)
    nonce = "NONCEREPLAY0001"
    first_payload = callback_body(
        invoice, "invoice.issued", event_id="evt_cb04_first_0001", occurred_at=iso(now())
    )
    first_body = json.dumps(first_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    first = api.post_raw("/api/invoices/callback/", first_body, headers=sign_headers(first_body, nonce=nonce))
    assert first.status_code == 200, first.content[:600]
    assert Invoice.objects.get(pk=invoice["id"]).status == Invoice.STATUS_ISSUED

    second_payload = callback_body(
        invoice, "invoice.delivered", event_id="evt_cb04_second_0002", occurred_at=iso(now())
    )
    second_body = json.dumps(second_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    second = api.post_raw("/api/invoices/callback/", second_body, headers=sign_headers(second_body, nonce=nonce))
    assert_error(second, 401, "nonce_replayed")
    obj = Invoice.objects.get(pk=invoice["id"])
    assert obj.status == Invoice.STATUS_ISSUED
    assert CallbackEvent.objects.count() == 1


def test_cb05_old_status_does_not_rollback(api, taxpayer):
    invoice = apply_invoice(api, taxpayer, application_no="APP-CB-0005", amount_cents=39000)
    assert invoice["status"] == Invoice.STATUS_ISSUED
    delivered = post_callback(api, invoice, "invoice.delivered")
    assert delivered.status_code == 200
    assert Invoice.objects.get(pk=invoice["id"]).status == Invoice.STATUS_DELIVERED

    issued_again = post_callback(api, invoice, "invoice.issued")
    assert issued_again.status_code == 200
    assert issued_again.json()["changed"] is False
    assert Invoice.objects.get(pk=invoice["id"]).status == Invoice.STATUS_DELIVERED


def test_cb06_duplicate_event_id_is_idempotent(api, taxpayer):
    invoice = apply_pending_invoice(api, taxpayer, application_no="APP-CB-0006", amount_cents=41000)
    event_id = "evt_cb06_duplicate_0001"
    first = post_callback(api, invoice, "invoice.issued", event_id=event_id)
    assert first.status_code == 200
    assert first.json()["changed"] is True

    second = post_callback(api, invoice, "invoice.delivered", event_id=event_id)
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["changed"] is False
    obj = Invoice.objects.get(pk=invoice["id"])
    assert obj.status == Invoice.STATUS_ISSUED
    assert CallbackEvent.objects.filter(event_id=event_id).count() == 1


def test_cb07_raw_callback_body_is_archived_verbatim(api, taxpayer):
    invoice = apply_pending_invoice(api, taxpayer, application_no="APP-CB-0007", amount_cents=43000)
    payload = callback_body(invoice, "invoice.issued", event_id="evt_cb07_raw_0001")
    body_text = json.dumps(payload, ensure_ascii=False, separators=(", ", ": "))
    body = body_text.encode("utf-8")
    response = api.post_raw("/api/invoices/callback/", body, headers=sign_headers(body))
    assert response.status_code == 200, response.content[:600]
    event = CallbackEvent.objects.get(event_id="evt_cb07_raw_0001")
    assert event.raw_body == body_text
    assert event.raw_body.encode("utf-8") == body
    assert event.payload["application_no"] == invoice["application_no"]
    assert event.invoice_id == invoice["id"]
