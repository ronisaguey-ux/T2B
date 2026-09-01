import asyncio
import json
import logging
from typing import Dict, List
import httpx
from src.core.clients import get_openrouter_headers

logger = logging.getLogger("llm_router")

# Stable, production-grade candidate models
CANDIDATE_MODELS = [
    "openai/gpt-4o-mini",
    "anthropic/claude-3-haiku",
]

EVALUATOR_MODEL = "deepseek/deepseek-chat"


async def call_openrouter(model_id: str, messages: list) -> dict:
    """Low-level OpenRouter API call with JSON response format."""
    payload = {
        "model": model_id,
        "messages": messages,
        "response_format": {"type": "json_object"},
        "temperature": 0,
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        res = await client.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers=get_openrouter_headers(),
            json=payload,
        )
        res.raise_for_status()
        return res.json()


async def generate_candidates(messages: list) -> Dict[str, dict]:
    """Call all candidate models in parallel. Failed models are excluded."""
    tasks = [call_openrouter(m, messages) for m in CANDIDATE_MODELS]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    candidates = {}
    for model, result in zip(CANDIDATE_MODELS, results):
        if isinstance(result, Exception):
            logger.warning(
                f"Candidate {model} failed: {type(result).__name__}: {result}"
            )
            continue
        try:
            content = result["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            candidates[model] = parsed
        except (KeyError, json.JSONDecodeError) as e:
            logger.warning(
                f"Candidate {model} returned invalid JSON: {type(e).__name__}: {e}"
            )

    return candidates


async def evaluate_and_decide(context: list, candidates: dict) -> dict:
    """Evaluate candidates and select/merge the best response.

    If no candidates survived, return a graceful error response.
    If only one candidate survived, return it directly.
    If multiple candidates survived, ask DeepSeek to pick/merge.
    """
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
        logger.error(
            f"Evaluator {EVALUATOR_MODEL} failed: {type(e).__name__}: {e}"
        )
        # Fallback: return the first available candidate
        return next(iter(candidates.values()))
