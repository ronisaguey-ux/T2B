import pytest
import time
import json
import sqlite3
from state_store import _get_conn, save_user_state
from worker import enqueue_inbound_turn, drain_queue, stop_worker
from src.core.sequences import start_sequence, handle_lead_reply, execute_sequence_step, SEQUENCE_STEPS
from src.core.scheduler import tick_sequences
from src.core.pipeline import run_inbound
from src.core.schemas import LeadExtraction, ExtractionSlot
from lead_enrichment import enrich_emails
from security.sessions import create_session_token


@pytest.fixture(autouse=True)
def clean_db():
    stop_worker()
    conn = _get_conn()
    with conn:
        conn.execute("DELETE FROM sequence_event")
        conn.execute("DELETE FROM sequence_run")
        conn.execute("DELETE FROM outbound_messages")
    yield


def test_three_layer_ack_and_merge_on_retry(monkeypatch):
    """B7-T1: ACK enqueued on inbound; 2nd message before drain merges into single turn."""
    delivered = []
    class FakeAdapter:
        def send_text(self, to, body):
            delivered.append((to, body))
            return {"sid": "SM_test_ack"}

    import worker
    monkeypatch.setattr(worker, "get_channel", lambda ch: FakeAdapter())

    phone = "+19545559901"
    # First message: triggers Layer 2 template ACK immediately
    t1 = enqueue_inbound_turn("sms", phone, "First message: need roof repair")
    assert len(delivered) == 1
    assert "Got it!" in delivered[0][1]

    # Second message before drain: merges into first turn
    t2 = enqueue_inbound_turn("sms", phone, "Second message: it is 3000 sqft")
    assert t1 == t2  # Same turn ID reused

    conn = _get_conn()
    row = conn.execute("SELECT incoming_msg FROM outbound_messages WHERE turn_id = ?", (t1,)).fetchone()
    assert "First message" in row[0]
    assert "Second message" in row[0]


def test_consent_gated_sequence_start():
    """B7-T2: Sequence start is strictly consent-gated (fails if consent_at is null)."""
    conn = _get_conn()
    lead_no_consent = "lead_no_consent_123"
    lead_with_consent = "lead_with_consent_123"

    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO lead (lead_id, tenant_id, vertical, lead_data, status) "
            "VALUES (?, 'tenant_1', 'roofing', '{\"phone\": \"+19545559902\"}', 'new')",
            (lead_no_consent,)
        )
        conn.execute(
            "INSERT OR REPLACE INTO lead (lead_id, tenant_id, vertical, lead_data, status, consent_at) "
            "VALUES (?, 'tenant_1', 'roofing', '{\"phone\": \"+19545559903\"}', 'new', datetime('now'))",
            (lead_with_consent,)
        )

    # Lead without consent -> rejected
    run1 = start_sequence(lead_no_consent)
    assert run1 is None

    # Lead with consent -> active sequence started
    run2 = start_sequence(lead_with_consent)
    assert run2 is not None
    assert run2.startswith("seq_")


def test_stop_on_reply_pauses_sequence():
    """B7-T2: Any human reply at any step pauses the active sequence."""
    conn = _get_conn()
    lead_id = "lead_reply_test_123"
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO lead (lead_id, tenant_id, vertical, lead_data, status, consent_at) "
            "VALUES (?, 'tenant_1', 'roofing', '{\"phone\": \"+19545559904\"}', 'new', datetime('now'))",
            (lead_id,)
        )

    run_id = start_sequence(lead_id)
    assert run_id is not None

    # Simulate inbound reply
    handle_lead_reply(lead_id, "We are not ready right now")

    row = conn.execute("SELECT status FROM sequence_run WHERE run_id = ?", (run_id,)).fetchone()
    assert row[0] == "paused"


