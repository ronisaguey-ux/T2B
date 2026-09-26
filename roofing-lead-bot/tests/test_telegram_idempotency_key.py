"""The Telegram webhook idempotency key must be scoped by chat.

A Telegram `message_id` is a per-chat sequential integer, not a global one. The key was built as
`str(message_id or f"tg_{chat_id}_{text_hash}")`, so whenever a message_id WAS present the chat
was dropped from the key entirely: two different conversations both sending their 5th message
produced the key "5", and the second was silently discarded as a duplicate of the first.

Measured before the fix: chat -100111 and chat -100222 with message_id 5 both derived "5".

The fix keys every message as `tg_<chat_id>_<message_id or text_hash>`, which preserves the two
properties the check exists for:
  - a redelivered update from Telegram is dropped (same chat, same message_id)
  - two distinct conversations never collide, even at the same message_id
"""
import hashlib
import io
import pathlib
import re

APP = pathlib.Path(__file__).resolve().parent.parent / "app.py"


def _key(chat_id, text, message_id):
    """The derivation used in app.py, kept here so the rule is testable without a webhook."""
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return f"tg_{chat_id}_{message_id or text_hash}"


def test_app_py_actually_uses_this_derivation():
    """The tests below use a copy of the derivation; this pins the copy to the real code.

    Without it every other test here would keep passing after app.py was changed back — a copy
    of a rule silently diverges from the rule. So read the shipped source and assert the shape:
    the chat id must appear in the key expression, and it must not be the chat-less form.
    """
    src = io.open(APP, encoding="utf-8").read()
    # Target the TELEGRAM assignment specifically. app.py also keys SMS idempotency with a
    # `msg_id = ...` line, so a bare `msg_id` regex pins the wrong one (it did, and the test
    # "passed" while checking the SMS path).
    match = re.search(r"^\s*msg_id\s*=\s*(.+tg_.+)$", src, re.M)
    assert match, (
        "the telegram idempotency key assignment (the one building a 'tg_' key) was not found "
        "in app.py — either it moved or the prefix changed"
    )
    expr = match.group(1)

    assert "chat_id" in expr, (
        "the telegram idempotency key no longer includes the chat id — two chats sending the "
        f"same message_id would collide again. Found: {expr.strip()}"
    )
    # The exact regression: wrapping the whole thing in str(message_id or ...) drops the chat
    # whenever a message_id is present, which is almost always.
    assert not re.match(r"str\(\s*extra\.get\(\s*['\"]message_id", expr), (
        "the key is built from message_id alone when one is present, so different chats "
        f"collide. Found: {expr.strip()}"
    )


def test_different_chats_do_not_collide_at_the_same_message_id():
    a = _key("-100111", "hello from chat A", 5)
    b = _key("-100222", "a totally different message", 5)
    assert a != b, (
        "two different chats sending their 5th message must not share an idempotency key; "
        "the second would be dropped as a duplicate of the first"
    )


def test_a_redelivered_update_is_still_deduplicated():
    """Same chat, same message_id — Telegram retrying — must be recognised as a duplicate."""
    assert _key("-100111", "text", 5) == _key("-100111", "text", 5)


def test_two_messages_in_one_chat_are_distinct():
    assert _key("-100111", "text", 5) != _key("-100111", "text", 6)


def test_the_fallback_path_still_separates_chats():
    """With no message_id the text hash identifies the message; the chat must still scope it."""
    assert _key("-100111", "same words", None) != _key("-100222", "same words", None)
    # And the same chat with the same text is still a duplicate.
    assert _key("-100111", "same words", None) == _key("-100111", "same words", None)


def test_the_chat_id_is_always_part_of_the_key():
    """The root cause in one assertion: the chat must never be absent from the key."""
    for message_id in (5, "5", None, 0):
        assert "-100111" in _key("-100111", "x", message_id), (
            f"chat id missing from the key for message_id={message_id!r}"
        )
