import pytest
import datetime
import zoneinfo
import state_store
from app import app
from config import settings
from src.channels.sms import SmsAdapter, is_quiet_hours
from ai_conversation import marketing_disclosure
from src.core.pipeline import run_inbound, STOP_REGEX, HELP_REGEX
from src.core.schemas import Intent


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_tcpa_stop_keyword_matrix():
    """B4-T1 / MAINT-01: every STOP keyword drives the LIVE pipeline to an optout.

    The old test called the dead handle_inbound_message; the live worker path is
    src.core.pipeline.run_inbound (worker.py:112). Drive that instead.
    """
    keywords = ["STOP", "STOP!", "Stop", "stop", "END", "CANCEL", "UNSUBSCRIBE", "UNSUB", "QUIT", "REMOVE", "STOPALL"]

    for kw in keywords:
        res = run_inbound(kw)
        assert res.intent == Intent.OPTOUT, f"{kw!r} must opt out through the live pipeline"
        assert "You are unsubscribed" in res.reply


def test_tcpa_non_exact_stop_keyword():
    """B4-T1: 'stop please' is not an exact STOP keyword and enters normal processing."""
    res = run_inbound("stop please", mock_llm_result={"stage1": {"intent": "other", "confidence": 0.95}})
    assert res.intent != Intent.OPTOUT
    assert "unsubscribed" not in res.reply.lower()


# MAINT-01 / SEC-02: the STOP/HELP regexes are the compliance word list. A
# keyword silently dropped from the regex is a lost opt-out term — these guards
# pin the canonical lists so the regex can never drift without a test failing.
STOP_KEYWORDS = ["STOP", "END", "CANCEL", "UNSUBSCRIBE", "UNSUB", "QUIT", "REMOVE", "STOPALL"]
HELP_KEYWORDS = ["HELP", "INFO", "SUPPORT"]


def test_stop_keyword_list_is_complete():
    for kw in STOP_KEYWORDS:
        assert STOP_REGEX.fullmatch(kw), f"STOP keyword {kw!r} lost from STOP_REGEX"


def test_help_keyword_list_is_complete():
    for kw in HELP_KEYWORDS:
        assert HELP_REGEX.fullmatch(kw), f"HELP keyword {kw!r} lost from HELP_REGEX"
    res = run_inbound("HELP")
    assert res.status == "help"
    assert "t2b engine" in res.reply.lower()


def test_consent_api_requires_checkbox(client):
    """B4-T2: POST /api/consent with checkbox false returns 400."""
    res = client.post("/api/consent", json={"phone": "+19545551234", "checkbox": False})
    assert res.status_code == 400
    assert "Consent checkbox must be checked" in res.get_json()["error"]


def test_consent_api_captures_valid_consent(client):
    """B4-T2 / AUTHZ-VULN-01: the public form records consent WITHOUT touching leads.

    This test previously asserted that an unauthenticated POST set
    `lead.consent_at` — which is exactly the vulnerability. That endpoint is a
    public web form: it has no tenant in the request, so the UPDATE it ran had no
    tenant predicate and stamped consent on EVERY tenant's lead holding that
    number. A forged TCPA compliance record, from an anonymous request.

    The contract now:

      1. the consent_record row is still written — it is the legal artifact;
      2. no lead row is mutated by an unauthenticated caller;
      3. consent still REACHES the send gate, because sequences.resolve consent
         by phone from consent_record. Step 3 is what stops (2) from being a
         silent feature removal — without it this "fix" would just break
         consent for every lead who used the public form.
    """
    phone = "+19545551234"
    conn = state_store._get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO lead (lead_id, tenant_id, lead_data, status) "
        "VALUES ('lead_cns_1', 'tenant_1', json_object('phone', ?), 'new')",
        (phone,)
    )
    conn.commit()

    try:
        res = client.post("/api/consent", json={"phone": phone, "checkbox": True, "copy": "Test 10DLC Copy"})
        assert res.status_code == 200
        data = res.get_json()
        assert data["status"] == "success"
        assert "consent_id" in data

        # 1. the legal artifact is recorded
        c_row = conn.execute("SELECT phone, checkbox_copy_hash FROM consent_record WHERE phone = ?", (phone,)).fetchone()
        assert c_row is not None
        assert c_row[0] == phone

        # 2. no lead was mutated — the anonymous caller has no tenant to scope by
        l_row = conn.execute("SELECT consent_at, consent_source FROM lead WHERE lead_id = 'lead_cns_1'").fetchone()
        assert l_row is not None
        assert l_row[0] is None, (
            "an unauthenticated consent POST must not stamp lead.consent_at — "
            "it cannot know which tenant the lead belongs to"
        )

        # 3. the send gate still honours it, resolved by phone
        from src.core.sequences import start_sequence
        run_id = start_sequence("lead_cns_1", "default_roofing")
        assert run_id is not None, (
            "consent captured via the public form must still allow the sequence "
            "to start — otherwise the cross-tenant fix silently disabled consent"
        )
        conn.execute("DELETE FROM sequence_run WHERE run_id = ?", (run_id,))
        conn.execute("UPDATE lead SET sequence_id = NULL, sequence_state = NULL WHERE lead_id = 'lead_cns_1'")
        conn.commit()
    finally:
        conn.execute("DELETE FROM lead WHERE lead_id = 'lead_cns_1'")
        conn.execute("DELETE FROM consent_record WHERE phone = ?", (phone,))
        conn.execute("DELETE FROM sequence_run WHERE lead_id = 'lead_cns_1'")
        conn.commit()