def test_crash_safety_no_double_send(monkeypatch):
    """B7-T2: sequence_event UNIQUE(run_id, step) constraint prevents double sends."""
    delivered = []
    class FakeAdapter:
        def send_text(self, to, body):
            delivered.append((to, body))
            return {"sid": "SM_seq_test"}

    import src.core.sequences as seq_mod
    monkeypatch.setattr(seq_mod, "get_channel", lambda ch: FakeAdapter())
    monkeypatch.setattr(seq_mod, "is_quiet_hours", lambda phone: False)

    conn = _get_conn()
    lead_id = "lead_crash_safe_123"
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO lead (lead_id, tenant_id, vertical, lead_data, status, consent_at) "
            "VALUES (?, 'tenant_1', 'roofing', '{\"phone\": \"+19545559905\"}', 'new', datetime('now'))",
            (lead_id,)
        )

    run_id = start_sequence(lead_id)
    # First execution succeeds
    ok1 = execute_sequence_step(run_id, "S1")
    assert ok1 is True
    assert len(delivered) == 1

    # Second execution is rejected by unique constraint
    ok2 = execute_sequence_step(run_id, "S1")
    assert ok2 is False
    assert len(delivered) == 1  # No duplicate send!


def test_quiet_hours_defers_sequence_step(monkeypatch):
    """B7-T2: Step is deferred when quiet hours are active for recipient."""
    import src.core.sequences as seq_mod
    monkeypatch.setattr(seq_mod, "is_quiet_hours", lambda phone: True)

    conn = _get_conn()
    lead_id = "lead_quiet_hours_123"
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO lead (lead_id, tenant_id, vertical, lead_data, status, consent_at) "
            "VALUES (?, 'tenant_1', 'roofing', '{\"phone\": \"+19545559906\"}', 'new', datetime('now'))",
            (lead_id,)
        )

    run_id = start_sequence(lead_id)
    ok = execute_sequence_step(run_id, "S1")
    assert ok is False  # Deferred


def test_returning_lead_gets_carry_forward_slots():
    """B7-T3: Returning lead carries forward previously extracted slots."""
    lead_state = {
        "is_returning": True,
        "extraction": {
            "sqft": {"value": 2800, "confidence": 0.95, "evidence": "2800 sqft"},
            "membrane_type": {"value": "TPO", "confidence": 0.95, "evidence": "TPO"}
        }
    }

    # Turn only mentions a leak
    mock_llm = {
        "stage1": {"intent": "leak", "confidence": 0.95, "injected_content": False},
        "stage2": {
            "leak_now": {"value": True, "confidence": 0.95, "evidence": "leak"}
        }
    }

    res = run_inbound("There is a new leak in the roof", lead_state=lead_state, mock_llm_result=mock_llm)
    assert res.extraction.leak_now.value in (True, "true")
    # Carried forward from prior turn
    assert res.extraction.sqft.value == 2800
    assert res.extraction.membrane_type.value == "TPO"
    assert lead_state["returning_turn_count"] >= 1


def test_recycled_number_suppression():
    """B7-T3: Number marked unqualified twice in 180 days is suppressed."""
    lead_state = {"disqualified_count": 2}
    res = run_inbound("Hello I need some information", lead_state=lead_state)
    assert res.status == "suppressed_recycled"
    assert res.reply == ""  # No outreach


def test_enrichment_gate_score_threshold(monkeypatch):
    """B7-T4: Enrichment executes only when score >= 45."""
    leads = [
        {"first_name": "Low", "last_name": "Score", "company_domain": "low.com", "score": 30},
        {"first_name": "High", "last_name": "Score", "company_domain": "high.com", "score": 52}
    ]

    import lead_enrichment
    from circuit_breaker import CircuitState
    lead_enrichment.findymail_breaker.state = CircuitState.CLOSED
    lead_enrichment.findymail_breaker.failure_count = 0

    class FakeResp:
        status_code = 200
        def json(self):
            return {"email": "found@high.com"}
        def raise_for_status(self):
            pass

    calls = []
    def fake_get(url, params=None, timeout=None, headers=None):
        calls.append(params)
        return FakeResp()

    monkeypatch.setattr(lead_enrichment.requests, "get", fake_get)
    monkeypatch.setattr(lead_enrichment, "_enrich_cache", {})

    enriched = enrich_emails(leads, max_workers=1)
    # Score 30 must be skipped
    assert enriched[0]["enrichment_status"] == "skipped_low_score"
    # Score 52 must be called
    assert any(c and c.get("domain") == "high.com" for c in calls)


