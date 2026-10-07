"""A task call must get its own JSON schema back, not an empty string.

The intent classifier sends its own system prompt asking for
`{"intent": ..., "confidence": ..., "injected_content": ...}`. `generate_response`
then did `parsed.get("response", "")` — a key that schema does not have — so a
PERFECTLY VALID classification was thrown away and the caller received "". The
pipeline parsed that empty string, reported "Stage 1 LLM failure", and filed every
lead as `other`, which scores 13 and lands in nurture.

So an urgent "my roof is leaking badly after the storm" was scored 13/100 and
filed as nurture while the model had actually answered "leak". The failure was
invisible: the request succeeded, the model was right, and only the extraction
between them was wrong.
"""
import asyncio

import ai_conversation


class _CaptureClient:
    is_closed = False

    def __init__(self, content):
        self._content = content

    async def post(self, url, json=None, headers=None):
        content = self._content
        return type("Resp", (), {
            "json": lambda self: {
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
            "raise_for_status": lambda self: None,
        })()


def _run(monkeypatch, content, **kwargs):
    # The circuit breaker is module-level and SHARED. Earlier tests in a full-suite run
    # trip it open, and once open the call is short-circuited to a canned fallback before
    # our fake client is ever reached — so these tests passed alone and failed in the
    # suite. That is real behaviour worth knowing, but it must not decide this assertion.
    from circuit_breaker import CircuitState
    monkeypatch.setattr(ai_conversation.deepseek_breaker, "state", CircuitState.CLOSED, raising=False)
    monkeypatch.setattr(ai_conversation.openrouter_breaker, "state", CircuitState.CLOSED, raising=False)
    monkeypatch.setattr(ai_conversation, "_client", _CaptureClient(content))
    return ai_conversation.generate_response_sync("message", **kwargs)


def test_task_call_returns_its_own_schema(monkeypatch):
    """The exact classifier shape: no "response" key, so raw JSON must come back."""
    raw = '{"intent": "leak", "confidence": 0.95, "injected_content": false}'
    res = _run(monkeypatch, raw, system_prompt="classify this")
    assert res["response"] != "", "a valid classification was discarded as an empty string"
    assert '"intent": "leak"' in res["response"]


def test_conversation_call_still_uses_its_response_key(monkeypatch):
    """The conversation path is unchanged: it DOES have a "response" key."""
    raw = '{"response": "We can help with that.", "intent": "interest"}'
    res = _run(monkeypatch, raw)
    assert res["response"] == "We can help with that."
    assert res["intent"] == "interest"


def test_the_system_prompt_override_is_actually_sent(monkeypatch):
    """The caller's instruction must REPLACE the conversation prompt, not sit beside it.

    Both prompts name a different JSON schema, so sending the conversation prompt as
    well invites the model to answer conversationally instead of classifying.
    """
    seen = {}

    class Capture:
        is_closed = False

        async def post(self, url, json=None, headers=None):
            seen["messages"] = json.get("messages")
            return type("Resp", (), {
                "json": lambda self: {
                    "choices": [{"message": {"content": '{"intent": "leak"}'}}],
                    "usage": {},
                },
                "raise_for_status": lambda self: None,
            })()

    monkeypatch.setattr(ai_conversation, "_client", Capture())
    # Same shared-breaker reset as _run(): left OPEN by earlier suite tests, the call
    # short-circuits before Capture.post and `seen` stays empty.
    from circuit_breaker import CircuitState
    monkeypatch.setattr(ai_conversation.deepseek_breaker, "state", CircuitState.CLOSED, raising=False)
    monkeypatch.setattr(ai_conversation.openrouter_breaker, "state", CircuitState.CLOSED, raising=False)
    ai_conversation.generate_response_sync("roof leaking", system_prompt="CLASSIFIER ONLY")
    system_msgs = [m for m in seen["messages"] if m["role"] == "system"]
    assert len(system_msgs) == 1
    assert system_msgs[0]["content"] == "CLASSIFIER ONLY", "the task instruction was not the system prompt"
