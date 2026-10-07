import logging
import os
import re
import secrets
import threading
import time
from datetime import datetime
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
    Implements 3-layer ACK:
    - Layer 1: Webhook 200 fast ack
    - Layer 2: Instant template ACK (fire-and-forget <1s)
    - Layer 3: Deep pipeline reply
    - Merge-on-retry: Cancels/merges pending message if user texts again within window.
    """
    from state_store import _ensure_outbound_table
    _ensure_outbound_table()

    conn = _get_conn()

    # 1. Merge-on-retry: if a turn is already pending/processing before real reply sent, merge text
    pending = conn.execute(
        "SELECT id, turn_id, incoming_msg FROM outbound_messages "
        "WHERE user_number = ? AND status IN ('pending', 'processing') AND sent_at IS NULL "
        "ORDER BY id DESC LIMIT 1",
        (user_number,)
    ).fetchone()

    if pending:
        prev_id, prev_turn, prev_msg = pending
        merged_text = f"{prev_msg}\n{incoming_msg}".strip()
        with conn:
            conn.execute(
                "UPDATE outbound_messages SET incoming_msg = ?, created_at = datetime('now') WHERE id = ?",
                (merged_text, prev_id)
            )
        logger.info(f"Merged inbound retry for {user_number} into turn {prev_turn}")
        return prev_turn

    # 2. Check if lead is returning
    lead_row = conn.execute(
        "SELECT first_contact_at, is_returning FROM lead WHERE json_extract(lead_data, '$.phone') = ? OR lead_id = ?",
        (user_number, user_number)
    ).fetchone()
    is_returning = bool(lead_row and (lead_row[0] or lead_row[1]))

    ack_text = "Welcome back — still working on that roof?" if is_returning else "Got it! How big is the roof (sq ft) and how old is it?"

    # Enqueue Layer 2 ACK (fire-and-forget)
    ack_turn_id = f"ack_{secrets.token_hex(6)}"
    with conn:
        conn.execute(
            "INSERT INTO outbound_messages (turn_id, channel, user_number, incoming_msg, body, status, created_at, sent_at) "
            "VALUES (?, ?, ?, '', ?, 'sent', datetime('now'), datetime('now'))",
            (ack_turn_id, channel, user_number, ack_text)
        )
    def _send_ack():
        try:
            adapter = get_channel(channel)
            adapter.send_text(user_number, ack_text)
        except Exception as ack_err:
            logger.warning(f"Could not dispatch Layer 2 ACK to {user_number}: {ack_err}")

    threading.Thread(target=_send_ack, daemon=True, name="Layer2AckThread").start()

    # 3. Enqueue Layer 3 turn for pipeline processing
    #
    # `body` is supplied explicitly and empty. The column allowed NULL in the
    # original schema but an older revision made it NOT NULL with no default, and
    # INSERT OR IGNORE turns that violation into a SILENT no-op — no exception, no
    # row. Every deep-pipeline turn was therefore discarded and only the canned ack
    # ever reached the lead. state_store._ensure_outbound_table now migrates that
    # constraint away, and passing the column here means the enqueue works even
    # against a database that has not been migrated yet.
    turn_id = turn_id or f"turn_{secrets.token_hex(8)}"
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO outbound_messages (turn_id, channel, user_number, incoming_msg, body, status, created_at) "
            "VALUES (?, ?, ?, ?, '', 'pending', datetime('now'))",
            (turn_id, channel, user_number, incoming_msg)
        )
    created = conn.execute(
        "SELECT 1 FROM outbound_messages WHERE turn_id = ?", (turn_id,)
    ).fetchone()
    if not created:
        # Never report an enqueue that did not happen: the caller would go on to
        # tell the lead a reply is coming. This is the failure the silent INSERT
        # OR IGNORE used to hide.
        raise RuntimeError(f"turn {turn_id} was not enqueued for {user_number}")
    logger.info(f"Enqueued inbound turn {turn_id} for {user_number} on {channel}")
    return turn_id


# ── Contractor billing intents ──────────────────────────────────────────────
# `docs/integration-plan.json` specifies that a contractor texting a renewal
# ("buy") gets a Stripe payment link, and a scheduling request gets a booking
# link. That handling used to live in app.py's Twilio webhook; when the inbound
# path moved to this worker it was dropped, leaving `create_stripe_payment_link`
# and `get_calendly_booking_link` imported into app.py with zero callers — so a
# contractor could not start a payment at all, even though the Stripe webhook
# would happily credit one. verify/verify_8_9.py asserts this behaviour and was
# failing on it (and CI red on main).
#
# It lives here, not in the webhook, because the webhook's whole job now is a
# sub-second ack and the reply is produced asynchronously. Same contract as the
# removed block: an existing plan gets its renewal link, a number with no plan
# falls through untouched, and a failure to create the session says so rather
# than sending a broken message.
_BILLING_BUY_RE = re.compile(r"\b(renew|renewal|buy|purchase|upgrade|pay|payment|subscribe|credits?)\b", re.I)
_BILLING_SCHEDULE_RE = re.compile(r"\b(schedule|book|booking|call|appointment|calendly|demo)\b", re.I)


def _contractor_billing_reply(user_number: str, incoming_msg: str):
    """Reply for a contractor's billing intent, or None to fall through to the lead pipeline.

    Only fires for a number that already has a contractor subscription row, so a
    homeowner mid-qualification is never answered with a payment link.
    """
    try:
        from state_store import get_contractor_subscription_cached
        row = get_contractor_subscription_cached(user_number)
    except Exception as e:
        logger.warning(f"Billing intent check failed for {user_number}: {e}")
        return None

    if not row or not row[1]:
        return None

    contractor_id, plan_id = row[0], row[1]

    if _BILLING_BUY_RE.search(incoming_msg):
        from closing import create_stripe_payment_link
        payment_url = create_stripe_payment_link(plan_id=plan_id, contractor_id=contractor_id)
        if payment_url:
            return f"Here is your plan renewal link: {payment_url}"
        return (
            "I'm sorry, our payment system is temporarily unavailable. "
            "Please visit https://t2b.ai/pricing.html or contact support."
        )

    if _BILLING_SCHEDULE_RE.search(incoming_msg):
        from closing import get_calendly_booking_link
        email = ""
        try:
            from state_store import get_user_state
            email = (get_user_state(user_number, channel="sms") or {}).get("email", "")
        except Exception:
            pass
        return f"Perfect! Book a time here: {get_calendly_booking_link(user_number, email)}"

    return None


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
        from src.core.pipeline import run_inbound
        from state_store import get_user_state, save_user_state
        import json

        user_data = get_user_state(user_number, channel=channel)

        # A contractor's billing request is answered directly and never reaches the
        # lead pipeline: "renew" is not a roofing intent, so the classifier would
        # otherwise score it and reply as though a homeowner had texted. See
        # _contractor_billing_reply for why this exists at all.
        billing_reply = _contractor_billing_reply(user_number, incoming_msg)
        if billing_reply is not None:
            adapter = get_channel(channel)
            adapter.send_text(user_number, billing_reply)
            with conn:
                conn.execute(
                    "UPDATE outbound_messages SET status = 'sent', sent_at = datetime('now'), body = ? WHERE id = ?",
                    (billing_reply, msg_id)
                )
            logger.info(f"Worker delivered billing reply for turn {turn_id} to {user_number}")
            return True

        # ★ MACHINE ADMISSION CONTROL (owner 2026-09-28). The worker is where the real cost
        # lands — an LLM turn plus its judge — so this is the layer that must respect the
        # 80%/85% budget. "inbound_message" is the HIGHEST priority in the registry: someone
        # texted the business and is watching for the reply, so it is admitted ahead of every
        # batch job. The DB queue above decides ORDER of arrival; this decides whether the
        # machine can take the work at all.
        from resource_guard import budgeted as _budgeted
        with _budgeted("inbound_message"):
            pipeline_res = run_inbound(incoming_msg, lead_state=user_data)
        reply_text = pipeline_res.reply or FALLBACK_REPLY

        # Persist conversation turn and lead updates
        with conn:
            conn.execute(
                "INSERT INTO conversation_turn (turn_id, lead_id, channel, direction, content, intent, extraction_json, created_at) "
                "VALUES (?, ?, ?, 'inbound', ?, ?, ?, datetime('now'))",
                (turn_id, user_number, channel, incoming_msg, pipeline_res.intent.value, pipeline_res.extraction.model_dump_json())
            )
            conn.execute(
                "UPDATE lead SET quality_score = ?, score = ?, score_json = ?, extraction_json = ?, needs_human_review = ? "
                "WHERE json_extract(lead_data, '$.phone') = ? OR lead_id = ?",
                (pipeline_res.score, pipeline_res.score, json.dumps(pipeline_res.factors), pipeline_res.extraction.model_dump_json(),
                 1 if pipeline_res.needs_human_review else 0, user_number, user_number)
            )

        # Dispatch outbound message via channel adapter
        adapter = get_channel(channel)
        send_res = adapter.send_text(user_number, reply_text)
        logger.info(f"Worker delivered reply for turn {turn_id} to {user_number}: {send_res}")

        # A send can come back without having sent anything: quiet hours DEFERS it, an
        # opt-out REFUSES it, a failed session returns 'failed'. Marking all of those
        # 'sent' discarded the reply permanently — the lead was told a roofer would be
        # in touch and then nothing was ever attempted again. Only a real delivery
        # closes the row; everything else is rescheduled or closed honestly.
        outcome = (send_res or {}).get("status", "")
        if outcome == "deferred_quiet_hours":
            from src.channels.sms import next_send_window
            retry_at = next_send_window(user_number)
            with conn:
                conn.execute(
                    "UPDATE outbound_messages SET status = 'pending', next_attempt_at = ?, "
                    "error_message = ? WHERE id = ?",
                    (retry_at, "deferred: outside TCPA quiet hours", msg_id)
                )
            logger.info(f"Reply for turn {turn_id} deferred to {datetime.fromtimestamp(retry_at):%Y-%m-%d %H:%M} local")
            return True
        if outcome in ("refused_optout",):
            with conn:
                conn.execute(
                    "UPDATE outbound_messages SET status = 'failed', error_message = ? WHERE id = ?",
                    (f"not sent: {outcome}", msg_id)
                )
            return True
        if outcome == "failed":
            with conn:
                conn.execute(
                    "UPDATE outbound_messages SET status = 'failed', error_message = ?, "
                    "retry_count = retry_count + 1 WHERE id = ?",
                    ((send_res or {}).get("error", "send failed")[:500], msg_id)
                )
            return True

        with conn:
            conn.execute(
                "UPDATE outbound_messages SET status = 'sent', sent_at = datetime('now'), body = ? WHERE id = ?",
                (reply_text, msg_id)
            )
        return True

    except Exception as pipe_err:
        logger.warning(f"Pipeline v2 processing failed for turn {turn_id}: {pipe_err}. Falling back to legacy generate_response_sync.")
        try:
            from ai_conversation import generate_response_sync
            from state_store import get_user_state, save_user_state

            user_data = get_user_state(user_number, channel=channel)
            context = user_data.get("context", "")
            lead_name = user_data.get("name", "")

            res = generate_response_sync(incoming_msg, context=context)
            reply_text = res.get("response") or FALLBACK_REPLY

            new_context = f"{context}\nUser: {incoming_msg}\nAssistant: {reply_text}".strip()
            # A persist failure here is NOT fatal to the reply, but it is fatal to
            # the conversation: the user gets a sensible answer while the next
            # webhook sees stale context. Say so explicitly rather than letting a
            # generic handler swallow it — the original block warned for exactly
            # this reason and the warning was lost in the move to the worker.
            try:
                save_user_state(user_number, {"name": lead_name, "context": new_context[-2000:]}, channel=channel)
            except Exception as state_err:
                logger.error(
                    f"CRITICAL: Failed to persist state for {user_number}: {state_err}. "
                    "User received a valid reply but conversation context is NOT persisted. "
                    "Next webhook call will see stale state."
                )

            adapter = get_channel(channel)
            adapter.send_text(user_number, reply_text)

            with conn:
                conn.execute(
                    "UPDATE outbound_messages SET status = 'sent', sent_at = datetime('now'), body = ? WHERE id = ?",
                    (reply_text, msg_id)
                )
            return True

        except Exception as e:
            logger.error(f"Worker failed processing turn {turn_id}: {e}")
            check_and_record_event(f"err_{turn_id}", "webhook_error", conn=conn)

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

    # Only pick up rows that are due. A message deferred for quiet hours carries a
    # next_attempt_at in the future and must wait, not be retried in a hot loop.
    rows = conn.execute(
        "SELECT id, turn_id, channel, user_number, incoming_msg, retry_count "
        "FROM outbound_messages WHERE status = 'pending' "
        "AND (next_attempt_at IS NULL OR next_attempt_at <= ?) ORDER BY id ASC LIMIT ?",
        (now_ts, limit)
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
