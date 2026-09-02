import logging
import os
import secrets
import threading
import time
from typing import Optional, Dict, Any
from state_store import _get_conn, check_and_record_event
from src.channels import get_channel

logger = logging.getLogger("worker")

_worker_thread: Optional[threading.Thread] = None
_stop_event = threading.Event()
_worker_lock = threading.Lock()

FALLBACK_REPLY = (
    "Thanks for reaching out! We received your message and an estimator will follow up with you shortly. "
    "Reply STOP to cancel."
)


def enqueue_inbound_turn(
    channel: str,
    user_number: str,
    incoming_msg: str,
    turn_id: Optional[str] = None,
) -> str:
    """Enqueue an inbound turn into outbound_messages for asynchronous processing.
    Returns the unique turn_id.
    """
    from state_store import _ensure_outbound_table
    _ensure_outbound_table()

    turn_id = turn_id or f"turn_{secrets.token_hex(8)}"
    conn = _get_conn()
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO outbound_messages (turn_id, channel, user_number, incoming_msg, status, created_at) "
            "VALUES (?, ?, ?, ?, 'pending', datetime('now'))",
            (turn_id, channel, user_number, incoming_msg)
        )
    logger.info(f"Enqueued inbound turn {turn_id} for {user_number} on {channel}")
    return turn_id


def process_one_turn(row: tuple) -> bool:
    """Process a single turn row from outbound_messages."""
    msg_id, turn_id, channel, user_number, incoming_msg, retry_count = row
    conn = _get_conn()
    now_ts = time.time()
    pid = os.getpid()

    # Mark as processing
    with conn:
        conn.execute(
            "UPDATE outbound_messages SET status = 'processing', started_at = ?, worker_pid = ? WHERE id = ?",
            (now_ts, pid, msg_id)
        )

    try:
        from ai_conversation import generate_response_sync
        from state_store import get_user_state, save_user_state

        user_data = get_user_state(user_number, channel=channel)
        context = user_data.get("context", "")
        lead_name = user_data.get("name", "")

        # Generate LLM response
        res = generate_response_sync(incoming_msg, context=context)
        reply_text = res.get("response") or FALLBACK_REPLY

        # Update context
        new_context = f"{context}\nUser: {incoming_msg}\nAssistant: {reply_text}".strip()
        save_user_state(user_number, {"name": lead_name, "context": new_context[-2000:]}, channel=channel)

        # Dispatch outbound message via appropriate channel adapter
        adapter = get_channel(channel)
        send_res = adapter.send_text(user_number, reply_text)
        logger.info(f"Worker delivered reply for turn {turn_id} to {user_number}: {send_res}")

        # Mark completed
        with conn:
            conn.execute(
                "UPDATE outbound_messages SET status = 'sent', sent_at = datetime('now'), body = ? WHERE id = ?",
                (reply_text, msg_id)
            )
        return True

    except Exception as e:
        logger.error(f"Worker failed processing turn {turn_id}: {e}")
        check_and_record_event(f"err_{turn_id}", "webhook_error", conn=conn)

        # Send graceful fallback reply
        try:
            adapter = get_channel(channel)
            adapter.send_text(user_number, FALLBACK_REPLY)
        except Exception as send_err:
            logger.error(f"Could not send fallback reply to {user_number}: {send_err}")

        with conn:
            conn.execute(
                "UPDATE outbound_messages SET status = 'failed', error_message = ?, retry_count = retry_count + 1 WHERE id = ?",
                (str(e), msg_id)
            )
        return False


def drain_queue(limit: int = 20) -> int:
    """Drain pending and timed-out processing rows from the outbound queue. Returns count processed."""
    from state_store import _ensure_outbound_table
    _ensure_outbound_table()

    conn = _get_conn()
    now_ts = time.time()
    stale_ts = now_ts - 300.0  # rows stuck >300s requeue

    # Requeue stale processing rows
    with conn:
        conn.execute(
            "UPDATE outbound_messages SET status = 'pending', started_at = NULL "
            "WHERE status = 'processing' AND started_at < ?",
            (stale_ts,)
        )

    rows = conn.execute(
        "SELECT id, turn_id, channel, user_number, incoming_msg, retry_count "
        "FROM outbound_messages WHERE status = 'pending' ORDER BY id ASC LIMIT ?",
        (limit,)
    ).fetchall()

    processed = 0
    for r in rows:
        if process_one_turn(r):
            processed += 1
    return processed


def _worker_loop():
    """Background polling loop for worker daemon thread."""
    logger.info("Outbound message worker started")
    while not _stop_event.is_set():
        try:
            count = drain_queue(limit=8)
            if count == 0:
                _stop_event.wait(0.2)
        except Exception as e:
            logger.error(f"Worker loop error: {e}")
            _stop_event.wait(1.0)
    logger.info("Outbound message worker stopped")


def start_worker():
    """Start the background worker thread if not already running."""
    global _worker_thread
    with _worker_lock:
        if _worker_thread is None or not _worker_thread.is_alive():
            _stop_event.clear()
            _worker_thread = threading.Thread(target=_worker_loop, daemon=True, name="T2B-OutboundWorker")
            _worker_thread.start()
            logger.info("Worker thread spawned")


def stop_worker():
    """Signal background worker to stop."""
    _stop_event.set()
    if _worker_thread and _worker_thread.is_alive():
        _worker_thread.join(timeout=2.0)
