"""C4-2/C4-3：主动同步与全量对账（多页游标、页边界、幂等、忽略草稿与未知引用）。"""
from datetime import datetime, timedelta
from io import StringIO

import pytest
from django.core.management import call_command

from contracts.models import Contract, User

from helpers import (
    Api,
    deliver_webhook,
    iso,
    jbody,
    make_contract,
    now,
    provider_admin,
    refresh,
    run_manage,
    submit_contract,
    summary_line,
    unique_event_id,
    webhook_body,
)

pytestmark = pytest.mark.django_db


def parse_dt(text):
    if text is None:
        return None
    if isinstance(text, datetime):
        return text
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def submitted(api, legal, code):
    contract = make_contract(api, legal, code)
    response = submit_contract(api, legal, contract["id"])
    assert response.status_code == 200, response.content[:300]
    body = jbody(response)
    assert body["status"] == "sent" and body["envelope_id"]
    return body


def do_sync(api, legal, contract):
    return api.post("/api/contracts/%s/sync/" % contract["id"], {}, user=legal)


def get_calls_for(admin, envelope_id):
    return [c for c in admin.stats()["get_calls"] if c["envelope_id"] == envelope_id]


def reconcile_line():
    out = StringIO()
    call_command("reconcile_envelopes", stdout=out)
    return summary_line(out.getvalue())


