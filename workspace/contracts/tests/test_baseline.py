"""既有的 v1 基线测试：新建/列表/过滤/详情/删除/提交权限与状态。

这些断言描述必须保留的既有行为；接口联调改造完成后仍应全部通过。
"""
import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone
from io import StringIO

import pytest
from django.core.management import call_command
from django.test import Client

from contracts.models import Contract, Signer, User

pytestmark = pytest.mark.django_db


@pytest.fixture
def legal():
    return User.objects.create(name="法务甲", role="legal")


@pytest.fixture
def viewer():
    return User.objects.create(name="只读乙", role="viewer")


def payload(code="HT-2027-0001", **overrides):
    raw = b"%PDF-1.4 fake signflow document"
    data = {
        "code": code,
        "title": "年度框架协议",
        "counterparty": "示例相对方",
        "due_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "document_name": "contract.pdf",
        "document_base64": base64.b64encode(raw).decode("ascii"),
        "signers": [
            {"name": "甲", "email": "jia@example.com", "order": 1},
            {"name": "乙", "email": "yi@example.com", "order": 2},
        ],
    }
    data.update(overrides)
    return data


def post(client, path, data, user_id):
    headers = {"HTTP_X_USER_ID": str(user_id)} if user_id is not None else {}
    body = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    return client.post(path, data=body, content_type="application/json", **headers)


def get(client, path, user_id):
    headers = {"HTTP_X_USER_ID": str(user_id)} if user_id is not None else {}
    return client.get(path, **headers)


def test_create_and_list_contract(legal, viewer):
    client = Client()
    raw = base64.b64decode(payload()["document_base64"])
    response = post(client, "/api/contracts/", payload(), legal.id)
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["status"] == "draft"
    assert body["document_sha256"] == hashlib.sha256(raw).hexdigest()
    assert body["document_size"] == len(raw)
    assert [s["order"] for s in body["signers"]] == [1, 2]

    listing = get(client, "/api/contracts/", viewer.id)
    assert listing.status_code == 200
    assert listing.json()["count"] == 1
    assert listing.json()["contracts"][0]["code"] == "HT-2027-0001"

    detail = get(client, f"/api/contracts/{body['id']}/", viewer.id)
    assert detail.status_code == 200
    assert detail.json()["id"] == body["id"]
    assert get(client, "/api/contracts/99999/", viewer.id).status_code == 404


def test_create_validation_codes(legal, viewer):
    client = Client()
    assert post(client, "/api/contracts/", payload(code="x"), legal.id).json() == {"error": "invalid_code"}
    assert post(client, "/api/contracts/", payload(title=""), legal.id).json() == {"error": "invalid_title"}
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    assert post(client, "/api/contracts/", payload(due_at=past), legal.id).json() == {"error": "invalid_due_at"}
    assert post(client, "/api/contracts/", payload(due_at="2027-01-01T00:00:00"), legal.id).json() == {"error": "invalid_due_at"}
    assert post(client, "/api/contracts/", payload(document_name="a.exe"), legal.id).json() == {"error": "invalid_document"}
    assert post(client, "/api/contracts/", payload(document_base64="@@not-base64@@"), legal.id).json() == {"error": "invalid_document"}
    assert post(client, "/api/contracts/", payload(signers=[]), legal.id).json() == {"error": "invalid_signers"}
    bad_order = payload(signers=[{"name": "甲", "email": "jia@example.com", "order": 2}])
    assert post(client, "/api/contracts/", bad_order, legal.id).json() == {"error": "invalid_signers"}
    assert post(client, "/api/contracts/", payload(), viewer.id).status_code == 403
    assert post(client, "/api/contracts/", payload(), None).status_code == 401
    assert post(client, "/api/contracts/", "{not json", legal.id).json() == {"error": "invalid_json"}

    assert post(client, "/api/contracts/", payload(), legal.id).status_code == 201
    conflict = post(client, "/api/contracts/", payload(), legal.id)
    assert conflict.status_code == 409
    assert conflict.json() == {"error": "code_exists"}


def test_list_filter_and_invalid_status(legal, viewer):
    client = Client()
    assert post(client, "/api/contracts/", payload(code="HT-A-001"), legal.id).status_code == 201
    assert post(client, "/api/contracts/", payload(code="HT-A-002"), legal.id).status_code == 201
    Contract.objects.filter(code="HT-A-002").update(status="sent")
    drafts = get(client, "/api/contracts/?status=draft", viewer.id).json()
    assert [c["code"] for c in drafts["contracts"]] == ["HT-A-001"]
    sent = get(client, "/api/contracts/?status=sent", viewer.id).json()
    assert [c["code"] for c in sent["contracts"]] == ["HT-A-002"]
    bad = get(client, "/api/contracts/?status=bogus", viewer.id)
    assert bad.status_code == 400
    assert bad.json() == {"error": "invalid_status"}


def test_detail_and_delete_rules(legal, viewer):
    client = Client()
    created = post(client, "/api/contracts/", payload(code="HT-D-001"), legal.id).json()
    path = f"/api/contracts/{created['id']}/"
    viewer_delete = client.delete(path, HTTP_X_USER_ID=str(viewer.id))
    assert viewer_delete.status_code == 403
    anonymous = client.delete(path)
    assert anonymous.status_code == 401
    ok = client.delete(path, HTTP_X_USER_ID=str(legal.id))
    assert ok.status_code == 204
    assert get(client, path, legal.id).status_code == 404

    created2 = post(client, "/api/contracts/", payload(code="HT-D-002"), legal.id).json()
    Contract.objects.filter(pk=created2["id"]).update(status="sent")
    non_draft = client.delete(f"/api/contracts/{created2['id']}/", HTTP_X_USER_ID=str(legal.id))
    assert non_draft.status_code == 409
    assert non_draft.json() == {"error": "invalid_state"}


def test_submit_auth_and_state(legal, viewer):
    client = Client()
    contract = Contract.objects.create(
        code="HT-S-001",
        title="已发送合同",
        counterparty="相对方",
        status="sent",
        due_at=datetime.now(timezone.utc) + timedelta(days=1),
        document_name="a.pdf",
        document_bytes=b"%PDF-1.4",
        document_sha256=hashlib.sha256(b"%PDF-1.4").hexdigest(),
        document_size=8,
    )
    path = f"/api/contracts/{contract.id}/submit/"
    assert post(client, path, {}, viewer.id).status_code == 403
    assert post(client, path, {}, None).status_code == 401
    assert post(client, "/api/contracts/99999/submit/", {}, legal.id).status_code == 404
    already = post(client, path, {}, legal.id)
    assert already.status_code == 409
    assert already.json() == {"error": "invalid_state"}


def test_seed_demo_idempotent():
    call_command("seed_demo", stdout=StringIO())
    users = User.objects.count()
    contracts = Contract.objects.count()
    assert users == 3
    assert contracts == 2
    call_command("seed_demo", stdout=StringIO())
    assert User.objects.count() == users
    assert Contract.objects.count() == contracts
    assert Signer.objects.filter(contract__code="DEMO-001").count() == 2
