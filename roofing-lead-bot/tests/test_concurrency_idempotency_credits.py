import pytest
import json
import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock

import state_store
from state_store import _get_conn, check_and_record_event
from app import app
from config import settings
from subscriptions import SubscriptionManager
from security.sessions import create_session_token
from security.csrf import issue_csrf_token


def test_twilio_idempotency_sha256_deterministic(client, monkeypatch):
    """Verify Twilio SMS fallback idempotency uses deterministic sha256 hash."""
    monkeypatch.setattr(settings, "twilio_auth_token", "placeholder_test_token")
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")
    from_phone = "+19545558888"
    body = "Deterministic idempotency test message"
    expected_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
    expected_msg_id = f"sms_{from_phone}_{expected_hash}"

    # First delivery without message_sid
    res1 = client.post("/webhooks/twilio-sms", data={"From": from_phone, "Body": body})
    assert res1.status_code == 200
    data1 = res1.get_json()
    assert data1.get("status") in ("accepted", "ok")

    # Verify event was recorded with sha256 msg_id
    conn = _get_conn()
    row = conn.execute("SELECT event_id FROM processed_events WHERE event_id = ?", (expected_msg_id,)).fetchone()
    assert row is not None
    assert row[0] == expected_msg_id

    # Second delivery with identical phone and body: must be detected as duplicate
    res2 = client.post("/webhooks/twilio-sms", data={"From": from_phone, "Body": body})
    assert res2.status_code == 200
    data2 = res2.get_json()
    assert data2.get("status") == "duplicate"


def test_telegram_idempotency_sha256_deterministic(client, monkeypatch):
    """Verify Telegram webhook fallback idempotency uses deterministic sha256 hash."""
    monkeypatch.setattr(settings, "telegram_webhook_secret", "placeholder_secret")
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")
    chat_id = 99887766
    text = "Deterministic telegram test message"
    expected_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    expected_msg_id = f"tg_{chat_id}_{expected_hash}"

    payload = {
        "update_id": 12345,
        "message": {
            "chat": {"id": chat_id},
            "text": text,
            # omits message_id to trigger hash fallback
        }
    }

    # First delivery
    res1 = client.post("/webhooks/telegram", json=payload)
    assert res1.status_code == 200
    data1 = res1.get_json()
    assert data1.get("status") in ("accepted", "ok", "ignored")

    # Verify event was recorded with sha256 msg_id
    conn = _get_conn()
    row = conn.execute("SELECT event_id FROM processed_events WHERE event_id = ?", (expected_msg_id,)).fetchone()
    assert row is not None
    assert row[0] == expected_msg_id

    # Second delivery: must be detected as duplicate
    res2 = client.post("/webhooks/telegram", json=payload)
    assert res2.status_code == 200
    data2 = res2.get_json()
    assert data2.get("status") == "duplicate"


def test_check_and_record_event_fails_closed():
    """Verify check_and_record_event raises on DB error (fail-closed) and rejects empty id."""
    # 1. Empty event_id should fail closed (return False)
    assert check_and_record_event("", "test") is False
    assert check_and_record_event(None, "test") is False

    # 2. Normal recording
    evt_id = "test_fail_closed_001"
    assert check_and_record_event(evt_id, "test") is True
    # Duplicate returns False
    assert check_and_record_event(evt_id, "test") is False

    # 3. Database error raises rather than returning True (fail-closed)
    broken_conn = MagicMock()
    broken_conn.execute.side_effect = sqlite3.OperationalError("database is locked")
    with pytest.raises(sqlite3.OperationalError):
        check_and_record_event("test_fail_closed_002", "test", conn=broken_conn)


