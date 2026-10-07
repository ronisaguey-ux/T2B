"""A deferred or failed send must not be recorded as delivered.

`process_one_turn` called `adapter.send_text(...)` and then unconditionally marked the
row 'sent'. The send result can carry `deferred_quiet_hours` (outside TCPA hours),
`refused_optout`, or `failed` — none of which sent anything. Marking those 'sent'
discarded the reply permanently: there was no retry, so an after-hours lead was told
a roofer would be in touch and then nothing ever happened.

These tests pin the reschedule and the honest terminal states.
"""
import time

import pytest

import state_store
import worker


@pytest.fixture
def queued(monkeypatch):
    """One pending turn row, and a send that we control."""
    conn = state_store._get_conn()
    conn.execute(
        "INSERT INTO outbound_messages (turn_id, channel, user_number, incoming_msg, body, status, created_at) "
        "VALUES ('turn_retry_1', 'sms', '+12125551234', 'my roof leaks', '', 'pending', datetime('now'))"
    )
    conn.commit()
    row = conn.execute(
        "SELECT id, turn_id, channel, user_number, incoming_msg, retry_count "
        "FROM outbound_messages WHERE turn_id = 'turn_retry_1'"
    ).fetchone()
    return row


class _Adapter:
    def __init__(self, result):
        self._result = result
        self.sent = []

    def send_text(self, to, text):
        self.sent.append((to, text))
        return self._result


def _stub_pipeline(monkeypatch, reply="hello there"):
    class _Res:
        def __init__(self):
            from src.core.schemas import LeadExtraction, Intent
            self.intent = Intent.LEAK
            self.extraction = LeadExtraction()
            self.score = 40
            self.score_band = "warm"
            self.factors = []
            self.reply = reply
            self.confidence = 0.9
            self.needs_human_review = False
            self.status = "ok"
    import src.core.pipeline as p
    monkeypatch.setattr(p, "run_inbound", lambda *a, **k: _Res())


def test_a_deferred_send_is_rescheduled_not_marked_sent(monkeypatch, queued):
    _stub_pipeline(monkeypatch)
    adapter = _Adapter({"status": "deferred_quiet_hours", "deferred": True})
    monkeypatch.setattr(worker, "get_channel", lambda ch: adapter)
    # Pin the next legal window rather than depending on when the suite runs: outside
    # business hours the real function returns "now", and the assertion below would be
    # measuring the clock instead of the worker.
    future = time.time() + 9 * 3600
    monkeypatch.setattr("src.channels.sms.next_send_window", lambda *a, **k: future)

    worker.process_one_turn(queued)

    row = state_store._get_conn().execute(
        "SELECT status, next_attempt_at FROM outbound_messages WHERE turn_id = 'turn_retry_1'"
    ).fetchone()
    assert row[0] == "pending", "a deferred message was closed as sent and lost"
    assert row[1] == pytest.approx(future), "no future retry time was set"


def test_a_deferred_row_is_not_retried_before_its_time(monkeypatch, queued):
    """The queue must respect next_attempt_at, or it spins on a deferred message."""
    conn = state_store._get_conn()
    conn.execute(
        "UPDATE outbound_messages SET status = 'pending', next_attempt_at = ? WHERE turn_id = 'turn_retry_1'",
        (time.time() + 3600,),
    )
    conn.commit()
    processed = worker.drain_queue(limit=10)
    assert processed == 0, "a message deferred for an hour was picked up immediately"


def test_a_failed_send_is_recorded_as_failed_with_the_reason(monkeypatch, queued):
    _stub_pipeline(monkeypatch)
    adapter = _Adapter({"status": "failed", "error": "twilio 500"})
    monkeypatch.setattr(worker, "get_channel", lambda ch: adapter)

    worker.process_one_turn(queued)

    row = state_store._get_conn().execute(
        "SELECT status, error_message, retry_count FROM outbound_messages WHERE turn_id = 'turn_retry_1'"
    ).fetchone()
    assert row[0] == "failed"
    assert "twilio 500" in (row[1] or "")
    assert row[2] == 1


def test_an_optout_refusal_is_terminal(monkeypatch, queued):
    _stub_pipeline(monkeypatch)
    adapter = _Adapter({"status": "refused_optout", "error": "opted out"})
    monkeypatch.setattr(worker, "get_channel", lambda ch: adapter)

    worker.process_one_turn(queued)

    row = state_store._get_conn().execute(
        "SELECT status FROM outbound_messages WHERE turn_id = 'turn_retry_1'"
    ).fetchone()
    assert row[0] == "failed"


def test_a_real_send_is_still_marked_sent(monkeypatch, queued):
    _stub_pipeline(monkeypatch, reply="we can help")
    adapter = _Adapter({"sid": "SM123", "status": "queued"})
    monkeypatch.setattr(worker, "get_channel", lambda ch: adapter)

    worker.process_one_turn(queued)

    row = state_store._get_conn().execute(
        "SELECT status, body FROM outbound_messages WHERE turn_id = 'turn_retry_1'"
    ).fetchone()
    assert row[0] == "sent"
    assert row[1] == "we can help"
