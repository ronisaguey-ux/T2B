import pytest
import os
import json
import state_store
from app import app
from config import Settings, settings
from monitor import redact
from free_tier import TrialManager
from security.otp import request_otp, _otp_store


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_twilio_webhook_secrets_fail_closed(client, monkeypatch):
    """B3-C01: Missing auth_token without ALLOW_MOCK_WEBHOOKS=1 returns 403."""
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "0")
    monkeypatch.setattr(settings, "twilio_auth_token", "placeholder")
    res = client.post("/webhooks/twilio-sms", data={"From": "+19545550001", "Body": "Hello"})
    assert res.status_code == 403


def test_telegram_webhook_secrets_fail_closed(client, monkeypatch):
    """B3-C01: Missing webhook secret without ALLOW_MOCK_WEBHOOKS=1 returns 403."""
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "0")
    monkeypatch.setattr(settings, "telegram_webhook_secret", "placeholder")
    res = client.post("/webhooks/telegram", json={"message": {"chat": {"id": 12345}, "text": "Hello"}})
    assert res.status_code == 403


def test_telegram_lead_token_exact_match(client, monkeypatch):
    """B3-C03: /start % matches nothing; valid token converts; malformed token rejected without DB error."""
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")
    conn = state_store._get_conn()
    test_token = state_store.mint_lead_token()
    lead_id = "lead_token_test_1"
    
    conn.execute(
        "INSERT OR REPLACE INTO lead (lead_id, tenant_id, status, lead_token) VALUES (?, 'tenant_sec_1', 'new', ?)",
        (lead_id, test_token)
    )
    conn.commit()

    try:
        # 1. /start % (wildcard injection attempt)
        res_wildcard = client.post("/webhooks/telegram", json={
            "message": {"chat": {"id": "tg_chat_hack"}, "text": "/start %"}
        })
        assert res_wildcard.status_code == 404

        # 2. Malformed token (invalid characters / too short)
        res_malformed = client.post("/webhooks/telegram", json={
            "message": {"chat": {"id": "tg_chat_hack"}, "text": "/start !@#$%^&*()"}
        })
        assert res_malformed.status_code == 404

        # 3. Valid token converts
        res_valid = client.post("/webhooks/telegram", json={
            "message": {"chat": {"id": "tg_chat_valid_88"}, "text": f"/start {test_token}"}
        })
        assert res_valid.status_code == 200
        assert res_valid.get_json().get("converted") is True

    finally:
        conn.execute("DELETE FROM lead WHERE lead_id = ?", (lead_id,))
        conn.commit()


def test_production_session_secret_fail_fast():
    """B3-H01: In production, missing session_secret raises RuntimeError."""
    with pytest.raises(RuntimeError) as excinfo:
        Settings(
            ENVIRONMENT="production",
            SESSION_SECRET="",
            CSRF_SECRET="valid-csrf-secret",
            DEEPSEEK_API_KEY="valid-key",
            TWILIO_AUTH_TOKEN="valid-token",
            STRIPE_WEBHOOK_SECRET="valid-secret",
            STRIPE_SECRET_KEY="valid-secret",
        )
    assert "missing token configuration" in str(excinfo.value)


def test_tenant_scoping_no_default_leak(client):
    """B3-H02: Leads for tenant A return zero rows from tenant B and zero from unowned 'default'."""
    conn = state_store._get_conn()
    conn.execute("INSERT OR REPLACE INTO lead (lead_id, tenant_id, contractor_id, status) VALUES ('lead_tenant_b', 'tenant_B', 'tenant_B', 'new')")
    conn.execute("INSERT OR REPLACE INTO lead (lead_id, tenant_id, contractor_id, status) VALUES ('lead_tenant_def', 'default', 'default', 'new')")
    conn.execute("INSERT OR REPLACE INTO contractor_account (contractor_id, email) VALUES ('tenant_A', 'ta@test.com')")
    conn.commit()

    from security.sessions import create_session_token
    token_a = create_session_token({"contractor_id": "tenant_A", "tenant_id": "tenant_A"})
    client.set_cookie("t2b_session", token_a)

    try:
        res = client.get("/api/leads")
        assert res.status_code == 200
        leads = res.get_json()["leads"]
        lead_ids = [l["lead_id"] for l in leads]
        assert "lead_tenant_b" not in lead_ids
        assert "lead_tenant_def" not in lead_ids
    finally:
        conn.execute("DELETE FROM lead WHERE lead_id IN ('lead_tenant_b', 'lead_tenant_def')")
        conn.execute("DELETE FROM contractor_account WHERE contractor_id = 'tenant_A'")
        conn.commit()


def test_rate_limiting_registration(client):
    """B3-H04: 4th registration from same IP in an hour returns 429."""
    for i in range(3):
        res = client.post("/auth/register", json={
            "email": f"reg_{i}_{os.urandom(4).hex()}@test.com",
            "password": "StrongPassword123!"
        }, environ_overrides={"REMOTE_ADDR": "198.51.100.10"})
        assert res.status_code == 201

    res_4th = client.post("/auth/register", json={
        "email": "reg_blocked@test.com",
        "password": "StrongPassword123!"
    }, environ_overrides={"REMOTE_ADDR": "198.51.100.10"})
    assert res_4th.status_code == 429
    assert "Retry-After" in res_4th.headers


def test_verify_otp_issues_session_cookie(client):
    """B3-M02: verify-otp sets t2b_session cookie and returns contractor object."""
    phone = "+19545557766"
    request_otp(phone, channel="sms")
    
    # Retrieve OTP code from store
    target_key = phone.strip().lower()
    # Find code by trying or hash inspection
    import hashlib
    found_code = None
    for c in range(1000000):
        code_str = f"{c:06d}"
        if hashlib.sha256(code_str.encode()).hexdigest() == _otp_store[target_key]["hash"]:
            found_code = code_str
            break

    assert found_code is not None
    res = client.post("/auth/verify-otp", json={"target": phone, "code": found_code})
    assert res.status_code == 200
    data = res.get_json()
    assert "contractor" in data
    assert data["contractor"]["phone"] == phone

    # Check cookies
    cookie_headers = res.headers.getlist("Set-Cookie")
    assert any("t2b_session" in c for c in cookie_headers)


def test_logger_redaction():
    """B3-M06: monitor.redact masks middle digits of phone and email names."""
    assert redact("+19545551234") == "+195••••34"
    assert redact("david.miller@roofing.com") == "d•••r@roofing.com"
    assert redact("ab@c.com") == "•••@c.com"
    assert redact("") == ""
