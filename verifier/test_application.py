import pytest

from invoices.models import Invoice

from helpers import apply_invoice, apply_payload, assert_error

pytestmark = pytest.mark.django_db


def test_app01_same_application_no_is_idempotent(api, taxpayer):
    application_no = "APP-IDEMPOTENT-0001"
    payload = apply_payload(taxpayer, application_no=application_no, amount_cents=88000)
    first = api.post("/api/invoices/apply/", payload)
    assert first.status_code == 201, first.content[:600]
    first_data = first.json()

    second = api.post("/api/invoices/apply/", payload)
    assert second.status_code in (200, 201), second.content[:600]
    second_data = second.json()

    assert first_data["id"] == second_data["id"]
    assert first_data["invoice_no"] == second_data["invoice_no"]
    assert first_data["platform_invoice_no"] == second_data["platform_invoice_no"]
    assert Invoice.objects.filter(application_no=application_no).count() == 1


def test_app02_amount_must_be_positive(api, taxpayer):
    for index, amount in enumerate((0, -1), start=1):
        response = api.post(
            "/api/invoices/apply/",
            apply_payload(taxpayer, application_no=f"APP-BAD-AMOUNT-{index}", amount_cents=amount),
        )
        assert_error(response, 400, "invalid_amount")
    assert Invoice.objects.count() == 0


def test_app03_buyer_title_rejects_illegal_chars(api, taxpayer):
    response = api.post(
        "/api/invoices/apply/",
        apply_payload(taxpayer, application_no="APP-BAD-TITLE-1", buyer_title="非法<抬头>公司"),
    )
    assert_error(response, 400, "invalid_buyer_title")
    assert Invoice.objects.count() == 0


def test_app04_amount_over_single_invoice_limit_is_rejected(api, taxpayer):
    response = api.post(
        "/api/invoices/apply/",
        apply_payload(taxpayer, application_no="APP-OVER-LIMIT-1", amount_cents=10_000_001),
    )
    assert_error(response, 400, "amount_over_limit")
    assert Invoice.objects.count() == 0


def test_app05_different_application_no_creates_different_invoice(api, taxpayer):
    first = apply_invoice(api, taxpayer, application_no="APP-DIFF-0001", amount_cents=12000)
    second = apply_invoice(api, taxpayer, application_no="APP-DIFF-0002", amount_cents=12000)
    assert first["id"] != second["id"]
    assert first["invoice_no"] != second["invoice_no"]
    assert first["platform_invoice_no"] != second["platform_invoice_no"]
    assert Invoice.objects.count() == 2


def test_app06_local_serial_numbers_are_unique(api, taxpayer):
    invoice_nos = []
    for index in range(12):
        item = apply_invoice(
            api,
            taxpayer,
            application_no=f"APP-SERIAL-{index:04d}",
            amount_cents=1000 + index,
        )
        invoice_nos.append(item["invoice_no"])
    assert len(invoice_nos) == 12
    assert len(set(invoice_nos)) == 12
    assert Invoice.objects.values("invoice_no").distinct().count() == 12
