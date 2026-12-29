"""C4-1：签署文档下载（代理、校验和、本地缓存、状态门禁）。"""
import hashlib
from datetime import timedelta

import pytest

from helpers import (
    deliver_webhook,
    iso,
    jbody,
    make_contract,
    now,
    provider_admin,
    refresh,
    submit_contract,
    unique_event_id,
    webhook_body,
)

pytestmark = pytest.mark.django_db


def submitted(api, legal, code):
    contract = make_contract(api, legal, code)
    response = submit_contract(api, legal, contract["id"])
    assert response.status_code == 200, response.content[:300]
    body = jbody(response)
    assert body["status"] == "sent" and body["envelope_id"]
    return body


def signed_contract(api, legal, admin, code):
    contract = submitted(api, legal, code)
    envelope_id = contract["envelope_id"]
    occurred = now() - timedelta(seconds=5)
    status, payload = admin.set_status(envelope_id, "signed", iso(occurred))
    assert status == 200, payload
    response = deliver_webhook(
        api,
        webhook_body(unique_event_id(), "envelope.signed", envelope_id, iso(occurred)),
    )
    assert response.status_code == 200, response.content[:300]
    assert jbody(response)["changed"] is True
    return contract


def test_d01_document_proxied_then_cached(api, legal):
    admin = provider_admin()
    contract = signed_contract(api, legal, admin, "HT-D01-A")
    envelope_id = contract["envelope_id"]
    full = admin.envelope(envelope_id)
    expected = bytes.fromhex(full["document_hex"])
    digest = hashlib.sha256(expected).hexdigest()
    assert digest == full["document_sha256"]
    assert admin.stats()["document_calls"] == []

    first = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert first.status_code == 200, first.content[:300]
    assert first["Content-Type"].startswith("application/pdf")
    assert first.content == expected
    assert first.headers.get("X-Document-Sha256") == digest
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("ok", 200)]

    second = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert second.status_code == 200
    assert second.content == expected
    assert second.headers.get("X-Document-Sha256") == digest
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert len(calls) == 1, "second download must be served from the local cache"


def test_d02_document_not_ready(api, legal):
    admin = provider_admin()
    sent = submitted(api, legal, "HT-D02-A")
    response = api.get("/api/contracts/%s/document/" % sent["id"], user=legal)
    assert response.status_code == 409
    assert jbody(response) == {"error": "document_not_ready"}

    draft = make_contract(api, legal, "HT-D02-B")
    response = api.get("/api/contracts/%s/document/" % draft["id"], user=legal)
    assert response.status_code == 409
    assert jbody(response) == {"error": "document_not_ready"}

    assert api.get("/api/contracts/999999/document/", user=legal).status_code == 404
    assert api.get("/api/contracts/%s/document/" % sent["id"]).status_code == 401
    assert api.get("/api/contracts/%s/document/" % sent["id"], user=999999).status_code == 401
    assert admin.stats()["document_calls"] == [], "not-ready contracts must not call the provider"


def test_d03_checksum_mismatch_not_cached(api, legal):
    admin = provider_admin()
    contract = signed_contract(api, legal, admin, "HT-D03-A")
    envelope_id = contract["envelope_id"]
    expected = bytes.fromhex(admin.envelope(envelope_id)["document_hex"])
    admin.faults("document", [{"checksum": "0" * 64}])

    bad = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert bad.status_code == 502, bad.content[:300]
    assert jbody(bad) == {"error": "document_checksum_mismatch"}
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("fault_checksum", 200)]

    good = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert good.status_code == 200
    assert good.content == expected
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert [c["outcome"] for c in calls] == ["fault_checksum", "ok"]

    cached = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert cached.status_code == 200
    assert cached.content == expected
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert len(calls) == 2


def test_d04_provider_document_missing_maps_409(api, legal):
    admin = provider_admin()
    contract = signed_contract(api, legal, admin, "HT-D04-A")
    envelope_id = contract["envelope_id"]
    admin.faults("document", [{"status": 404}])
    response = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert response.status_code == 409, response.content[:300]
    assert jbody(response) == {"error": "document_not_ready"}
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("fault_404", 404)]

    good = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert good.status_code == 200
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert [c["outcome"] for c in calls] == ["fault_404", "ok"]


