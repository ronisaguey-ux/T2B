import asyncio
import time
import pytest
from src.llm.router import TIER_MODELS, TOKEN_CLAMPS, route_turn
from src.llm import router
from circuit_breaker import openrouter_breaker, CircuitState


def _json_resp(content):
    return {"choices": [{"message": {"content": content}}]}


@pytest.fixture(autouse=True)
def _reset_router_breaker():
    yield
    # Reset in TEARDOWN so an OPEN state left by one test can never leak
    # into later test files (ai_conversation fast-path checks this breaker).
    openrouter_breaker.state = CircuitState.CLOSED
    openrouter_breaker.failure_count = 0
    openrouter_breaker.last_failure_time = 0.0


def test_router_model_tiers():
    assert TIER_MODELS["conversational"].startswith("deepseek/")
    assert TIER_MODELS["fallback"].startswith("deepseek/")
    assert TIER_MODELS["vision"].startswith("deepseek/")


def test_router_token_clamps():
    assert TOKEN_CLAMPS["conversational"] <= 350
    assert TOKEN_CLAMPS["fallback"] <= 350
    assert TOKEN_CLAMPS["vision"] <= 500


def test_primary_failure_uses_fallback(monkeypatch):
    """Primary raises -> fallback result is returned; failure is counted in the breaker."""
    calls = []

    async def fake_call(model_id, messages, max_tokens=None):
        calls.append(model_id)
        if model_id == TIER_MODELS["conversational"]:
            raise RuntimeError("primary unavailable")
        return _json_resp('{"response": "fallback reply", "intent": "question"}')

    monkeypatch.setattr(router, "call_openrouter", fake_call)
    decision = asyncio.run(route_turn([{"role": "user", "content": "hi"}]))

    assert decision["response"] == "fallback reply"
    assert calls == [TIER_MODELS["conversational"], TIER_MODELS["fallback"]]
    assert openrouter_breaker.failure_count == 1


def test_primary_wins_when_both_succeed(monkeypatch):
    """Deterministic ordering: when the primary succeeds, its verdict wins."""
    calls = []

    async def fake_call(model_id, messages, max_tokens=None):
        calls.append(model_id)
        if model_id == TIER_MODELS["conversational"]:
            content = '{"response": "primary reply", "intent": "buy"}'
        else:
            content = '{"response": "fallback reply", "intent": "question"}'
        return _json_resp(content)

    monkeypatch.setattr(router, "call_openrouter", fake_call)
    decision = asyncio.run(route_turn([{"role": "user", "content": "hi"}]))

    assert decision["response"] == "primary reply"
    assert decision["intent"] == "buy"
    assert calls == [TIER_MODELS["conversational"], TIER_MODELS["fallback"]]


def test_fallback_raced_in_parallel_with_primary(monkeypatch):
    """Failover latency: primary slow-fails at 0.4s, fallback needs 0.25s ->
    the fallback STARTS in parallel with the primary (gap < 0.15s), so total
    wait is ~max(0.4, 0.25) instead of the sequential 0.4 + 0.25."""
    starts = {}

    async def fake_call(model_id, messages, max_tokens=None):
        starts[model_id] = time.perf_counter()
        if model_id == TIER_MODELS["conversational"]:
            await asyncio.sleep(0.4)
            raise RuntimeError("primary slow-fail")
        await asyncio.sleep(0.25)
        return _json_resp('{"response": "fallback reply", "intent": "question"}')

    monkeypatch.setattr(router, "call_openrouter", fake_call)

    t0 = time.perf_counter()
    decision = asyncio.run(route_turn([{"role": "user", "content": "hi"}]))
    elapsed = time.perf_counter() - t0

    assert decision["response"] == "fallback reply"
    # Parallel dispatch: fallback fired within 0.15s of the primary (sequential
    # code would only start the fallback AFTER the 0.4s primary failure).
    gap = starts[TIER_MODELS["fallback"]] - starts[TIER_MODELS["conversational"]]
    assert gap < 0.15, f"fallback started {gap:.2f}s after primary (serial fallback)"
    assert elapsed < 0.6, f"failover took {elapsed:.2f}s (sequential would be ~0.65s+)"


def test_open_breaker_skips_primary_straight_to_fallback(monkeypatch):
    """Repeated primary failures open the shared breaker; subsequent turns
    skip the primary probe (and its latency) and go straight to fallback."""
    calls = []

    async def fake_call(model_id, messages, max_tokens=None):
        calls.append(model_id)
        if model_id == TIER_MODELS["conversational"]:
            raise RuntimeError("primary unavailable")
        return _json_resp('{"response": "fallback reply", "intent": "question"}')

    monkeypatch.setattr(router, "call_openrouter", fake_call)

    for _ in range(5):
        decision = asyncio.run(route_turn([{"role": "user", "content": "hi"}]))
        assert decision["response"] == "fallback reply"
    assert openrouter_breaker.state == CircuitState.OPEN

    calls.clear()
    decision = asyncio.run(route_turn([{"role": "user", "content": "hi"}]))
    assert decision["response"] == "fallback reply"
    # OPEN circuit: only the fallback tier is dispatched — no primary probe.
    assert calls == [TIER_MODELS["fallback"]]
