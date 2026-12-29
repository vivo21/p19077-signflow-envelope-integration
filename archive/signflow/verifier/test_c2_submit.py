"""C2：发起签署（负载映射、幂等键、丢响应重试、重试上限、429 Retry-After、4xx 不重试）。"""
import base64
import hashlib
import time
from datetime import datetime, timedelta, timezone

import pytest

from helpers import (
    contract_payload,
    jbody,
    make_contract,
    provider_admin,
    refresh,
    submit_contract,
)

pytestmark = pytest.mark.django_db


def attempts_for(admin, code):
    return [a for a in admin.stats()["create_attempts"] if a["reference"] == code]


def parse_dt(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def test_s01_payload_mapping(api, legal):
    admin = provider_admin()
    raw = b"%PDF-1.4 verifier mapping document bytes"
    # 带 +08:00 偏移的到期时间，相对当前时间生成（避免固定日期过期后误判合法实现）
    due_text = (datetime.now(timezone(timedelta(hours=8))) + timedelta(days=40)).replace(microsecond=0).isoformat()
    payload = contract_payload(
        "HT-S01-A",
        title="负载映射专用合同",
        due_at=due_text,
        document_name="mapping-file.pdf",
        document_base64=base64.b64encode(raw).decode("ascii"),
        signers=[
            {"name": "签署人乙", "email": "yi@example.com", "order": 2},
            {"name": "签署人甲", "email": "jia@example.com", "order": 1},
        ],
    )
    created = api.post("/api/contracts/", payload, user=legal)
    assert created.status_code == 201, created.content[:300]
    contract = jbody(created)
    response = submit_contract(api, legal, contract["id"])
    assert response.status_code == 200, response.content[:300]
    body = jbody(response)
    assert body["status"] == "sent"
    assert body["submitted_at"] is not None
    assert body["document_sha256"] == hashlib.sha256(raw).hexdigest()
    assert body["document_size"] == len(raw)

    envelopes = {e["reference"]: e for e in admin.envelopes()}
    assert "HT-S01-A" in envelopes
    env_id = envelopes["HT-S01-A"]["envelope_id"]
    assert body["envelope_id"] == env_id
    full = admin.envelope(env_id)
    assert full["reference"] == "HT-S01-A"
    assert full["subject"] == "负载映射专用合同"
    assert parse_dt(full["created_at"]).tzinfo is not None
    attempts = attempts_for(admin, "HT-S01-A")
    assert len(attempts) == 1
    key = attempts[0]["key"]
    assert key and 8 <= len(key) <= 128
    assert full["idempotency_key"] == key

    # 信封创建请求的字段来自 mock 记录（admin 返回的 document/signers 即收到的原样）
    assert full["document"]["filename"] == "mapping-file.pdf"
    assert full["document"]["size"] == len(raw)
    assert full["document"]["sha256"] == hashlib.sha256(raw).hexdigest()
    # expires_at 的瞬时值应等于请求里的 due_at（+08:00 偏移需归一化为同一瞬时）
    assert parse_dt(full["expires_at"]) == parse_dt(due_text)
    assert full["signers"] == [
        {"name": "签署人甲", "email": "jia@example.com", "order": 1},
        {"name": "签署人乙", "email": "yi@example.com", "order": 2},
    ]

    other = make_contract(api, legal, "HT-S01-B")
    assert submit_contract(api, legal, other["id"]).status_code == 200
    other_key = attempts_for(admin, "HT-S01-B")[0]["key"]
    assert other_key != key, "different contracts need different idempotency keys"


def test_s02_idempotent_retry_after_lost_response(api, legal):
    admin = provider_admin()
    admin.faults("create", [{"status": 504, "commit": True}])
    c = make_contract(api, legal, "HT-S02-X")
    response = submit_contract(api, legal, c["id"])
    assert response.status_code == 200, response.content[:400]
    body = jbody(response)
    assert body["status"] == "sent"
    attempts = attempts_for(admin, "HT-S02-X")
    assert [a["outcome"] for a in attempts] == ["fault_504_committed", "replayed"]
    assert attempts[0]["key"] == attempts[1]["key"], "retry must reuse the persisted Idempotency-Key"
    envelopes = [e for e in admin.envelopes() if e["reference"] == "HT-S02-X"]
    assert len(envelopes) == 1, "504 after commit must not create a second envelope"
    assert body["envelope_id"] == envelopes[0]["envelope_id"]


def test_s03_retry_exhaustion_and_persisted_key(api, legal):
    admin = provider_admin()
    admin.faults("create", [{"status": 503}, {"status": 503}, {"status": 503}])
    c = make_contract(api, legal, "HT-S03-Y")
    response = submit_contract(api, legal, c["id"])
    assert response.status_code == 502, response.content[:400]
    assert jbody(response) == {"error": "provider_unavailable"}
    attempts = attempts_for(admin, "HT-S03-Y")
    assert len(attempts) == 3, "first attempt + at most 2 retries"
    assert all(a["outcome"] == "fault_503" for a in attempts)
    current = refresh(api, legal, c["id"])
    assert current["status"] == "draft"
    assert current["envelope_id"] is None
    assert [e for e in admin.envelopes() if e["reference"] == "HT-S03-Y"] == []

    retry = submit_contract(api, legal, c["id"])
    assert retry.status_code == 200, retry.content[:400]
    assert jbody(retry)["status"] == "sent"
    attempts = attempts_for(admin, "HT-S03-Y")
    assert len(attempts) == 4
    assert len({a["key"] for a in attempts}) == 1, "the persisted key must survive a failed submit"
    assert [e["reference"] for e in admin.envelopes()].count("HT-S03-Y") == 1


def test_s04_rate_limit_honors_retry_after(api, legal):
    admin = provider_admin()
    admin.faults("create", [{"status": 429, "retry_after": 1}])
    c = make_contract(api, legal, "HT-S04-Z")
    response = submit_contract(api, legal, c["id"])
    assert response.status_code == 200, response.content[:400]
    assert jbody(response)["status"] == "sent"
    attempts = attempts_for(admin, "HT-S04-Z")
    assert [a["outcome"] for a in attempts] == ["fault_429", "created"]
    gap = attempts[1]["ts"] - attempts[0]["ts"]
    assert gap >= 0.85, "Retry-After: 1 must be honoured, got gap %.3fs" % gap
    assert admin.stats()["token_issued"] == 1


def test_s05_no_provider_call_on_invalid_state(api, legal, viewer):
    admin = provider_admin()
    c = make_contract(api, legal, "HT-S05-W")
    assert submit_contract(api, legal, c["id"]).status_code == 200
    assert len(attempts_for(admin, "HT-S05-W")) == 1

    again = submit_contract(api, legal, c["id"])
    assert again.status_code == 409
    assert jbody(again) == {"error": "invalid_state"}
    assert len(attempts_for(admin, "HT-S05-W")) == 1, "invalid state must not call the provider"

    assert api.post("/api/contracts/%s/submit/" % c["id"], {}, user=viewer).status_code == 403
    assert api.post("/api/contracts/%s/submit/" % c["id"], {}).status_code == 401
    assert api.post("/api/contracts/999999/submit/", {}, user=legal).status_code == 404


def test_s06_provider_4xx_not_retried(api, legal):
    admin = provider_admin()
    admin.faults("create", [{"status": 422}])
    c = make_contract(api, legal, "HT-S06-V")
    response = submit_contract(api, legal, c["id"])
    assert response.status_code == 502, response.content[:400]
    assert jbody(response) == {"error": "provider_rejected"}
    attempts = attempts_for(admin, "HT-S06-V")
    assert [a["outcome"] for a in attempts] == ["fault_422"], "other 4xx must not be retried"
    current = refresh(api, legal, c["id"])
    assert current["status"] == "draft"

    retry = submit_contract(api, legal, c["id"])
    assert retry.status_code == 200, retry.content[:400]
    assert [e["reference"] for e in admin.envelopes()].count("HT-S06-V") == 1


def test_s07_invalid_retry_after_falls_back_to_half_second(api, legal):
    """D4：Retry-After 必须是整数秒；"9.5" 属非法值，必须按 0.5 秒等待（而不是 float 解析成 9.5 秒）。"""
    admin = provider_admin()
    admin.faults("create", [{"status": 429, "retry_after": "9.5"}])
    c = make_contract(api, legal, "HT-S07-A")
    started = time.time()
    response = submit_contract(api, legal, c["id"])
    elapsed = time.time() - started
    assert response.status_code == 200, response.content[:400]
    assert jbody(response)["status"] == "sent"
    attempts = attempts_for(admin, "HT-S07-A")
    assert [a["outcome"] for a in attempts] == ["fault_429", "created"]
    gap = attempts[1]["ts"] - attempts[0]["ts"]
    assert 0.4 <= gap < 3.0, "invalid Retry-After must fall back to 0.5s, got gap %.3fs" % gap
    assert elapsed < 6.0, "invalid Retry-After must not be parsed as float 9.5, elapsed %.3fs" % elapsed


def test_s08_missing_retry_after_falls_back_to_half_second(api, legal):
    admin = provider_admin()
    admin.faults("create", [{"status": 429, "omit_retry_after": True}])
    c = make_contract(api, legal, "HT-S08-A")
    started = time.time()
    response = submit_contract(api, legal, c["id"])
    elapsed = time.time() - started
    assert response.status_code == 200, response.content[:400]
    attempts = attempts_for(admin, "HT-S08-A")
    assert [a["outcome"] for a in attempts] == ["fault_429", "created"]
    gap = attempts[1]["ts"] - attempts[0]["ts"]
    assert 0.4 <= gap < 3.0, "missing Retry-After must fall back to 0.5s, got gap %.3fs" % gap
    assert elapsed < 6.0
