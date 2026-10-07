import pytest
import time
import json
import sqlite3
import state_store
from app import app
from config import settings
from worker import enqueue_inbound_turn, drain_queue, process_one_turn, FALLBACK_REPLY
from circuit_breaker import deepseek_breaker, CircuitState


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_webhook_fast_ack_without_llm(client, monkeypatch):
    """B5-T1: Webhook enqueues turn and returns accepted in <250ms without invoking LLM."""
    monkeypatch.setattr(settings, "twilio_auth_token", "placeholder_token")
    llm_called = False

    def fake_llm(*args, **kwargs):
        nonlocal llm_called
        llm_called = True
        return {"response": "test reply", "intent": "question"}

    import ai_conversation
    monkeypatch.setattr(ai_conversation, "generate_response_sync", fake_llm)

    t0 = time.perf_counter()
    res = client.post(
        "/webhooks/twilio-sms",
        data={"From": "+19545558822", "Body": "Need a fast roofing estimate"}
    )
    t1 = time.perf_counter()

    elapsed_ms = (t1 - t0) * 1000
    assert elapsed_ms < 250
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "accepted"
    assert "turn_id" in data
    assert llm_called is False  # LLM NOT invoked on hot ack path


def test_worker_drains_queue_and_delivers_once(monkeypatch):
    """B5-T1: Worker drains queued turn, invokes generation, and delivers once."""
    phone = "+19545558833"
    turn_id = enqueue_inbound_turn("sms", phone, "Hello test roofing")

    delivered = []
    class FakeAdapter:
        def send_text(self, to, body):
            delivered.append((to, body))
            return {"sid": "SM_worker_ok"}

    import worker
    monkeypatch.setattr(worker, "get_channel", lambda ch: FakeAdapter())

    import ai_conversation
    monkeypatch.setattr(ai_conversation, "generate_response_sync", lambda *args, **kwargs: {"response": "worker reply", "intent": "question"})

    count = drain_queue(limit=10)
    assert count >= 1
    assert any(d[0] == phone for d in delivered)

    # Calling drain again should process 0 additional messages for this turn
    count2 = drain_queue(limit=10)
    assert count2 == 0


def test_crash_recovery_requeues_stale_turn():
    """B5-T1: Stuck processing rows (>300s) are safely requeued for drain."""
    conn = state_store._get_conn()
    stale_ts = time.time() - 400.0  # 400 seconds ago (>300s)
    turn_id = f"turn_stale_{int(time.time())}"

    with conn:
        conn.execute(
            "INSERT INTO outbound_messages (turn_id, channel, user_number, incoming_msg, status, started_at, worker_pid) "
            "VALUES (?, 'sms', '+19545558844', 'Recover me', 'processing', ?, 99999)",
            (turn_id, stale_ts)
        )

    from worker import drain_queue
    stale_check = conn.execute("SELECT status FROM outbound_messages WHERE turn_id = ?", (turn_id,)).fetchone()
    assert stale_check[0] == "processing"

    drain_queue(limit=5)
    row = conn.execute("SELECT status, sent_at FROM outbound_messages WHERE turn_id = ?", (turn_id,)).fetchone()
    assert row[0] in ("sent", "failed")  # Processed and not stuck


def test_two_door_model_routing_payload(monkeypatch):
    """B5-T2: Text routed to DeepSeek model and clamp max_tokens to 350.

    This asserts the CODE's defaults, so it must not inherit whatever the deployment
    happens to point at. The .env is loaded by settings at import, so a box configured
    to route through a local router (T2B_BASE_URL/T2B_MODEL/T2B_MAX_TOKENS) would fail
    here for a correct reason. Pin the defaults explicitly.
    """
    import ai_conversation
    monkeypatch.delenv("T2B_MODEL", raising=False)
    monkeypatch.delenv("T2B_MAX_TOKENS", raising=False)
    monkeypatch.setattr(ai_conversation.settings, "t2b_model", "deepseek-flash", raising=False)
    captured_payload = None

    class CaptureClient:
        is_closed = False
        async def post(self, url, json=None, headers=None):
            nonlocal captured_payload
            captured_payload = (url, json, headers)
            return type("Resp", (), {
                "json": lambda self: {
                    "choices": [{"message": {"content": '{"response": "ok", "intent": "question"}'}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5}
                },
                "raise_for_status": lambda self: None
            })()

    monkeypatch.setattr(ai_conversation, "_client", CaptureClient())
    res = ai_conversation.generate_response_sync("test message")

    assert captured_payload is not None
    url, payload, headers = captured_payload
    assert "api.deepseek.com" in url or "chat/completions" in url
    assert payload["model"] == "deepseek-flash"
    assert payload["max_tokens"] == 350
    assert "usage" in res


def test_deepseek_breaker_trips_after_3_failures(monkeypatch):
    """B5-T2: Circuit breaker opens after 3 consecutive failures."""
    import ai_conversation

    deepseek_breaker.state = CircuitState.CLOSED
    deepseek_breaker.failure_count = 0

    class FailingClient:
        is_closed = False
        async def post(self, url, json=None, headers=None):
            raise RuntimeError("API timeout failure")

    monkeypatch.setattr(ai_conversation, "_client", FailingClient())

    results = [ai_conversation.generate_response_sync("fail test") for _ in range(3)]
    assert deepseek_breaker.state == CircuitState.OPEN


def test_query_plan_uses_user_state_index():
    """B5-T3: EXPLAIN QUERY PLAN verifies idx_user_state_user_number index is used."""
    conn = state_store._get_conn()
    plan = conn.execute(
        "EXPLAIN QUERY PLAN SELECT state_json FROM user_state WHERE user_number = ?",
        ("+19545551234",)
    ).fetchall()

    plan_str = " ".join(str(p) for p in plan)
    assert "idx_user_state_user_number" in plan_str or "USING INDEX" in plan_str


def test_wal_checkpoint_passive_only():
    """B5-T3: wal_checkpoint in regular flow is PASSIVE only."""
    import inspect
    src = inspect.getsource(state_store._checkpoint_wal)
    assert "PASSIVE" in src
    assert "TRUNCATE" not in src
