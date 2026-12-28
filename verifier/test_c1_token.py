"""C1：provider 访问令牌（单次获取 + 缓存复用 + 401 重放 + 跨进程共享）。"""
import json
import os

import pytest

from contracts.models import User

from helpers import (
    Api,
    jbody,
    make_contract,
    provider_admin,
    refresh,
    run_manage,
    submit_contract,
    summary_line,
)

pytestmark = pytest.mark.django_db


def attempts_for(admin, code):
    return [a for a in admin.stats()["create_attempts"] if a["reference"] == code]


def test_t01_submit_uses_provider_and_caches_token(api, legal):
    admin = provider_admin()
    a = make_contract(api, legal, "HT-T01-A")
    b = make_contract(api, legal, "HT-T01-B")
    c = make_contract(api, legal, "HT-T01-C")

    first = submit_contract(api, legal, a["id"])
    assert first.status_code == 200, first.content[:300]
    body = jbody(first)
    assert body["status"] == "sent"
    assert isinstance(body["envelope_id"], str) and body["envelope_id"].startswith("env_")
    assert body["submitted_at"] is not None
    envelopes = {e["reference"]: e for e in admin.envelopes()}
    assert envelopes["HT-T01-A"]["envelope_id"] == body["envelope_id"]
    stats = admin.stats()
    assert stats["token_issued"] == 1
    assert stats["token_requests"] == 1
    assert len(attempts_for(admin, "HT-T01-A")) == 1

    for contract in (b, c):
        response = submit_contract(api, legal, contract["id"])
        assert response.status_code == 200, response.content[:300]
        assert jbody(response)["status"] == "sent"
    stats = admin.stats()
    assert stats["token_issued"] == 1, "valid cached token must be reused"
    assert stats["envelopes_count"] == 3
    assert {e["reference"] for e in admin.envelopes()} == {"HT-T01-A", "HT-T01-B", "HT-T01-C"}

    text = first.content.decode("utf-8", "replace")
    assert os.environ["SIGNFLOW_INKSEAL_CLIENT_SECRET"] not in text
    assert os.environ["SIGNFLOW_INKSEAL_WEBHOOK_SECRET"] not in text
    assert stats["last_token"] and stats["last_token"] not in text
    assert stats["last_token"] not in json.dumps(jbody(api.get("/api/contracts/", user=legal)))


def test_t02_token_refresh_and_replay_on_401(api, legal):
    admin = provider_admin()
    a = make_contract(api, legal, "HT-T02-A")
    assert submit_contract(api, legal, a["id"]).status_code == 200
    assert admin.stats()["token_issued"] == 1

    admin.revoke_tokens()
    b = make_contract(api, legal, "HT-T02-B")
    response = submit_contract(api, legal, b["id"])
    assert response.status_code == 200, response.content[:300]
    assert jbody(response)["status"] == "sent"
    stats = admin.stats()
    assert stats["token_issued"] == 2, "revoked token must trigger exactly one refresh"
    rounds = attempts_for(admin, "HT-T02-B")
    assert [a["outcome"] for a in rounds] == ["unauthorized", "created"]
    assert [e["reference"] for e in admin.envelopes()].count("HT-T02-B") == 1


def test_t03_repeated_401_provider_auth_failed(api, legal):
    admin = provider_admin()
    a = make_contract(api, legal, "HT-T03-A")
    assert submit_contract(api, legal, a["id"]).status_code == 200
    b = make_contract(api, legal, "HT-T03-B")

    admin.faults("create", [{"status": 401}, {"status": 401}])
    response = submit_contract(api, legal, b["id"])
    assert response.status_code == 502, response.content[:300]
    assert jbody(response) == {"error": "provider_auth_failed"}
    stats = admin.stats()
    assert stats["token_issued"] == 2, "one refresh only"
    assert [a["outcome"] for a in attempts_for(admin, "HT-T03-B")] == ["fault_401", "fault_401"]
    assert refresh(api, legal, b["id"])["status"] == "draft"

    retry = submit_contract(api, legal, b["id"])
    assert retry.status_code == 200, retry.content[:300]
    assert jbody(retry)["status"] == "sent"
    assert [e["reference"] for e in admin.envelopes()].count("HT-T03-B") == 1
    assert admin.stats()["token_issued"] == 2


@pytest.mark.django_db(transaction=True)
def test_t04_token_cached_across_processes():
    admin = provider_admin()
    user = User.objects.create(name="法务跨进程", role="legal")
    api = Api()
    a = make_contract(api, user, "HT-T04-A")
    assert submit_contract(api, user, a["id"]).status_code == 200
    assert admin.stats()["token_issued"] == 1

    proc = run_manage(["reconcile_envelopes"])
    assert proc.returncode == 0, (proc.stdout[-1000:], proc.stderr[-2000:])
    assert summary_line(proc.stdout) == "reconciled 1 envelopes, 0 changed"
    stats = admin.stats()
    assert stats["token_issued"] == 1, "a fresh process must reuse the persisted token"
    assert len(stats["list_calls"]) >= 1
    assert stats["list_calls"][-1]["http_status"] == 200


def test_t05_token_preemptively_refreshed_when_remaining_under_60_seconds(api, legal):
    """D1：token_ttl=30 → 剩余有效期始终不足 60 秒，下一次业务调用必须在收到 401 之前就换新 token。"""
    admin = provider_admin()
    status, payload = admin.post("/__admin/config", {"token_ttl": 30})
    assert status == 200, payload
    a = make_contract(api, legal, "HT-T05-A")
    b = make_contract(api, legal, "HT-T05-B")

    first = submit_contract(api, legal, a["id"])
    assert first.status_code == 200, first.content[:300]
    stats = admin.stats()
    assert stats["token_issued"] == 1
    assert [r["outcome"] for r in attempts_for(admin, "HT-T05-A")] == ["created"]

    second = submit_contract(api, legal, b["id"])
    assert second.status_code == 200, second.content[:400]
    assert jbody(second)["status"] == "sent"
    stats = admin.stats()
    assert stats["token_issued"] == 2, "a token with <60s remaining must be refreshed before use"
    assert stats["token_requests"] == 2
    rounds = attempts_for(admin, "HT-T05-B")
    assert [r["outcome"] for r in rounds] == ["created"], "refresh must happen before any 401, not as a 401 replay"
    assert [e["reference"] for e in admin.envelopes()].count("HT-T05-B") == 1
