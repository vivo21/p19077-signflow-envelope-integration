from datetime import datetime, timedelta, timezone

import pytest
from freezegun import freeze_time

from helpers import apply_invoice, apply_payload, assert_error, sim_admin

pytestmark = pytest.mark.django_db


def _create_calls():
    state = sim_admin().state()
    return [
        call
        for call in state["calls"]
        if call["method"] == "POST" and call["path"] == "/platform/invoices"
    ]


def test_guard01_429_retries_three_times_then_succeeds(api, taxpayer):
    sim_admin().config(
        faults={"create_invoice": [{"status": 429}, {"status": 429}, {"status": 429}]}
    )
    invoice = apply_invoice(api, taxpayer, application_no="APP-GUARD-0001", amount_cents=70000)
    assert invoice["status"] == "issued"
    assert len(_create_calls()) == 4


def test_guard02_five_failures_open_circuit_60s_and_legacy_api_compatible(api, taxpayer):
    start = datetime(2026, 12, 30, 0, 0, 0, tzinfo=timezone.utc)
    with freeze_time(start):
        sim_admin().config(faults={"create_invoice": [{"status": 500} for _ in range(5)]})
        for index in range(5):
            response = api.post(
                "/api/invoices/apply/",
                apply_payload(
                    taxpayer,
                    application_no=f"APP-GUARD-0002-{index}",
                    amount_cents=70000 + index,
                ),
            )
            assert_error(response, 502, "platform_unavailable")
        assert len(_create_calls()) == 5

        blocked = api.post(
            "/api/invoices/apply/",
            apply_payload(taxpayer, application_no="APP-GUARD-0002-BLOCKED", amount_cents=71000),
        )
        assert_error(blocked, 503, "circuit_open")
        assert len(_create_calls()) == 5

    with freeze_time(start + timedelta(seconds=61)):
        legacy = api.post(
            "/api/invoices/",
            apply_payload(taxpayer, application_no="APP-GUARD-0002-LEGACY", amount_cents=72000),
        )
        assert legacy.status_code == 201, legacy.content[:600]
        legacy_data = legacy.json()
        assert legacy_data["status"] == "issued"
        assert len(_create_calls()) == 6

        detail = api.get(f"/api/invoices/{legacy_data['invoice_no']}/")
        assert detail.status_code == 200
        assert detail.json()["application_no"] == "APP-GUARD-0002-LEGACY"