def test_concurrent_lead_unlock_prevents_double_spend():
    """Verify concurrent lead unlock requests for the same lead only deduct credits once."""
    contractor_id = "test_contractor_concurrency"
    conn = _get_conn()
    with conn:
        conn.execute(
            """INSERT OR REPLACE INTO contractor_account 
               (contractor_id, email, password_hash, phone, business_name, credit_balance)
               VALUES (?, ?, 'hash', '+13055554321', 'Concurrency Test Co', 1)""",
            (contractor_id, "concurrency@t2b.com")
        )
        conn.execute(
            """INSERT OR REPLACE INTO lead 
               (lead_id, tenant_id, vertical, lead_data, quality_score, status, price_tier, is_unlocked)
               VALUES (?, ?, 'roofing', ?, 0.90, 'qualified', 'premium', 0)""",
            ("locked_concurrent_001", contractor_id, json.dumps({
                "company": "Atlas Towers", "contact": "Sam Concurrency",
                "phone": "+19545559999", "email": "sam@atlas.org", "service": "Roof inspection"
            }))
        )

    token = create_session_token({"contractor_id": contractor_id, "tenant_id": contractor_id})
    csrf_token = issue_csrf_token()

    def attempt_unlock():
        with app.test_client() as local_client:
            local_client.set_cookie("t2b_session", token)
            local_client.set_cookie("t2b_csrf", csrf_token)
            local_client.environ_base["HTTP_X_CSRF_TOKEN"] = csrf_token
            return local_client.post("/api/leads/locked_concurrent_001/unlock")

    # Run 8 concurrent unlock attempts
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(attempt_unlock) for _ in range(8)]
        results = [f.result() for f in futures]

    # Verify outcomes
    success_count = 0
    already_unlocked_count = 0
    for r in results:
        data = r.get_json() or {}
        if r.status_code == 200 and data.get("success") is True:
            success_count += 1
        elif r.status_code == 200 and "already unlocked" in data.get("message", "").lower():
            already_unlocked_count += 1

    # Exactly 1 request successfully performed the unlock
    assert success_count == 1
    assert success_count + already_unlocked_count == 8

    # Verify final balance is exactly 0 (started at 1, deducted 1)
    fresh_conn = _get_conn()
    final_balance = fresh_conn.execute(
        "SELECT credit_balance FROM contractor_account WHERE contractor_id = ?",
        (contractor_id,)
    ).fetchone()[0]
    assert final_balance == 0

    # Verify lead is unlocked
    lead_status = fresh_conn.execute(
        "SELECT is_unlocked, status FROM lead WHERE lead_id = 'locked_concurrent_001'"
    ).fetchone()
    assert lead_status[0] == 1
    assert lead_status[1] == "unlocked"


def test_concurrent_subscription_credit_spend_prevents_overdraw():
    """Verify concurrent record_credit_spend calls cannot overdraw credit balance."""
    tenant_id = "test_sub_concurrency_tenant"
    conn = _get_conn()
    with conn:
        conn.execute(
            """INSERT OR REPLACE INTO contractor_account 
               (contractor_id, email, password_hash, phone, business_name, credit_balance)
               VALUES (?, ?, 'hash', '+13055554322', 'Sub Concurrency Co', 3)""",
            (tenant_id, "subconcurrency@t2b.com")
        )
        conn.execute(
            """INSERT OR REPLACE INTO subscription
               (subscription_id, tenant_id, tier, status, monthly_used)
               VALUES ('sub_test_conc', ?, 'starter', 'active', 0)""",
            (tenant_id,)
        )

    # Attempt to spend 1 credit 8 times concurrently (starting balance is 3)
    def spend():
        return SubscriptionManager.record_credit_spend(tenant_id, 1, reason="concurrent_test")

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(spend) for _ in range(8)]
        results = [f.result() for f in futures]

    # Exactly 3 must succeed, 5 must fail
    assert results.count(True) == 3
    assert results.count(False) == 5

    # Balance must be exactly 0, never negative
    fresh_conn = _get_conn()
    balance = fresh_conn.execute(
        "SELECT credit_balance FROM contractor_account WHERE contractor_id = ?",
        (tenant_id,)
    ).fetchone()[0]
    assert balance == 0
