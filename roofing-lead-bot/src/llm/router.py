import asyncio
import json
import logging
import os
from typing import Dict, List, Optional
import httpx
from circuit_breaker import openrouter_breaker, CircuitBreakerOpenError
from src.core.clients import get_openrouter_headers

logger = logging.getLogger("llm_router")

# Tier Models: Cost-effective tiering for maximum gross margin
TIER_MODELS = {
    "conversational": "deepseek/deepseek-chat",
    "fallback": "deepseek/deepseek-v4-flash-vision-exp",
    "vision": "deepseek/deepseek-v4-flash-vision-exp",
}

TOKEN_CLAMPS = {
    "conversational": 350,
    "fallback": 350,
    "vision": 500,
}

CANDIDATE_MODELS = [
    "deepseek/deepseek-chat",
    "deepseek/deepseek-v4-flash-vision-exp",
]

EVALUATOR_MODEL = "deepseek/deepseek-chat"

# Fail over FASTER: start the fallback concurrently with the primary so a
# slow primary failure costs max(primary_fail, fallback) instead of
# primary_fail + fallback. T2B_ROUTE_RACE=0 restores the sequential chain
# (saves one concurrent call per turn when margin matters more than latency).
_route_race = os.getenv("T2B_ROUTE_RACE", "1") != "0"


async def call_openrouter(
    model_id: str,
    messages: list,
    max_tokens: Optional[int] = None,
) -> dict:
    """Low-level OpenRouter API call with JSON response format and token clamp."""
    clamp = max_tokens or TOKEN_CLAMPS.get("conversational", 350)
    payload = {
        "model": model_id,
        "messages": messages,
        "response_format": {"type": "json_object"},
        "temperature": 0,
        "max_tokens": clamp,
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        res = await client.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers=get_openrouter_headers(),
            json=payload,
        )
        res.raise_for_status()
        return res.json()


async def _call_tier(model_id: str, messages: list, clamp: int) -> dict:
    """Call one OpenRouter tier and parse its JSON verdict."""
    res = await call_openrouter(model_id, messages, max_tokens=clamp)
    content = res["choices"][0]["message"]["content"]
    return json.loads(content)


def _silence_orphan_task(task: "asyncio.Task") -> None:
    """Consume the exception of an abandoned task (avoids 'never retrieved' noise)."""
    if not task.cancelled():
        try:
            task.exception()
        except Exception:
            pass


async def _tiers_sequential(messages: list, primary: str, fallback: str) -> dict:
    """Sequential tier chain (T2B_ROUTE_RACE=0): fallback only on primary failure."""
    try:
        return await openrouter_breaker.async_call(
            _call_tier, primary, messages, TOKEN_CLAMPS["conversational"]
        )
    except CircuitBreakerOpenError:
        logger.warning(f"OpenRouter circuit OPEN — serving fallback tier {fallback} immediately")
        return await _call_tier(fallback, messages, TOKEN_CLAMPS["fallback"])
    except Exception as e:
        logger.warning(f"Primary tier {primary} failed: {e}. Trying fallback.")
        return await _call_tier(fallback, messages, TOKEN_CLAMPS["fallback"])


async def _race_tiers(messages: list, primary: str, fallback: str) -> dict:
    """Fail over FASTER: fallback runs in parallel with the breaker-protected primary.

    Winner rule is deterministic — the primary wins whenever it succeeds
    (fallback is cancelled); the fallback serves only on primary failure,
    timeout, or a breaker-rejected primary (OPEN). Waiting on a slow primary
    failure therefore costs max(primary_fail, fallback), never the sum.
    """
    primary_task = asyncio.ensure_future(
        openrouter_breaker.async_call(_call_tier, primary, messages, TOKEN_CLAMPS["conversational"])
    )
    fallback_task = asyncio.ensure_future(
        _call_tier(fallback, messages, TOKEN_CLAMPS["fallback"])
    )
    try:
        result = await primary_task
        # Primary is healthy — fallback loses and is aborted (any of its
        # exceptions are consumed so the loop does not log orphan tasks).
        fallback_task.add_done_callback(_silence_orphan_task)
        fallback_task.cancel()
        return result
    except CircuitBreakerOpenError as e:
        logger.warning(f"OpenRouter circuit OPEN — fallback tier {fallback} already in flight: {e}")
        return await fallback_task
    except asyncio.CancelledError:
        # route_turn was cancelled (orchestrator timeout / client disconnect):
        # abort both provider calls so nothing is left running in the background.
        primary_task.cancel()
        fallback_task.cancel()
        raise
    except Exception as e:
        logger.warning(f"Primary tier {primary} failed: {e}. Failing over to {fallback}.")
        try:
            return await fallback_task
        except Exception as fb_e:
            logger.error(f"Fallback tier {fallback} failed too: {type(fb_e).__name__}: {fb_e}")
            raise e from fb_e


async def route_turn(
    messages: list,
    has_image: bool = False,
    is_arbitration: bool = False,
) -> dict:
    """Route LLM turns through cost tiers:
    1. Vision tier for images (deepseek-v4-flash-vision-exp, image-capable)
    2. Candidate + evaluation for high-value arbitration turns
    3. Conversational tier (deepseek-chat) with DeepSeek V4 Flash fallback —
       breaker-protected, so repeated primary failures skip straight to fallback
    """
    if has_image:
        return await _call_tier(TIER_MODELS["vision"], messages, TOKEN_CLAMPS["vision"])

    if is_arbitration:
        candidates = await generate_candidates(messages)
        return await evaluate_and_decide(messages, candidates)

    # Primary conversational tier: DeepSeek Chat
    primary = TIER_MODELS["conversational"]
    fallback = TIER_MODELS["fallback"]
    if _route_race:
        return await _race_tiers(messages, primary, fallback)
    return await _tiers_sequential(messages, primary, fallback)


async def generate_candidates(messages: list) -> Dict[str, dict]:
    """Call candidate models in parallel for arbitration turns."""
    tasks = [call_openrouter(m, messages) for m in CANDIDATE_MODELS]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    candidates = {}
    for model, result in zip(CANDIDATE_MODELS, results):
        if isinstance(result, Exception):
            logger.warning(f"Candidate {model} failed: {type(result).__name__}: {result}")
            continue
        try:
            content = result["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            candidates[model] = parsed
        except (KeyError, json.JSONDecodeError) as e:
            logger.warning(f"Candidate {model} returned invalid JSON: {type(e).__name__}: {e}")

    return candidates


async def evaluate_and_decide(context: list, candidates: dict) -> dict:
    """Evaluate candidates and select best response."""
    if not candidates:
        return {
            "response": "Sorry, I'm having trouble responding right now.",
            "intent": "error",
        }
    if len(candidates) == 1:
        return next(iter(candidates.values()))

    eval_prompt = (
        "You are a response judge. Pick the best sales reply from the candidates. "
        'Output strictly JSON: {"response": "...", "intent": "..."}.\n'
        f"History: {json.dumps(context[-4:])}\n"
        f"Candidates: {json.dumps(candidates)}"
    )

    try:
        decision_raw = await call_openrouter(
            EVALUATOR_MODEL, [{"role": "user", "content": eval_prompt}]
        )
        content = decision_raw["choices"][0]["message"]["content"]
        return json.loads(content)
    except Exception as e:
        logger.error(f"Evaluator {EVALUATOR_MODEL} failed: {e}")
        return next(iter(candidates.values()))