def test_api_steps_funnel_endpoint(monkeypatch):
    """B7-T4: /api/steps returns funnel counts."""
    from app import app
    app.config["TESTING"] = True

    from conftest import ensure_contractor
    ensure_contractor("test_contractor_1")
    token = create_session_token({"contractor_id": "test_contractor_1", "email": "test@t2b.local"})

    with app.test_client() as c:
        res = c.get("/api/steps", headers={"Authorization": f"Bearer {token}"})
        assert res.status_code == 200
        data = res.get_json()
        assert "steps" in data
        assert "S0" in data["steps"]
        assert "funnel" in data
        assert len(data["funnel"]) == 7



def test_sequence_send_is_budget_gated(monkeypatch):
    """LENS-1 fix: the sequence scheduler is an outbound-spend path with no HTTP
    request in front of it, so the per-request limiter and the webhook budget
    checks never run. Without a gate here, a sequence is an unbounded Twilio bill.

    Asserts: (a) over MAX_DAILY_SMS the send is refused and nothing is dispatched;
    (b) the refusal leaves no permanent hole — the step is retryable after the
    budget frees up (the crash-safe marker is rolled back).
    """
    from free_tier import TenantBudgetManager
    from state_store import _get_conn, get_user_state, save_user_state
    from datetime import datetime

    tenant = "tenant_seq_budget"
    lead_id = "lead_seq_budget_1"
    phone = "+19545559977"

    conn = _get_conn()
    with conn:
        conn.execute("DELETE FROM sequence_event")
        conn.execute("DELETE FROM sequence_run")
        conn.execute(
            "INSERT OR REPLACE INTO lead (lead_id, tenant_id, vertical, lead_data, status, consent_at, phone_e164) "
            "VALUES (?, ?, 'roofing', ?, 'new', datetime('now'), ?)",
            (lead_id, tenant, '{"phone": "%s"}' % phone, phone),
        )

    run_id = start_sequence(lead_id)
    assert run_id is not None

    sent = []

    class FakeAdapter:
        def send_text(self, to, body):
            sent.append((to, body))
            return {"sid": "SM_test_budget"}

    import src.core.sequences as seq_mod
    monkeypatch.setattr(seq_mod, "get_channel", lambda ch: FakeAdapter())
    # Quiet hours are a different gate. Without this stub the second half of the test
    # only passes during the local send window, so it fails all evening for a reason
    # that has nothing to do with the budget.
    monkeypatch.setattr(seq_mod, "is_quiet_hours", lambda phone: False)

    # Exhaust the tenant's SMS budget for today.
    today = datetime.now().strftime("%Y-%m-%d")
    save_user_state("budget:" + tenant, {today: {"sms_sends": TenantBudgetManager.MAX_DAILY_SMS}})

    before = len(sent)
    ok = execute_sequence_step(run_id, "S0")
    assert ok is False, "a send over MAX_DAILY_SMS must be refused"
    assert len(sent) == before, "nothing may be dispatched when the budget refuses"

    # The refusal must NOT have left a status='sent' marker that blocks retry.
    row = conn.execute(
        "SELECT COUNT(*) FROM sequence_event WHERE run_id = ?", (run_id,)
    ).fetchone()
    assert row[0] == 0, "a refused step must roll back its crash-safe marker so it can retry"

    # Free the budget: the SAME step must now go through.
    save_user_state("budget:" + tenant, {today: {"sms_sends": 0}})
    ok2 = execute_sequence_step(run_id, "S0")
    assert ok2 is True, "with budget available the step must dispatch"
    assert len(sent) == before + 1
