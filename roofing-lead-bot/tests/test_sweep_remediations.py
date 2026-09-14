import json
import os
import pytest
from app import app
import state_store
from security.sessions import create_session_token
from src.channels.telegram import TelegramAdapter
from state_store import record_optout, _get_conn


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_c01_and_h01_cross_tenant_privacy_isolation(client):
    """C-01 & H-01: Alice cannot read or delete Bob's lead privacy data."""
    conn = _get_conn()
    bob_tenant = "ct_bob_sweep_tenant"
    alice_tenant = "ct_alice_sweep_tenant"
    bob_phone = "+19995550122"

    with conn:
        conn.execute(
            """INSERT OR REPLACE INTO lead 
               (lead_id, tenant_id, vertical, lead_data, status, phone_e164)
               VALUES ('lead_bob_1', ?, 'roofing', ?, 'new', ?)""",
            (bob_tenant, json.dumps({"name": "Bob Target", "phone": bob_phone, "email": "bob@target.com"}), bob_phone)
        )

    from conftest import ensure_contractor
    ensure_contractor(alice_tenant)
    ensure_contractor(bob_tenant)
    alice_token = create_session_token({"contractor_id": alice_tenant, "email": "alice@test.com"})
    bob_token = create_session_token({"contractor_id": bob_tenant, "email": "bob@test.com"})

    # H-01: Alice attempts to read Bob's privacy record -> 404
    res_get = client.get(
        f"/api/privacy/{bob_phone}",
        headers={"Authorization": f"Bearer {alice_token}"}
    )
    assert res_get.status_code == 404

    # C-01: Alice attempts to delete Bob's privacy record -> 404
    res_del = client.delete(
        f"/api/privacy/{bob_phone}",
        headers={"Authorization": f"Bearer {alice_token}"}
    )
    assert res_del.status_code == 404

    # Verify Bob's lead data was NOT redacted
    lead_row = conn.execute("SELECT lead_data FROM lead WHERE lead_id = 'lead_bob_1'").fetchone()
    assert "[REDACTED]" not in lead_row[0]

    # Bob CAN read and delete his own lead
    res_bob_get = client.get(
        f"/api/privacy/{bob_phone}",
        headers={"Authorization": f"Bearer {bob_token}"}
    )
    assert res_bob_get.status_code == 200

    res_bob_del = client.delete(
        f"/api/privacy/{bob_phone}",
        headers={"Authorization": f"Bearer {bob_token}"}
    )
    assert res_bob_del.status_code == 200
    lead_row_after = conn.execute("SELECT lead_data FROM lead WHERE lead_id = 'lead_bob_1'").fetchone()
    assert "[REDACTED]" in lead_row_after[0]


def test_c02_billing_requires_auth(client):
    """C-02: Unauthenticated / query param only billing requests are refused."""
    res_no_auth = client.get("/api/billing")
    assert res_no_auth.status_code == 401

    res_param_only = client.get("/api/billing?contractor_id=ct_victim_123")
    assert res_param_only.status_code == 401


