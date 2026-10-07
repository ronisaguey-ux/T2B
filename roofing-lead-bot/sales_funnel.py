"""The sales funnel: an explicit script the AI follows, and a reply built from what
is already known rather than a fixed template.

Two behaviours the owner asked for:

* A funnel SCRIPT, so the conversation moves in a defined order — acknowledge,
  capture the job, establish urgency, then ask for the close — instead of the model
  chatting freely and hoping a lead qualifies itself.

* ONE-SHOT submission. A homeowner who volunteers everything in the first message
  ("my roof is leaking, 2200 sq ft, 15 years old, need it this week, insurance
  approved") should NOT be walked through questions it already answered. The reply
  builder asks only for what is genuinely still missing, and when nothing material
  is missing it goes straight to the close.

The funnel is intentionally not an LLM call. Turn-by-turn questioning decides
whether a paying customer gets a callback, so it must be the same every time and
must not depend on a free model returning valid JSON. The model still writes the
conversational replies in the normal path; this module owns the STRUCTURE.
"""

from typing import Any, Dict, List, Optional

# The script the assistant follows. Kept here so it is reviewable in one place and
# can be handed to a model as a system prompt.
FUNNEL_SCRIPT = """You are the intake assistant for a roofing company. You are texting.

Follow this funnel, one step at a time, and never re-ask something the customer has
already told you:

1. ACKNOWLEDGE. One short line showing you understood the job.
2. CAPTURE THE JOB. You need, in this priority order:
   a. what the problem is (leak, storm damage, full replacement, repair)
   b. roughly how big the roof is, in square feet
   c. how old the roof is
   d. whether water is coming in RIGHT NOW
   e. any insurance claim, and how soon they want it done
3. ESTABLISH URGENCY. If water is entering the home or the roof is unsafe, say the
   emergency crew is on standby; do not bury it.
4. CLOSE. Once you know the problem and roughly the size, stop asking and offer the
   next concrete step.

Rules:
- Ask AT MOST ONE question per message. Never stack questions.
- If the customer has already answered a question, skip it and move on.
- If they gave you everything at once, acknowledge it and go straight to the close.
- Never invent a price. If asked, say an estimator will confirm after seeing it.
- Keep every reply under 60 words.
- Plain text only, no markdown."""

# Question per slot, ordered by how much each one helps qualify and price the job.
QUESTION_ORDER = [
    ("damage_type", "What's going on with the roof - is it leaking, storm damage, or are you looking at a full replacement?"),
    ("leak_now", "Is water coming in right now?"),
    ("sqft", "Roughly how many square feet is the roof?"),
    ("roof_age", "About how old is the roof?"),
    ("timeline", "How soon are you looking to get this done?"),
    ("insurance_claim", "Are you going through an insurance claim for this?"),
]

# The slots that must be known before asking for the close. Size and problem are the
# two an estimator cannot work without; everything else can be gathered on site.
CLOSE_READY = ("damage_type", "sqft")

CLOSE_OFFER = (
    "That's enough for us to work with. I can get an estimator out to confirm the scope "
    "- what's the best day this week for a 20 minute visit?"
)


def _slot_value(extraction: Any, name: str):
    """Read a populated slot's value, tolerating both shapes the pipeline produces."""
    slot = getattr(extraction, name, None)
    if slot is None:
        return None
    return getattr(slot, "value", slot)


def missing_slots(extraction: Any) -> List[str]:
    """Slot names still unanswered, in the order they should be asked."""
    out = []
    for name, _q in QUESTION_ORDER:
        if _slot_value(extraction, name) is None:
            out.append(name)
    return out


def is_ready_to_close(extraction: Any) -> bool:
    """True when the job is identifiable and sizeable enough to book a visit."""
    return all(_slot_value(extraction, name) is not None for name in CLOSE_READY)


def next_question(extraction: Any) -> Optional[str]:
    """The single most valuable question still unanswered, or None if none remain."""
    for name, question in QUESTION_ORDER:
        if _slot_value(extraction, name) is None:
            return question
    return None


def build_funnel_reply(extraction: Any, intent: Optional[str] = None, score_band: Optional[str] = None) -> str:
    """Compose this turn's reply from what is known.

    Order of precedence:
      1. An emergency is acknowledged as one, then the funnel continues.
      2. If the close-required slots are known, offer the close - do NOT keep
         interrogating a customer who is ready to buy.
      3. Otherwise ask the single next missing question.
      4. If nothing is missing but the close slots somehow are not met, offer the
         close anyway; more questions at that point only lose the lead.
    """
    emergency = str(intent or "").lower() in ("emergency",) or _truthy(_slot_value(extraction, "leak_now"))

    parts: List[str] = []
    if emergency:
        parts.append("Understood - active water is an emergency, and our crew is on standby.")

    if is_ready_to_close(extraction):
        parts.append(CLOSE_OFFER)
        return " ".join(parts)

    question = next_question(extraction)
    if question:
        if not parts:
            parts.append("Thanks - we can help with that.")
        parts.append(question)
        return " ".join(parts)

    # Everything asked is answered but the close criteria are not met; close anyway
    # rather than keep asking, because the funnel has run out of useful questions.
    parts.append(CLOSE_OFFER)
    return " ".join(parts)


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("yes", "true", "y", "1")
    return False


def funnel_state(extraction: Any, lead_state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Where this lead is in the funnel, for the portal and for logging."""
    missing = missing_slots(extraction)
    return {
        "stage": "close" if is_ready_to_close(extraction) else ("qualify" if not missing else "capture"),
        "missing": missing,
        "ready_to_close": is_ready_to_close(extraction),
        "turns": (lead_state or {}).get("turns_count", 1),
    }
