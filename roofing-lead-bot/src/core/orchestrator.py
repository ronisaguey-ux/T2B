"""Central conversation orchestrator for multi-channel inbound messaging.

Manages conversation state via persistent SQLite state_store, routes turns
through cost-effective LLM tiers, and dispatches responses via channel adapters.
"""

import asyncio
import json
import logging
import uuid
from typing import Dict, List, Optional
from config import settings
from state_store import get_user_state, save_user_state
from src.llm.router import route_turn, generate_candidates, evaluate_and_decide

logger = logging.getLogger("orchestrator")


async def process_incoming_message(
    channel_key: str,
    message_text: str,
    channel: str = "telegram",
) -> Dict[str, str]:
    """Process an incoming channel message end-to-end.

    Reads conversation history from persistent state_store (SQLite WAL),
    generates a response via the tiered LLM router, updates history,
    and sends the reply via the appropriate channel adapter.
    """
    trace_id = str(uuid.uuid4())[:8]
    logger.info(f"[{trace_id}] Processing {channel} message from {channel_key}: {message_text[:80]}")

    # --- 1. Load history from persistent state_store ---
    try:
        user_data = get_user_state(channel_key, channel=channel)
        history: List[Dict[str, str]] = user_data.get("history", [])
    except Exception as e:
        logger.error(f"[{trace_id}] State load failed: {type(e).__name__}: {e}")
        user_data = {}
        history = []

    history.append({"role": "user", "content": message_text})
    # ★ COMPACT AT 30% OF THE MODEL'S OWN WINDOW (owner 2026-09-28), not at a flat 12 turns.
    # A fixed count is unrelated to what the model holds: twelve one-line texts is a few hundred
    # tokens, twelve pasted transcripts is tens of thousands — so the same number is wastefully
    # small on the fallback model and overflowing on nothing at all. The window is resolved from
    # the router's own model table so the two cannot drift.
    from context_budget import compact_history as _compact
    from src.llm.router import TIER_MODELS as _TIER_MODELS
    history = _compact(history, model=_TIER_MODELS.get("conversational"))

    # --- 2. Generate response via tiered LLM router ---
    lower_text = message_text.lower()
    is_arbitration = any(kw in lower_text for kw in ("buy", "deposit", "schedule", "contract", "payment", "book"))

    try:
        if is_arbitration:
            # Candidate generation + judge evaluation for high-value closing turns
            candidates = await asyncio.wait_for(generate_candidates(history), timeout=15.0)
            decision = await asyncio.wait_for(
                evaluate_and_decide(history, candidates), timeout=10.0
            )
        else:
            # Primary conversational tier: DeepSeek Chat with DeepSeek V4 Flash fallback
            decision = await asyncio.wait_for(
                route_turn(history, is_arbitration=False), timeout=12.0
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
            "response": "Sorry, I couldn't process that. How can I help with your project?",
            "intent": "error",
        }

    response_text = decision.get("response", "")
    history.append({"role": "assistant", "content": response_text})

    # --- 3. Save history into persistent state_store ---
    user_data["history"] = history
    user_data["last_message"] = message_text
    user_data["last_intent"] = decision.get("intent", "unknown")
    try:
        save_user_state(channel_key, user_data, channel=channel)
    except Exception as e:
        logger.error(f"[{trace_id}] State persist failed: {type(e).__name__}: {e}")

    # --- 4. Send reply via channel adapter ---
    try:
        from src.channels import get_channel
        adapter = get_channel(channel)
        adapter.send_text(channel_key, response_text)
    except Exception as e:
        logger.error(f"[{trace_id}] Channel send failed: {type(e).__name__}: {e}")

    return decision
