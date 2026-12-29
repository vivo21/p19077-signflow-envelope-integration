"""回归：v1 既有端点与规则（基线实现也应当通过）。"""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from io import StringIO

import pytest
from django.core.management import call_command

from contracts.models import Contract, Signer, User

from helpers import Api, contract_payload, document_bytes, jbody, make_contract, submit_contract

pytestmark = pytest.mark.django_db


def test_r01_list_detail_and_shape(api, legal, viewer):
    payload = contract_payload("HT-R-001")
    created = api.post("/api/contracts/", payload, user=legal)
    assert created.status_code == 201
    body = jbody(created)
    raw = document_bytes("HT-R-001")
    for key in (
        "id", "code", "title", "counterparty", "status", "due_at", "created_at", "updated_at",
        "document_name", "document_sha256", "document_size", "signers",
    ):
        assert key in body, key
    assert body["status"] == "draft"
    assert body["code"] == "HT-R-001"
    assert body["document_sha256"] == hashlib.sha256(raw).hexdigest()
    assert body["document_size"] == len(raw)
    assert [s["order"] for s in body["signers"]] == [1, 2]
    assert [s["email"] for s in body["signers"]] == ["jia@example.com", "yi@example.com"]
    due = datetime.fromisoformat(body["due_at"].replace("Z", "+00:00"))
    assert due == datetime.fromisoformat(payload["due_at"])
    assert due.tzinfo is not None

    second = make_contract(api, legal, "HT-R-002")
    listing = api.get("/api/contracts/", user=viewer)
    assert listing.status_code == 200
    data = jbody(listing)
    assert data["count"] == 2
    assert [c["code"] for c in data["contracts"]] == ["HT-R-001", "HT-R-002"]
    assert [c["id"] for c in data["contracts"]] == [body["id"], second["id"]]

    detail = api.get("/api/contracts/%s/" % body["id"], user=viewer)
    assert detail.status_code == 200
    assert jbody(detail)["id"] == body["id"]

    missing = api.get("/api/contracts/999999/", user=viewer)
    assert missing.status_code == 404
    assert jbody(missing) == {"error": "not_found"}


def test_r02_create_validation_codes(api, legal, viewer):
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    naive = "2027-01-01T00:00:00"
    cases = [
        ({"code": "x"}, 400, "invalid_code"),
        ({"title": ""}, 400, "invalid_title"),
        ({"counterparty": ""}, 400, "invalid_counterparty"),
        ({"due_at": past}, 400, "invalid_due_at"),
        ({"due_at": naive}, 400, "invalid_due_at"),
        ({"document_name": "a.exe"}, 400, "invalid_document"),
        ({"document_name": "dir/a.pdf"}, 400, "invalid_document"),
        ({"document_base64": "@@not-base64@@"}, 400, "invalid_document"),
        ({"document_base64": ""}, 400, "invalid_document"),
        ({"signers": []}, 400, "invalid_signers"),
        ({"signers": [{"name": "甲", "email": "jia@example.com", "order": 2}]}, 400, "invalid_signers"),
        ({"signers": [{"name": "甲", "email": "not-an-email", "order": 1}]}, 400, "invalid_signers"),
    ]
    for overrides, expected_status, expected_error in cases:
        body = contract_payload("HT-V-001")
        body.update(overrides)
        response = api.post("/api/contracts/", body, user=legal)
        assert response.status_code == expected_status, (overrides, response.status_code, response.content[:200])
        assert jbody(response) == {"error": expected_error}, (overrides, response.content[:200])

    malformed = api.post("/api/contracts/", raw=b"{not json", user=legal)
    assert malformed.status_code == 400
    assert jbody(malformed) == {"error": "invalid_json"}

    forbidden = api.post("/api/contracts/", contract_payload("HT-V-002"), user=viewer)
    assert forbidden.status_code == 403
    assert jbody(forbidden) == {"error": "forbidden"}

    anonymous = api.post("/api/contracts/", contract_payload("HT-V-003"))
    assert anonymous.status_code == 401
    assert jbody(anonymous) == {"error": "unauthorized"}

    unknown = api.post("/api/contracts/", contract_payload("HT-V-004"), user=999999)
    assert unknown.status_code == 401

    assert api.post("/api/contracts/", contract_payload("HT-V-005"), user=legal).status_code == 201
    conflict = api.post("/api/contracts/", contract_payload("HT-V-005"), user=legal)
    assert conflict.status_code == 409
    assert jbody(conflict) == {"error": "code_exists"}


def test_r03_list_filter_and_invalid_status(api, legal, viewer):
    make_contract(api, legal, "HT-F-001")
    make_contract(api, legal, "HT-F-002")
    Contract.objects.filter(code="HT-F-002").update(status="sent")

    drafts = jbody(api.get("/api/contracts/?status=draft", user=viewer))
    assert [c["code"] for c in drafts["contracts"]] == ["HT-F-001"]
    assert drafts["count"] == 1
    sent = jbody(api.get("/api/contracts/?status=sent", user=viewer))
    assert [c["code"] for c in sent["contracts"]] == ["HT-F-002"]

    bad = api.get("/api/contracts/?status=bogus", user=viewer)
    assert bad.status_code == 400
    assert jbody(bad) == {"error": "invalid_status"}


def test_r04_delete_rules(api, legal, viewer):
    created = make_contract(api, legal, "HT-D-001")
    path = "/api/contracts/%s/" % created["id"]
    assert api.delete(path, user=viewer).status_code == 403
    assert api.delete(path).status_code == 401
    deleted = api.delete(path, user=legal)
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert api.get(path, user=legal).status_code == 404

    second = make_contract(api, legal, "HT-D-002")
    Contract.objects.filter(pk=second["id"]).update(status="sent")
    blocked = api.delete("/api/contracts/%s/" % second["id"], user=legal)
    assert blocked.status_code == 409
    assert jbody(blocked) == {"error": "invalid_state"}


def test_r05_submit_authz_state_and_success(api, legal, viewer):
    created = make_contract(api, legal, "HT-S-001")
    path = "/api/contracts/%s/submit/" % created["id"]
    assert api.post(path, {}, user=viewer).status_code == 403
    assert api.post(path, {}).status_code == 401
    assert api.post("/api/contracts/999999/submit/", {}, user=legal).status_code == 404
    first = submit_contract(api, legal, created["id"])
    assert first.status_code == 200, first.content[:300]
    assert jbody(first)["status"] == "sent"
    again = submit_contract(api, legal, created["id"])
    assert again.status_code == 409
    assert jbody(again) == {"error": "invalid_state"}


def test_r06_seed_demo_idempotent():
    out = StringIO()
    call_command("seed_demo", stdout=out)
    users = User.objects.count()
    contracts = Contract.objects.count()
    assert users == 3
    assert contracts == 2
    call_command("seed_demo", stdout=StringIO())
    assert User.objects.count() == users
    assert Contract.objects.count() == contracts
    assert Signer.objects.filter(contract__code="DEMO-001").count() == 2
    roles = set(User.objects.values_list("role", flat=True))
    assert roles == {"legal", "viewer"}
