import asyncio
import json
import logging
import uuid
from typing import Dict, List
from src.config.api_control_center import API_CONFIG
from src.llm.router import generate_candidates, evaluate_and_decide

logger = logging.getLogger("orchestrator")

redis_client = redis.from_url(API_CONFIG.REDIS_URL, decode_responses=True)

async def process_incoming_message(channel_key: str, message_text: str, channel: str = "telegram"):
    """Process an incoming channel message end-to-end.

    Reads conversation history from Redis, generates a response via the
    multi-model LLM pipeline, updates history, and sends the reply.
    All steps are time-boxed and failures are isolated.
    """
    trace_id = str(uuid.uuid4())[:8]
    logger.info(f"[{trace_id}] Processing message from {channel_key}: {message_text[:80]}")

    # --- 1. Load history (time-boxed, graceful fallback) ---
    try:
        history_json = await asyncio.wait_for(redis_client.get(channel_key), timeout=2.0)
        history: List[Dict] = json.loads(history_json or "[]")
    except Exception as e:
        logger.error(f"[{trace_id}] Redis read failed: {type(e).__name__}: {e}")
        history = []

    history.append({"role": "user", "content": message_text})
    history = history[-12:]  # keep last 12 turns (6 exchanges)

    # --- 2. Generate response (time-boxed, graceful fallback) ---
    try:
        candidates = await asyncio.wait_for(generate_candidates(history), timeout=15.0)
        decision = await asyncio.wait_for(
            evaluate_and_decide(history, candidates), timeout=10.0
        )
    except asyncio.TimeoutError:
        logger.error(f"[{trace_id}] LLM pipeline timeout")
        decision = {
            "response": "Sorry, I'm running slow. Please try again in a moment.",
            "intent": "timeout",
        }
    except Exception as e:
        logger.error(f"[{trace_id}] LLM pipeline error: {type(e).__name__}: {e}")
        decision = {
            "response": "Sorry, I couldn't process that. How can I help?",
            "intent": "error",
        }

    response_text = decision.get("response", "")
    history.append({"role": "assistant", "content": response_text})

    # --- 3. Save history (best-effort) ---
    try:
        await asyncio.wait_for(
            redis_client.setex(channel_key, 86400, json.dumps(history)), timeout=2.0
        )
    except Exception as e:
        logger.error(f"[{trace_id}] Redis write failed: {type(e).__name__}: {e}")

    # --- 4. Send reply ---
    try:
        from src.channels import get_channel
        adapter = get_channel(channel)
        adapter.send_text(channel_key, response_text)
    except Exception as e:
        logger.error(f"[{trace_id}] Channel send failed: {type(e).__name__}: {e}")
