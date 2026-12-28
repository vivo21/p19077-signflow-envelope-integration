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