def test_y01_sync_pulls_provider_status(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y01-A")
    envelope_id = contract["envelope_id"]
    occurred = now() - timedelta(seconds=5)
    status, _ = admin.set_status(envelope_id, "signed", iso(occurred))
    assert status == 200

    response = api.post("/api/contracts/%s/sync/" % contract["id"], {}, user=legal)
    assert response.status_code == 200, response.content[:300]
    body = jbody(response)
    assert body["status"] == "signed"
    assert parse_dt(body["signed_at"]) == parse_dt(iso(occurred))
    gets = [c for c in admin.stats()["get_calls"] if c["envelope_id"] == envelope_id]
    assert [(c["outcome"], c["http_status"]) for c in gets] == [("ok", 200)]

    again = api.post("/api/contracts/%s/sync/" % contract["id"], {}, user=legal)
    assert again.status_code == 200
    assert jbody(again)["status"] == "signed"
    gets = [c for c in admin.stats()["get_calls"] if c["envelope_id"] == envelope_id]
    assert len(gets) == 2
    assert len([a for a in admin.stats()["create_attempts"] if a["reference"] == "HT-Y01-A"]) == 1


def test_y02_sync_errors(api, legal, viewer):
    admin = provider_admin()
    draft = make_contract(api, legal, "HT-Y02-D")
    response = api.post("/api/contracts/%s/sync/" % draft["id"], {}, user=legal)
    assert response.status_code == 409
    assert jbody(response) == {"error": "not_submitted"}
    assert admin.stats()["get_calls"] == []

    contract = submitted(api, legal, "HT-Y02-A")
    admin.faults("envelope_get", [{"status": 404}])
    response = api.post("/api/contracts/%s/sync/" % contract["id"], {}, user=legal)
    assert response.status_code == 409
    assert jbody(response) == {"error": "envelope_not_found"}
    assert refresh(api, legal, contract["id"])["status"] == "sent"

    assert api.post("/api/contracts/%s/sync/" % contract["id"], {}, user=viewer).status_code == 403
    assert api.post("/api/contracts/%s/sync/" % contract["id"], {}).status_code == 401
    assert api.post("/api/contracts/999999/sync/", {}, user=legal).status_code == 404


def test_y03_sync_keeps_terminal_state(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y03-A")
    envelope_id = contract["envelope_id"]
    earlier = now() - timedelta(seconds=10)
    status, _ = admin.set_status(envelope_id, "signed", iso(earlier))
    assert status == 200
    delivered = deliver_webhook(
        api,
        webhook_body(unique_event_id(), "envelope.signed", envelope_id, iso(earlier)),
    )
    assert delivered.status_code == 200
    assert jbody(delivered)["changed"] is True

    # provider 返回一个过时的 sent 状态：终态不回退，历史时间戳也不能被清空
    status, _ = admin.set_status(envelope_id, "sent", iso(now() - timedelta(seconds=1)))
    assert status == 200
    response = api.post("/api/contracts/%s/sync/" % contract["id"], {}, user=legal)
    assert response.status_code == 200, response.content[:300]
    body = jbody(response)
    assert body["status"] == "signed"
    assert parse_dt(body["signed_at"]) == parse_dt(iso(earlier))


@pytest.mark.django_db(transaction=True)
def test_y04_reconcile_paginates_all_envelopes():
    admin = provider_admin()
    user = User.objects.create(name="法务对账", role="legal")
    api = Api()
    codes = ["HT-R-%03d" % (i + 1) for i in range(55)]
    for code in codes:
        contract = make_contract(api, user, code)
        response = submit_contract(api, user, contract["id"])
        assert response.status_code == 200, (code, response.content[:300])

    envelopes = admin.envelopes()
    assert len(envelopes) == 55
    occurred = now() - timedelta(seconds=5)
    status_changes = {
        0: "signed", 19: "signed", 20: "declined", 49: "signed", 50: "voided", 54: "signed",
    }
    for index, status in status_changes.items():
        envelope_id = envelopes[index]["envelope_id"]
        code, payload = admin.set_status(envelope_id, status, iso(occurred))
        assert code == 200, payload
    assert admin.stats()["token_issued"] == 1

    proc = run_manage(["reconcile_envelopes"])
    assert proc.returncode == 0, (proc.stdout[-2000:], proc.stderr[-3000:])
    assert summary_line(proc.stdout) == "reconciled 55 envelopes, 6 changed", proc.stdout[-1000:]

    stats = admin.stats()
    assert stats["token_issued"] == 1, "management command must share the persisted token"
    assert len(stats["list_calls"]) >= 2, "must follow next_cursor across pages"
    assert all(c["http_status"] == 200 for c in stats["list_calls"])
    assert all(1 <= c["limit"] <= 50 for c in stats["list_calls"])
    assert sum(c["returned"] for c in stats["list_calls"]) == 55
    assert stats["list_calls"][-1]["next_cursor"] is None

    expected = {code: "sent" for code in codes}
    for index, status in status_changes.items():
        expected[codes[index]] = status
    stored = {c["code"]: c for c in Contract.objects.values("code", "status", "signed_at", "declined_at", "voided_at")}
    assert set(stored) == set(codes)
    for code, status in expected.items():
        assert stored[code]["status"] == status, (code, stored[code]["status"])
    for index, status in status_changes.items():
        row = stored[codes[index]]
        field = {"signed": "signed_at", "declined": "declined_at", "voided": "voided_at"}[status]
        assert parse_dt(row[field]) == parse_dt(iso(occurred)), (codes[index], status, row[field])
        for other in ("signed_at", "declined_at", "voided_at"):
            if other != field:
                assert row[other] is None, (codes[index], other)

    proc2 = run_manage(["reconcile_envelopes"])
    assert proc2.returncode == 0, (proc2.stdout[-2000:], proc2.stderr[-3000:])
    assert summary_line(proc2.stdout) == "reconciled 55 envelopes, 0 changed", proc2.stdout[-1000:]
    assert admin.stats()["token_issued"] == 1


def test_y05_reconcile_ignores_drafts_and_unknown_refs(api, legal):
    admin = provider_admin()
    draft = make_contract(api, legal, "HT-Y05-DRAFT")
    status, _ = admin.create_direct("HT-Y05-DRAFT")
    assert status == 200
    status, _ = admin.create_direct("UNKNOWN-REF-001")
    assert status == 200

    out = StringIO()
    call_command("reconcile_envelopes", stdout=out)
    assert summary_line(out.getvalue()) == "reconciled 2 envelopes, 0 changed", out.getvalue()
    current = refresh(api, legal, draft["id"])
    assert current["status"] == "draft"
    assert current["envelope_id"] is None
    assert Contract.objects.count() == 1
    stats = admin.stats()
    assert len(stats["list_calls"]) >= 1
    assert sum(c["returned"] for c in stats["list_calls"]) == 2


# ---------------------------------------------------------------------------
# D2：envelope_get（sync）与 list（reconcile）的 429 / 5xx / 网络断开 / 重试耗尽 / 401 重放
# ---------------------------------------------------------------------------


def test_y06_sync_retries_each_retryable_5xx(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y06-A")
    envelope_id = contract["envelope_id"]
    status, _ = admin.set_status(envelope_id, "signed", iso(now() - timedelta(seconds=5)))
    assert status == 200
    for code in (500, 502, 503, 504):
        admin.faults("envelope_get", [{"status": code}])
        response = do_sync(api, legal, contract)
        assert response.status_code == 200, (code, response.content[:300])
        assert jbody(response)["status"] == "signed"
    expected = []
    for code in (500, 502, 503, 504):
        expected += [("fault_%d" % code, code), ("ok", 200)]
    calls = get_calls_for(admin, envelope_id)
    assert [(c["outcome"], c["http_status"]) for c in calls] == expected
    assert admin.stats()["token_issued"] == 1


def test_y07_sync_retries_429_honouring_retry_after(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y07-A")
    envelope_id = contract["envelope_id"]
    admin.set_status(envelope_id, "signed", iso(now() - timedelta(seconds=5)))
    admin.faults("envelope_get", [{"status": 429, "retry_after": 1}])
    response = do_sync(api, legal, contract)
    assert response.status_code == 200, response.content[:300]
    assert jbody(response)["status"] == "signed"
    calls = get_calls_for(admin, envelope_id)
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("fault_429", 429), ("ok", 200)]
    gap = calls[1]["ts"] - calls[0]["ts"]
    assert gap >= 0.85, "Retry-After: 1 must be honoured, got gap %.3fs" % gap


def test_y08_sync_retries_after_connection_drop(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y08-A")
    envelope_id = contract["envelope_id"]
    admin.set_status(envelope_id, "signed", iso(now() - timedelta(seconds=5)))
    admin.faults("envelope_get", [{"drop": True}])
    response = do_sync(api, legal, contract)
    assert response.status_code == 200, response.content[:300]
    assert jbody(response)["status"] == "signed"
    calls = get_calls_for(admin, envelope_id)
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("fault_drop", 0), ("ok", 200)]


def test_y09_sync_retry_exhaustion_502_then_recover(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y09-A")
    envelope_id = contract["envelope_id"]
    admin.set_status(envelope_id, "signed", iso(now() - timedelta(seconds=5)))
    admin.faults("envelope_get", [{"status": 503}] * 3)
    bad = do_sync(api, legal, contract)
    assert bad.status_code == 502, bad.content[:300]
    assert jbody(bad) == {"error": "provider_unavailable"}
    calls = get_calls_for(admin, envelope_id)
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("fault_503", 503)] * 3
    assert refresh(api, legal, contract["id"])["status"] == "sent"

    good = do_sync(api, legal, contract)
    assert good.status_code == 200, good.content[:300]
    assert jbody(good)["status"] == "signed"
    calls = get_calls_for(admin, envelope_id)
    assert [c["outcome"] for c in calls] == ["fault_503", "fault_503", "fault_503", "ok"]


def test_y10_401_on_sync_refreshes_token_and_replays(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y10-A")
    envelope_id = contract["envelope_id"]
    admin.set_status(envelope_id, "signed", iso(now() - timedelta(seconds=5)))
    assert admin.stats()["token_issued"] == 1
    admin.faults("envelope_get", [{"status": 401}])
    response = do_sync(api, legal, contract)
    assert response.status_code == 200, response.content[:300]
    assert jbody(response)["status"] == "signed"
    calls = get_calls_for(admin, envelope_id)
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("fault_401", 401), ("ok", 200)]
    assert admin.stats()["token_issued"] == 2


def test_y11_invalid_retry_after_falls_back_to_half_second(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y11-A")
    envelope_id = contract["envelope_id"]
    admin.set_status(envelope_id, "signed", iso(now() - timedelta(seconds=5)))
    admin.faults("envelope_get", [{"status": 429, "retry_after": "9.5"}])
    response = do_sync(api, legal, contract)
    assert response.status_code == 200, response.content[:300]
    calls = get_calls_for(admin, envelope_id)
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("fault_429", 429), ("ok", 200)]
    gap = calls[1]["ts"] - calls[0]["ts"]
    assert 0.4 <= gap < 3.0, "invalid Retry-After must fall back to 0.5s, got gap %.3fs" % gap


def test_y12_reconcile_retries_each_retryable_5xx(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y12-A")
    admin.set_status(contract["envelope_id"], "signed", iso(now() - timedelta(seconds=5)))
    for index, code in enumerate((500, 502, 503, 504)):
        admin.faults("list", [{"status": code}])
        line = reconcile_line()
        # 第一次把 sent 改成 signed（1 changed），之后 provider 仍是 signed（0 changed）
        assert line == "reconciled 1 envelopes, %d changed" % (1 if index == 0 else 0), (code, line)
    statuses = [c["http_status"] for c in admin.stats()["list_calls"]]
    assert statuses == [500, 200, 502, 200, 503, 200, 504, 200]
    assert refresh(api, legal, contract["id"])["status"] == "signed"
    assert admin.stats()["token_issued"] == 1


def test_y13_reconcile_retries_429_honouring_retry_after(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y13-A")
    admin.set_status(contract["envelope_id"], "signed", iso(now() - timedelta(seconds=5)))
    admin.faults("list", [{"status": 429, "retry_after": 1}])
    assert reconcile_line() == "reconciled 1 envelopes, 1 changed"
    calls = admin.stats()["list_calls"]
    assert [c["http_status"] for c in calls] == [429, 200]
    gap = calls[1]["ts"] - calls[0]["ts"]
    assert gap >= 0.85, "Retry-After: 1 must be honoured, got gap %.3fs" % gap
    assert refresh(api, legal, contract["id"])["status"] == "signed"


def test_y14_reconcile_retries_after_connection_drop(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y14-A")
    admin.set_status(contract["envelope_id"], "signed", iso(now() - timedelta(seconds=5)))
    admin.faults("list", [{"drop": True}])
    assert reconcile_line() == "reconciled 1 envelopes, 1 changed"
    statuses = [c["http_status"] for c in admin.stats()["list_calls"]]
    assert statuses == [0, 200]
    assert refresh(api, legal, contract["id"])["status"] == "signed"


@pytest.mark.django_db(transaction=True)
def test_y15_reconcile_retry_exhaustion_fails_without_updating():
    admin = provider_admin()
    user = User.objects.create(name="法务重试", role="legal")
    api = Api()
    contract = submitted(api, user, "HT-Y15-A")
    envelope_id = contract["envelope_id"]
    admin.set_status(envelope_id, "signed", iso(now() - timedelta(seconds=5)))
    admin.faults("list", [{"status": 503}, {"status": 503}, {"status": 503}])

    proc = run_manage(["reconcile_envelopes"])
    assert proc.returncode != 0, (proc.returncode, proc.stdout[-1000:], proc.stderr[-2000:])
    assert "reconciled " not in proc.stdout, proc.stdout[-1000:]
    statuses = [c["http_status"] for c in admin.stats()["list_calls"]]
    assert statuses == [503, 503, 503], "list call must stop after 3 attempts"
    stored = Contract.objects.get(code="HT-Y15-A")
    assert stored.status == "sent"

    proc2 = run_manage(["reconcile_envelopes"])
    assert proc2.returncode == 0, (proc2.stdout[-1000:], proc2.stderr[-2000:])
    assert summary_line(proc2.stdout) == "reconciled 1 envelopes, 1 changed"
    stored.refresh_from_db()
    assert stored.status == "signed"
    assert admin.stats()["token_issued"] == 1


def test_y16_401_on_reconcile_refreshes_token_and_replays(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y16-A")
    admin.set_status(contract["envelope_id"], "signed", iso(now() - timedelta(seconds=5)))
    assert admin.stats()["token_issued"] == 1
    admin.faults("list", [{"status": 401}])
    assert reconcile_line() == "reconciled 1 envelopes, 1 changed"
    statuses = [c["http_status"] for c in admin.stats()["list_calls"]]
    assert statuses == [401, 200]
    assert admin.stats()["token_issued"] == 2
    assert refresh(api, legal, contract["id"])["status"] == "signed"


def test_y17_reconcile_invalid_retry_after_falls_back_to_half_second(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-Y17-A")
    admin.set_status(contract["envelope_id"], "signed", iso(now() - timedelta(seconds=5)))
    admin.faults("list", [{"status": 429, "retry_after": "9.5"}])
    assert reconcile_line() == "reconciled 1 envelopes, 1 changed"
    calls = admin.stats()["list_calls"]
    assert [c["http_status"] for c in calls] == [429, 200]
    gap = calls[1]["ts"] - calls[0]["ts"]
    assert 0.4 <= gap < 3.0, "invalid Retry-After must fall back to 0.5s, got gap %.3fs" % gap