def test_h02_metrics_and_usage_tenant_scoped(client):
    """H-02: Metrics and usage endpoints require auth and are scoped to caller."""
    # Unauthenticated /api/metrics -> 401
    assert client.get("/api/metrics").status_code == 401

    from conftest import ensure_contractor
    ensure_contractor("tenant_metrics_test")
    token = create_session_token({"contractor_id": "tenant_metrics_test", "email": "m@test.com"})
    res = client.get("/api/metrics", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    assert "m1_leads_in" in res.get_json()

    res_usage = client.get("/api/usage", headers={"Authorization": f"Bearer {token}"})
    assert res_usage.status_code == 200
    assert "contractor_id" in res_usage.get_json()


def test_h03_and_l01_consent_validation_and_optout_refusal(client):
    """H-03 & L-01: Type confusion returns 400; opted-out number rejected."""
    # L-01: Non-string phone causes 400 (not unhandled 500)
    res_type = client.post("/api/consent", json={"checkbox": True, "phone": 12345})
    assert res_type.status_code == 400
    assert "string" in res_type.get_json().get("error", "").lower()

    # Opted-out number refusal.
    # 202-555-0199 is a valid NANP number (202 is a real area code, 555-01xx is
    # reserved for fiction). The previous value, +19995550199, is not valid —
    # area code 999 does not exist — and only passed because a repo-root
    # phonenumbers shim accepted any digit string.
    optout_phone = "+12025550199"
    record_optout("sms", optout_phone, evidence="STOP")

    res_optout = client.post("/api/consent", json={"checkbox": True, "phone": optout_phone})
    assert res_optout.status_code == 400
    assert "opted out" in res_optout.get_json().get("error", "").lower()


def test_h04_telegram_outbound_enforces_optout():
    """H-04: TelegramAdapter.send_text suppresses messages to opted-out chat IDs."""
    tg_chat = "9988776655"
    adapter = TelegramAdapter(bot_token="test:dummy_token")

    # Before optout, send succeeds (in test mode)
    res1 = adapter.send_text(tg_chat, "Hello there")
    assert res1.get("ok") is True

    # After optout, send is refused
    record_optout("telegram", tg_chat, evidence="/stop")
    res2 = adapter.send_text(tg_chat, "Hello after stop")
    assert res2.get("ok") is False
    assert res2.get("status") == "refused_optout"


def test_m02_m03_otp_security(client):
    """M-02 & M-03: OTP rejects email channel, sanitizes log injection characters."""
    from security.otp import request_otp, _otp_store

    # Reject email channel
    res_email = request_otp("test@example.com", channel="email")
    assert res_email["success"] is False
    assert "not supported" in res_email["error"].lower()

    # Log injection characters stripped from target key
    nasty_target = "+19995550188\n2026-09-03 - INJECTED LINE"
    res_inj = request_otp(nasty_target, channel="sms")
    assert res_inj["success"] is True
    assert "\n" not in list(_otp_store.keys())[-1]


def test_m03_twilio_email_webhook_requires_signature(client):
    """M-03: POST /webhooks/twilio-email rejects unauthenticated requests with 403."""
    res = client.post("/webhooks/twilio-email", json={"event": "spam"})
    assert res.status_code == 403


def test_m05_and_l04_contact_sanitization(client, monkeypatch):
    """M-05 & L-04: HTML tags in contact name/message are escaped; non-strings rejected."""
    # L-01: Non-string name returns 400
    res_int = client.post("/api/contact", json={"name": 12345, "company": "Co", "email": "c@test.com", "message": "Hi"})
    assert res_int.status_code == 400

    # M-05: Script tags are HTML-escaped
    payload = {
        "name": "<script>alert('xss')</script>John",
        "company": "Acme & Sons",
        "email": "john@acme.com",
        "message": "<b>Inquiry</b> with <img src=x onerror=alert(1)>"
    }
    res = client.post("/api/contact", json=payload)
    assert res.status_code == 200
    cid = res.get_json()["contact_id"]

    conn = _get_conn()
    row = conn.execute("SELECT name, message FROM contact_request WHERE contact_id = ?", (cid,)).fetchone()
    assert "<script>" not in row[0]
    assert "&lt;script&gt;" in row[0]
    assert "<img" not in row[1]
    assert "&lt;img" in row[1]


def test_l05_max_content_length_limit(client):
    """L-05: Enforce 2MB request body size limit."""
    oversized_data = "A" * (3 * 1024 * 1024)
    res = client.post("/api/contact", data=oversized_data, content_type="application/json")
    assert res.status_code == 413


def test_l06_register_blocks_disposable_emails(client):
    """L-06: Registration blocks known disposable email domains."""
    payload = {
        "email": "freebie@mailinator.com",
        "password": "Password123!",
        "business_name": "Free Trial Farm"
    }
    res = client.post("/api/auth/register", json=payload)
    assert res.status_code == 400
    assert "disposable" in res.get_json().get("error", "").lower()
