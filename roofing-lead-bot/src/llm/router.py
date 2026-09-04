import asyncio
import json
import logging
from typing import Dict, List, Optional
import httpx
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


async def route_turn(
    messages: list,
    has_image: bool = False,
    is_arbitration: bool = False,
) -> dict:
    """Route LLM turns through cost tiers:
    1. Vision tier for images (deepseek-v4-flash-vision-exp, image-capable)
    2. Candidate + evaluation for high-value arbitration turns
    3. Conversational tier (deepseek-chat) with DeepSeek V4 Flash fallback
    """
    if has_image:
        model = TIER_MODELS["vision"]
        res = await call_openrouter(model, messages, max_tokens=TOKEN_CLAMPS["vision"])
        content = res["choices"][0]["message"]["content"]
        return json.loads(content)

    if is_arbitration:
        candidates = await generate_candidates(messages)
        return await evaluate_and_decide(messages, candidates)

    # Primary conversational tier: DeepSeek Chat
    try:
        res = await call_openrouter(
            TIER_MODELS["conversational"],
            messages,
            max_tokens=TOKEN_CLAMPS["conversational"]
        )
        content = res["choices"][0]["message"]["content"]
        return json.loads(content)
    except Exception as e:
        logger.warning(f"Primary tier {TIER_MODELS['conversational']} failed: {e}. Trying fallback.")
        # Fallback tier: DeepSeek V4 Flash (vision-capable)
        res = await call_openrouter(
            TIER_MODELS["fallback"],
            messages,
            max_tokens=TOKEN_CLAMPS["fallback"]
        )
        content = res["choices"][0]["message"]["content"]
        return json.loads(content)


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
