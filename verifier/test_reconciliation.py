import pytest
from django.utils import timezone

from helpers import apply_invoice, sim_admin

pytestmark = pytest.mark.django_db


def _reconcile(api, date_text):
    response = api.post("/api/reconcile/run/", {"date": date_text})
    assert response.status_code == 200, (response.status_code, response.content[:600])
    return response.json()


def _row(invoice, amount_cents=None, status="issued"):
    return {
        "application_no": invoice["application_no"],
        "invoice_no": invoice["platform_invoice_no"],
        "amount_cents": invoice["amount_cents"] if amount_cents is None else amount_cents,
        "status": status,
    }


def test_recon01_all_match_reports_zero_differences(api, taxpayer):
    invoice = apply_invoice(api, taxpayer, application_no="APP-RECON-0001", amount_cents=100000)
    date_text = timezone.localdate().isoformat()
    sim_admin().config(reconcile_rows=[_row(invoice)])
    report = _reconcile(api, date_text)
    assert report["counts"] == {"local_only": 0, "amount_mismatch": 0, "status_mismatch": 0}
    assert report["differences"] == []


def test_recon02_local_has_platform_missing_counts_local_only(api, taxpayer):
    invoice = apply_invoice(api, taxpayer, application_no="APP-RECON-0002", amount_cents=120000)
    date_text = timezone.localdate().isoformat()
    sim_admin().config(reconcile_rows=[])
    report = _reconcile(api, date_text)
    assert report["counts"]["local_only"] == 1
    assert report["counts"]["amount_mismatch"] == 0
    assert report["counts"]["status_mismatch"] == 0
    assert report["differences"] == [
        {
            "type": "local_only",
            "application_no": invoice["application_no"],
            "local_amount_cents": 120000,
        }
    ]


def test_recon03_amount_mismatch_counts_amount_mismatch(api, taxpayer):
    invoice = apply_invoice(api, taxpayer, application_no="APP-RECON-0003", amount_cents=100000)
    date_text = timezone.localdate().isoformat()
    sim_admin().config(reconcile_rows=[_row(invoice, amount_cents=100001)])
    report = _reconcile(api, date_text)
    assert report["counts"] == {"local_only": 0, "amount_mismatch": 1, "status_mismatch": 0}
    assert report["differences"][0]["type"] == "amount_mismatch"
    assert report["differences"][0]["local_amount_cents"] == 100000
    assert report["differences"][0]["platform_amount_cents"] == 100001


def test_recon04_status_mismatch_counts_status_mismatch(api, taxpayer):
    invoice = apply_invoice(api, taxpayer, application_no="APP-RECON-0004", amount_cents=150000)
    date_text = timezone.localdate().isoformat()
    sim_admin().config(reconcile_rows=[_row(invoice, status="delivered")])
    report = _reconcile(api, date_text)
    assert report["counts"] == {"local_only": 0, "amount_mismatch": 0, "status_mismatch": 1}
    assert report["differences"][0]["type"] == "status_mismatch"
    assert report["differences"][0]["local_status"] == "issued"
    assert report["differences"][0]["platform_status"] == "delivered"
