"""C3：provider 回调（HMAC 验签、时间窗、持久去重、乱序保护、终态不可逆）。"""
import time
from datetime import datetime, timedelta, timezone

import pytest

from helpers import (
    deliver_webhook,
    iso,
    jbody,
    make_contract,
    now,
    provider_admin,
    refresh,
    sign_headers,
    submit_contract,
    unique_event_id,
    webhook_body,
)

pytestmark = pytest.mark.django_db


def parse_dt(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def submitted(api, legal, code):
    contract = make_contract(api, legal, code)
    response = submit_contract(api, legal, contract["id"])
    assert response.status_code == 200, response.content[:300]
    body = jbody(response)
    assert body["status"] == "sent" and body["envelope_id"]
    return body


def test_w01_signed_event_updates_status_and_signed_at(api, legal):
    admin = provider_admin()
    contract = submitted(api, legal, "HT-W01-A")
    occurred = now() - timedelta(seconds=10)
    body = webhook_body(unique_event_id(), "envelope.signed", contract["envelope_id"], iso(occurred))
    response = deliver_webhook(api, body)
    assert response.status_code == 200, response.content[:300]
    assert jbody(response) == {"ok": True, "duplicate": False, "changed": True}
    current = refresh(api, legal, contract["id"])
    assert current["status"] == "signed"
    assert parse_dt(current["signed_at"]) == parse_dt(iso(occurred))
    assert current["envelope_id"] == contract["envelope_id"]
    assert len([a for a in admin.stats()["create_attempts"] if a["reference"] == "HT-W01-A"]) == 1
    assert admin.stats()["get_calls"] == []
    assert admin.stats()["document_calls"] == []


def test_w02_bad_or_missing_signature_rejected(api, legal):
    contract = submitted(api, legal, "HT-W02-A")
    occurred = iso(now() - timedelta(seconds=10))
    body = webhook_body(unique_event_id(), "envelope.signed", contract["envelope_id"], occurred)

    forged = deliver_webhook(api, body, headers=sign_headers(body, signature="0" * 64))
    assert forged.status_code == 401
    assert jbody(forged) == {"error": "invalid_signature"}
    assert refresh(api, legal, contract["id"])["status"] == "sent"

    missing = deliver_webhook(api, body, headers={})
    assert missing.status_code == 401
    assert jbody(missing) == {"error": "invalid_signature"}

    # 用原 body 的签名去送被篡改的 body
    headers = sign_headers(body)
    tampered = webhook_body(unique_event_id(), "envelope.signed", contract["envelope_id"], iso(now()))
    response = api.post("/api/webhooks/inkseal/", raw=tampered, headers=headers)
    assert response.status_code == 401
    assert jbody(response) == {"error": "invalid_signature"}
    assert refresh(api, legal, contract["id"])["status"] == "sent"

    ok = deliver_webhook(api, body)
    assert ok.status_code == 200
    assert jbody(ok)["changed"] is True
    assert refresh(api, legal, contract["id"])["status"] == "signed"


def test_w03_timestamp_window(api, legal):
    contract = submitted(api, legal, "HT-W03-A")
    body = webhook_body(unique_event_id(), "envelope.signed", contract["envelope_id"], iso(now() - timedelta(seconds=5)))
    ts = int(time.time())
    old = deliver_webhook(api, body, timestamp=ts - 400)
    assert old.status_code == 401
    assert jbody(old) == {"error": "stale_timestamp"}
    future = deliver_webhook(api, body, timestamp=ts + 400)
    assert future.status_code == 401
    assert jbody(future) == {"error": "stale_timestamp"}
    assert refresh(api, legal, contract["id"])["status"] == "sent"

    recent = deliver_webhook(api, body, timestamp=ts - 60)
    assert recent.status_code == 200
    assert jbody(recent)["changed"] is True
    assert refresh(api, legal, contract["id"])["status"] == "signed"


def test_w04_duplicate_event_id_idempotent(api, legal):
    contract = submitted(api, legal, "HT-W04-A")
    event_id = unique_event_id()
    occurred = iso(now() - timedelta(seconds=10))
    body = webhook_body(event_id, "envelope.signed", contract["envelope_id"], occurred)
    first = deliver_webhook(api, body)
    assert first.status_code == 200
    assert jbody(first) == {"ok": True, "duplicate": False, "changed": True}
    signed_at = refresh(api, legal, contract["id"])["signed_at"]

    duplicate = deliver_webhook(api, body)
    assert duplicate.status_code == 200
    assert jbody(duplicate) == {"ok": True, "duplicate": True, "changed": False}
    assert refresh(api, legal, contract["id"])["signed_at"] == signed_at

    # 同一个 event_id、不同载荷（甚至不同事件类型）也必须被当作重复
    other = webhook_body(event_id, "envelope.voided", contract["envelope_id"], iso(now()))
    again = deliver_webhook(api, other)
    assert again.status_code == 200
    assert jbody(again) == {"ok": True, "duplicate": True, "changed": False}
    current = refresh(api, legal, contract["id"])
    assert current["status"] == "signed"
    assert current["signed_at"] == signed_at
    assert current["voided_at"] is None


def test_w05_unknown_envelope_not_recorded(api, legal):
    event_id = unique_event_id()
    occurred = iso(now() - timedelta(seconds=10))
    unknown = webhook_body(event_id, "envelope.signed", "env_does_not_exist", occurred)
    response = deliver_webhook(api, unknown)
    assert response.status_code == 404
    assert jbody(response) == {"error": "unknown_envelope"}

    contract = submitted(api, legal, "HT-W05-A")
    real = webhook_body(event_id, "envelope.signed", contract["envelope_id"], occurred)
    response = deliver_webhook(api, real)
    assert response.status_code == 200, response.content[:300]
    assert jbody(response) == {"ok": True, "duplicate": False, "changed": True}
    assert refresh(api, legal, contract["id"])["status"] == "signed"


def test_w06_out_of_order_older_event_ignored(api, legal):
    contract = submitted(api, legal, "HT-W06-A")
    newer = now() - timedelta(seconds=5)
    older = now() - timedelta(seconds=50)
    signed = webhook_body(unique_event_id(), "envelope.signed", contract["envelope_id"], iso(newer))
    response = deliver_webhook(api, signed)
    assert response.status_code == 200
    assert jbody(response)["changed"] is True

    late = webhook_body(unique_event_id(), "envelope.sent", contract["envelope_id"], iso(older))
    response = deliver_webhook(api, late)
    assert response.status_code == 200
    assert jbody(response) == {"ok": True, "duplicate": False, "changed": False}
    current = refresh(api, legal, contract["id"])
    assert current["status"] == "signed"
    assert parse_dt(current["signed_at"]) == parse_dt(iso(newer))


def test_w07_terminal_states_do_not_regress(api, legal):
    declined = submitted(api, legal, "HT-W07-A")
    t1 = now() - timedelta(seconds=20)
    response = deliver_webhook(
        api, webhook_body(unique_event_id(), "envelope.declined", declined["envelope_id"], iso(t1))
    )
    assert response.status_code == 200
    assert jbody(response)["changed"] is True
    current = refresh(api, legal, declined["id"])
    assert current["status"] == "declined"
    assert parse_dt(current["declined_at"]) == parse_dt(iso(t1))

    response = deliver_webhook(
        api, webhook_body(unique_event_id(), "envelope.signed", declined["envelope_id"], iso(now() - timedelta(seconds=1)))
    )
    assert response.status_code == 200
    assert jbody(response)["changed"] is False
    current = refresh(api, legal, declined["id"])
    assert current["status"] == "declined"
    assert current["signed_at"] is None

    signed = submitted(api, legal, "HT-W07-B")
    response = deliver_webhook(
        api, webhook_body(unique_event_id(), "envelope.signed", signed["envelope_id"], iso(t1))
    )
    assert jbody(response)["changed"] is True
    response = deliver_webhook(
        api, webhook_body(unique_event_id(), "envelope.voided", signed["envelope_id"], iso(now() - timedelta(seconds=1)))
    )
    assert response.status_code == 200
    assert jbody(response)["changed"] is False
    current = refresh(api, legal, signed["id"])
    assert current["status"] == "signed"
    assert current["voided_at"] is None


def test_w08_unknown_event_type_recorded_but_ignored(api, legal):
    contract = submitted(api, legal, "HT-W08-A")
    event_id = unique_event_id()
    body = webhook_body(event_id, "envelope.reminder", contract["envelope_id"], iso(now() - timedelta(seconds=10)))
    response = deliver_webhook(api, body)
    assert response.status_code == 200
    assert jbody(response) == {"ok": True, "duplicate": False, "changed": False}
    assert refresh(api, legal, contract["id"])["status"] == "sent"

    duplicate = deliver_webhook(api, body)
    assert jbody(duplicate) == {"ok": True, "duplicate": True, "changed": False}

    signed = webhook_body(
        unique_event_id(), "envelope.signed", contract["envelope_id"], iso(now() - timedelta(seconds=1))
    )
    response = deliver_webhook(api, signed)
    assert response.status_code == 200
    assert jbody(response)["changed"] is True
    assert refresh(api, legal, contract["id"])["status"] == "signed"


def test_w10_long_unknown_event_string_is_accepted_and_recorded(api, legal):
    """D3：TASK 只要求 event 是任意字符串；79 字符未知事件必须被登记、改状态为 false、且可按 event_id 去重。"""
    contract = submitted(api, legal, "HT-W10-A")
    long_event = "envelope." + "x" * 70
    assert len(long_event) == 79
    event_id = unique_event_id()
    occurred = now() - timedelta(seconds=10)
    body = webhook_body(event_id, long_event, contract["envelope_id"], iso(occurred))
    response = deliver_webhook(api, body)
    assert response.status_code == 200, response.content[:400]
    assert jbody(response) == {"ok": True, "duplicate": False, "changed": False}
    assert refresh(api, legal, contract["id"])["status"] == "sent"

    duplicate = deliver_webhook(api, body)
    assert duplicate.status_code == 200, duplicate.content[:400]
    assert jbody(duplicate) == {"ok": True, "duplicate": True, "changed": False}

    signed = webhook_body(
        unique_event_id(), "envelope.signed", contract["envelope_id"], iso(now() - timedelta(seconds=1))
    )
    response = deliver_webhook(api, signed)
    assert response.status_code == 200
    assert jbody(response)["changed"] is True
    assert refresh(api, legal, contract["id"])["status"] == "signed"


def test_w09_invalid_request_body(api, legal):
    contract = submitted(api, legal, "HT-W09-A")
    for raw in (b"not json", b"{}", b"[]"):
        response = deliver_webhook(api, raw)
        assert response.status_code == 400, (raw, response.content[:200])
        assert jbody(response) == {"error": "invalid_request"}
    bad_time = webhook_body(
        unique_event_id(), "envelope.signed", contract["envelope_id"], "2026-12-29T01:02:03"
    )
    response = deliver_webhook(api, bad_time)
    assert response.status_code == 400
    assert jbody(response) == {"error": "invalid_request"}
    short_id = webhook_body("abc", "envelope.signed", contract["envelope_id"], iso(now() - timedelta(seconds=5)))
    response = deliver_webhook(api, short_id)
    assert response.status_code == 400
    assert jbody(response) == {"error": "invalid_request"}
    assert refresh(api, legal, contract["id"])["status"] == "sent"

    valid = webhook_body(
        unique_event_id(), "envelope.signed", contract["envelope_id"], iso(now() - timedelta(seconds=5))
    )
    response = deliver_webhook(api, valid)
    assert response.status_code == 200
    assert jbody(response)["changed"] is True
    assert refresh(api, legal, contract["id"])["status"] == "signed"
