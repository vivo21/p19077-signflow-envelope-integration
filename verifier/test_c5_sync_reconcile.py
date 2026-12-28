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
