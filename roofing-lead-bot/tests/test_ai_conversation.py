import time
import json
import asyncio
import threading
import pytest
import httpx
from circuit_breaker import openrouter_breaker, CircuitState


class _FakeResponse:
    def __init__(self, content):
        self._content = content

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


class _FakeClient:
    is_closed = False

    def __init__(self, failure=False):
        self.calls = 0
        self._failure = failure

    async def post(self, *a, **kw):
        self.calls += 1
        if self._failure:
            raise httpx.ConnectError("simulated LLM outage")
        return _FakeResponse('{"response": "hello there", "intent": "question"}')


from circuit_breaker import openrouter_breaker, deepseek_breaker, CircuitState


@pytest.fixture(autouse=True)
def _reset_breaker():
    yield
    for b in (openrouter_breaker, deepseek_breaker):
        b.state = CircuitState.CLOSED
        b.failure_count = 0
        b.last_failure_time = 0.0


def test_generate_response_success_parses_intent(monkeypatch):
    import ai_conversation
    fake = _FakeClient()
    monkeypatch.setattr(ai_conversation, "_client", fake)

    result = ai_conversation.generate_response_sync("hello")

    assert result["intent"] == "question"
    assert result["response"] == "hello there"
    assert fake.calls == 1


def test_circuit_open_serves_fallback_without_hitting_http(monkeypatch):
    """When the OpenRouter breaker is OPEN, the hot path must fall back IMMEDIATELY
    (no 25s thread stall, no HTTP call), and must NOT count the fallback as a success."""
    import ai_conversation
    openrouter_breaker.state = CircuitState.OPEN
    openrouter_breaker.last_failure_time = time.monotonic()  # recent → reject

    fake = _FakeClient(failure=True)
    monkeypatch.setattr(ai_conversation, "_client", fake)

    result = ai_conversation.generate_response_sync("buy a roof")

    assert "1. Buy now" in result["response"]
    assert result["intent"] == "unknown"
    assert fake.calls == 0  # circuit rejected the call, HTTP never attempted
    assert openrouter_breaker.state == CircuitState.OPEN  # fallback did not heal it


def test_llm_failures_trip_breaker_naturally(monkeypatch):
    """Real failures counted by the breaker: after 3 failures, circuit is OPEN."""
    import ai_conversation
    fake = _FakeClient(failure=True)
    monkeypatch.setattr(ai_conversation, "_client", fake)

    results = [ai_conversation.generate_response_sync("hi") for _ in range(5)]
    assert all(r["intent"] == "unknown" for r in results)
    assert deepseek_breaker.state == CircuitState.OPEN
    # Breaker opened after 3 failures, blocking calls 4 and 5 from hitting HTTP
    assert fake.calls == 3


def test_loop_pool_parallelizes_concurrent_sync_calls(monkeypatch):
    """Loop pool: concurrent sync callers run on >=2 dedicated loops in parallel.

    The fake client blocks each loop thread synchronously (0.4s) inside the
    coroutine, which simulates a real sync stall (DNS/sqlite/json-repair). On a
    SINGLE loop the 4 requests would serialize into ~1.6s wall time; the pool
    spreads them across loops so they finish together in a fraction of that —
    and each visible loop id proves the pool, not one loop, served them.
    """
    import ai_conversation

    class BlockingClient:
        is_closed = False

        def __init__(self):
            self.loop_ids = []

        async def post(self, *a, **kw):
            loop_id = id(asyncio.get_running_loop())
            self.loop_ids.append(loop_id)
            time.sleep(0.4)  # sync stall: blocks ONLY the loop this coroutine runs on
            return _FakeResponse('{"response": "pool ok", "intent": "question"}')

    fake = BlockingClient()
    monkeypatch.setattr(ai_conversation, "_client", fake)

    results = {}

    def call(i):
        results[i] = ai_conversation.generate_response_sync(f"msg {i}")

    t0 = time.perf_counter()
    threads = [threading.Thread(target=call, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - t0

    assert all(r["intent"] == "question" for r in results.values())
    assert len(set(fake.loop_ids)) >= 2  # spread over the pool, NOT one loop
    assert elapsed < 1.3, f"pooled wall time {elapsed:.2f}s (single loop would be ~1.6s)"