def test_d05_document_retries_each_retryable_5xx(api, legal):
    """D2：document 下载遇到 500/502/503/504 各自都按策略重试并成功。"""
    admin = provider_admin()
    for index, code in enumerate((500, 502, 503, 504)):
        contract = signed_contract(api, legal, admin, "HT-D05-%d" % (index + 1))
        envelope_id = contract["envelope_id"]
        expected = bytes.fromhex(admin.envelope(envelope_id)["document_hex"])
        admin.faults("document", [{"status": code}])
        response = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
        assert response.status_code == 200, (code, response.content[:300])
        assert response.content == expected
        calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
        assert [(c["outcome"], c["http_status"]) for c in calls] == [
            ("fault_%d" % code, code),
            ("ok", 200),
        ], (code, calls)
    assert admin.stats()["token_issued"] == 1


def test_d06_document_retries_429_honouring_retry_after(api, legal):
    admin = provider_admin()
    contract = signed_contract(api, legal, admin, "HT-D06-A")
    envelope_id = contract["envelope_id"]
    admin.faults("document", [{"status": 429, "retry_after": 1}])
    response = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert response.status_code == 200, response.content[:300]
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("fault_429", 429), ("ok", 200)]
    gap = calls[1]["ts"] - calls[0]["ts"]
    assert gap >= 0.85, "Retry-After: 1 must be honoured, got gap %.3fs" % gap


def test_d07_document_retries_after_connection_drop(api, legal):
    admin = provider_admin()
    contract = signed_contract(api, legal, admin, "HT-D07-A")
    envelope_id = contract["envelope_id"]
    expected = bytes.fromhex(admin.envelope(envelope_id)["document_hex"])
    admin.faults("document", [{"drop": True}])
    response = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert response.status_code == 200, response.content[:300]
    assert response.content == expected
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("fault_drop", 0), ("ok", 200)]


def test_d08_document_retry_exhaustion_502_then_recover(api, legal):
    admin = provider_admin()
    contract = signed_contract(api, legal, admin, "HT-D08-A")
    envelope_id = contract["envelope_id"]
    expected = bytes.fromhex(admin.envelope(envelope_id)["document_hex"])
    admin.faults("document", [{"status": 503}] * 3)
    bad = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert bad.status_code == 502, bad.content[:300]
    assert jbody(bad) == {"error": "provider_unavailable"}
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("fault_503", 503)] * 3

    good = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert good.status_code == 200, good.content[:300]
    assert good.content == expected
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert [c["outcome"] for c in calls] == ["fault_503", "fault_503", "fault_503", "ok"]


def test_d09_401_on_document_refreshes_token_and_replays(api, legal):
    admin = provider_admin()
    contract = signed_contract(api, legal, admin, "HT-D09-A")
    envelope_id = contract["envelope_id"]
    assert admin.stats()["token_issued"] == 1
    admin.faults("document", [{"status": 401}])
    response = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert response.status_code == 200, response.content[:300]
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("fault_401", 401), ("ok", 200)]
    assert admin.stats()["token_issued"] == 2


def test_d10_missing_retry_after_falls_back_to_half_second(api, legal):
    admin = provider_admin()
    contract = signed_contract(api, legal, admin, "HT-D10-A")
    envelope_id = contract["envelope_id"]
    admin.faults("document", [{"status": 429, "omit_retry_after": True}])
    response = api.get("/api/contracts/%s/document/" % contract["id"], user=legal)
    assert response.status_code == 200, response.content[:300]
    calls = [c for c in admin.stats()["document_calls"] if c["envelope_id"] == envelope_id]
    assert [(c["outcome"], c["http_status"]) for c in calls] == [("fault_429", 429), ("ok", 200)]
    gap = calls[1]["ts"] - calls[0]["ts"]
    assert 0.4 <= gap < 3.0, "missing Retry-After must fall back to 0.5s, got gap %.3fs" % gap