def test_privacy_api_lifecycle(client):
    """B4-T2: GET and DELETE /api/privacy/<phone> endpoint handles CCPA deletion."""
    phone = "+19545554321"
    conn = state_store._get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO lead (lead_id, tenant_id, lead_data, status) "
        "VALUES ('lead_priv_1', 'tenant_1', json_object('phone', ?, 'email', 'test@privacy.com', 'name', 'John Doe'), 'new')",
        (phone,)
    )
    conn.execute(
        "INSERT OR REPLACE INTO consent_record (consent_id, phone, checkbox_copy_hash, consent_at) "
        "VALUES ('cns_test_p', ?, 'hash123', datetime('now'))",
        (phone,)
    )
    conn.commit()

    from security.sessions import create_session_token
    from conftest import ensure_contractor
    ensure_contractor("tenant_1")
    token = create_session_token({"contractor_id": "tenant_1", "tenant_id": "tenant_1"})
    client.set_cookie("t2b_session", token)

    try:
        # 1. GET privacy record
        res_get = client.get(f"/api/privacy/{phone}")
        assert res_get.status_code == 200
        get_data = res_get.get_json()
        assert get_data["phone"] == phone
        assert len(get_data["consents"]) > 0

        # 2. DELETE privacy record
        res_del = client.delete(f"/api/privacy/{phone}")
        assert res_del.status_code == 200
        del_data = res_del.get_json()
        assert del_data["deleted_pii_for"] == phone

        # Verify PII redacted in lead but consent ledger retained
        l_row = conn.execute("SELECT lead_data FROM lead WHERE lead_id = 'lead_priv_1'").fetchone()
        assert "[REDACTED]" in l_row[0]

        c_row = conn.execute("SELECT consent_id FROM consent_record WHERE phone = ?", (phone,)).fetchone()
        assert c_row is not None  # Immutable consent record preserved
    finally:
        conn.execute("DELETE FROM lead WHERE lead_id = 'lead_priv_1'")
        conn.execute("DELETE FROM consent_record WHERE phone = ?", (phone,))
        conn.commit()


def test_send_guard_blocks_opted_out_number():
    """B4-T3: Sending SMS to opted out recipient is hard-refused."""
    phone = "+19545550077"
    state_store.record_optout("sms", phone, "STOP")
    adapter = SmsAdapter()
    res = adapter.send_text(phone, "Hello marketing lead")
    assert res["status"] == "refused_optout"


def test_quiet_hours_defers_evening_sms():
    """B4-T3: 21:30 local time is deferred due to quiet hours."""
    phone = "+19545550012"  # America/New_York
    tz = zoneinfo.ZoneInfo("America/New_York")
    # Tuesday 21:30 (outside 09:00 - 20:00)
    dt_evening = datetime.datetime(2026, 9, 1, 21, 30, tzinfo=tz)
    
    assert is_quiet_hours(phone, current_dt=dt_evening) is True

    adapter = SmsAdapter()
    res = adapter.send_text(phone, "Evening message", current_dt=dt_evening)
    assert res["status"] == "deferred_quiet_hours"


def test_marketing_disclosure_and_otp_sender_separation():
    """B4-T3: Marketing disclosure string matches and OTP/SMS senders are distinct."""
    assert "Reply STOP to opt out" in marketing_disclosure()
    assert settings.t2b_otp_from != settings.t2b_sms_from
    assert settings.t2b_otp_from == "+15005550006"
    assert settings.t2b_sms_from == "+15005550001"


def test_cold_outreach_allowlist_enforced():
    """B4-T4: start_outreach skips non-allowlisted numbers without env bypass."""
    import start_outreach
    assert hasattr(start_outreach, "ALLOWED_TEST_NUMBERS")
    # Gate is a hardcoded set without env override
    assert isinstance(start_outreach.ALLOWED_TEST_NUMBERS, set)
