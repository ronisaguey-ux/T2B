"""Compact a conversation at 30% of the model's OWN context window.

Owner: *"for all working agents ... have them autocompact at 30% context ... so its seamless and
they dont gotta worry about it"*, and *"also u can build the same thing for t2b"*.

★ WHY A TURN COUNT IS THE WRONG KNOB. The orchestrator kept `history[-12:]` — a flat number of
turns, unrelated to the model holding them. Twelve turns of one-line texts is a few hundred
tokens; twelve turns of transcript pastes is tens of thousands. So the same fixed count is
wastefully small on a large-window model and genuinely overflowing on a small one, and which of
those you get depends on the conversation rather than on the model.

★ THE SAME TABLE AS THE ROUTER IS DELIBERATELY NOT DUPLICATED. These windows must agree with
what the provider actually serves; a second copy drifts and then the budget is computed against
a window the model does not have. Values are the published context windows for the ids t2b
actually calls (see src/llm/router.py ALLOWED_MODELS).

Falling back to the SMALLEST window is the safe direction: compacting earlier than necessary
costs a little context, while overrunning costs the whole turn.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger("t2b.context")

# Published context windows, in tokens, for the ids this product calls.
_MODEL_CONTEXT_WINDOWS: Dict[str, int] = {
    "deepseek/deepseek-chat": 64_000,
    "deepseek/deepseek-v4.1-flash": 1_048_576,
    "deepseek/deepseek-v4-pro": 1_048_576,
}
_DEFAULT_CONTEXT_WINDOW = 64_000      # the smallest known — compact early, never overflow

# The owner's number.
COMPACT_AT_CONTEXT_SHARE = 0.30

# A rough, cheap estimate. Deliberately not a tokenizer: this runs on every turn and an exact
# count would cost more than the thing it protects. English prose runs ~4 chars/token, and the
# estimate only has to be right enough to trigger a compaction before the provider refuses.
CHARS_PER_TOKEN = 4.0


def context_window(model: Optional[str]) -> int:
    """The context window for a model id, defaulting to the smallest known."""
    if not model:
        return _DEFAULT_CONTEXT_WINDOW
    if model in _MODEL_CONTEXT_WINDOWS:
        return _MODEL_CONTEXT_WINDOWS[model]
    # Tolerate a decorated id (a provider prefix or a suffix) rather than silently defaulting.
    for known, window in _MODEL_CONTEXT_WINDOWS.items():
        if known.split("/")[-1] in (model or ""):
            return window
    return _DEFAULT_CONTEXT_WINDOW


def estimate_tokens(text: str) -> int:
    return int(len(text or "") / CHARS_PER_TOKEN)


def message_tokens(msg: Dict[str, Any]) -> int:
    return estimate_tokens(str(msg.get("content") or ""))


def compact_budget_tokens(model: Optional[str],
                          share: float = COMPACT_AT_CONTEXT_SHARE) -> int:
    """How many tokens of history to keep."""
    return max(512, int(context_window(model) * share))


def compact_history(
    history: List[Dict[str, Any]],
    model: Optional[str] = None,
    share: float = COMPACT_AT_CONTEXT_SHARE,
    min_turns: int = 4,
) -> List[Dict[str, Any]]:
    """Trim `history` to fit 30% of the model's window, newest first.

    ★ THE LAST EXCHANGE IS NEVER DROPPED. A conversation compacted down to nothing cannot
    answer at all, so `min_turns` messages survive regardless of size — a huge final message is
    a reason to consider truncating THAT message, not to forget what the user just said.

    Returns the kept messages oldest-first, so the caller can pass it straight to the model.
    """
    if not history:
        return []
    limit = compact_budget_tokens(model, share)

    kept: List[Dict[str, Any]] = []
    used = 0
    for msg in reversed(history):
        cost = message_tokens(msg)
        if kept and used + cost > limit:
            break
        kept.append(msg)
        used += cost

    # The loop walks BACKWARDS, so restore chronological order before anything else reads it.
    # ★ THE ORDER OF THESE TWO STEPS IS THE WHOLE FIX. An earlier version reversed AFTER the
    # floor was applied, so a conversation that fell back to `min_turns` came out NEWEST-FIRST
    # — the model would have read the conversation backwards. Caught by the identity check that
    # the last message must survive at the END of the list.
    kept.reverse()

    if len(kept) < min_turns:
        # `history[-min_turns:]` is already oldest-first, so it must NOT be reversed here.
        kept = list(history[-min_turns:])
    if len(kept) < len(history):
        logger.info(
            "compacted history %s -> %s message(s) (~%s of %s token budget for %s)",
            len(history), len(kept), used, limit, model or "default")
    return kept


def budget_report(model: Optional[str]) -> Dict[str, Any]:
    """For a diagnostic surface: the window, the trigger, and the share."""
    window = context_window(model)
    return {
        "model": model,
        "context_window": window,
        "compact_at_share": COMPACT_AT_CONTEXT_SHARE,
        "compact_at_tokens": compact_budget_tokens(model),
        "chars_per_token": CHARS_PER_TOKEN,
    }
