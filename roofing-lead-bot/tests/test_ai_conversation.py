import time
import json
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
