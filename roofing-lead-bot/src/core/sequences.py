import json
import logging
import secrets
import sqlite3
from typing import Optional, Dict, Any, List
from state_store import _get_conn
from src.channels.sms import is_quiet_hours
from src.channels import get_channel
from free_tier import TenantBudgetManager

logger = logging.getLogger("core.sequences")

# Sequences definition (research/08 §sequences)
SEQUENCE_STEPS = {
    "S0": {
        "delay_days": 0,
        "name": "Instant Ack",
        "content": "Thanks for contacting T2B Engine! We're reviewing your roofing details right now.",
    },
    "S1": {
        "delay_days": 1,
        "name": "Day 1 Quote Summary",
        "content": "Hi! Following up on your roofing inquiry with T2B Engine. We're assembling your preliminary project summary. Do you have any photos or specific areas you'd like us to focus on?",
    },
    "S2": {
        "delay_days": 2,
        "name": "Day 2 Financing Message",
        "content": "Quick update on your roofing project: We offer flexible 0% financing options and storm insurance assistance. Reply YES if you'd like details.",
    },
    "S3": {
        "delay_days": 3,
        "name": "Day 3 Assumptive Inspection",
        "content": "We have an estimator in your area this week. Would Tuesday at 10 AM or Thursday at 2 PM work better for a quick 15-minute roof inspection?",
    },
    "S4": {
        "delay_days": 7,
        "name": "Day 7 Confirm",
        "content": "Just checking in to see if you still need your roof evaluated. Let us know if you'd like us to hold your inspection slot.",
    },
    "S5": {
        "delay_days": 14,
        "name": "Day 14 Close",
        "content": "Final follow-up from T2B Engine: We're closing out pending inspection files for this month. If you still need help, reply anytime. Reply STOP to cancel.",
    },
    "d45": {
        "delay_days": 45,
        "name": "Day 45 Value Re-engage",
        "content": "Hello from T2B Engine! With weather changes ahead, wanted to check if your roof is holding up well or if you need a seasonal checkup.",
    },
}


def start_sequence(lead_id: str, sequence_id: str = "default_roofing") -> Optional[str]:
    """Start an automated sequence for a lead.
    Consent-gated: Returns None if lead has no consent_at record.
    """
    conn = _get_conn()
    row = conn.execute(
        "SELECT consent_at, optout_at, phone_e164, lead_data FROM lead WHERE lead_id = ?",
        (lead_id,)
    ).fetchone()

    if not row:
        logger.warning(f"Cannot start sequence: lead {lead_id} not found")
        return None

    consent_at, optout_at, phone_e164, lead_data_str = row

    # AUTHZ-VULN-01 pairing: consent may arrive two ways.
    #
    # `lead.consent_at` is set when an authenticated (tenant-scoped) caller
    # records consent. The PUBLIC consent form cannot set it — it has no tenant
    # to scope by, and doing so unscoped is what let an anonymous POST stamp
    # consent across every tenant. That form writes consent_record instead, so
    # the send gate has to consult it or a genuine opt-in would be ignored.
    #
    # Keyed by phone, which is also the correct TCPA semantic: consent belongs
    # to the person holding the phone, not to one tenant's copy of their row.
    # The lead's number lives in phone_e164 OR in lead_data.phone depending on how
    # it was ingested, and consent.py normalises to E.164 from the same two
    # places. Falling back only to phone_e164 would miss every lead whose number
    # arrived via the JSON payload — caught by test_tcpa_compliance, which seeds
    # exactly that shape.
    lookup_phone = phone_e164
    if not lookup_phone and lead_data_str:
        try:
            lookup_phone = (json.loads(lead_data_str) or {}).get("phone") or None
        except (ValueError, TypeError):
            lookup_phone = None

    if not consent_at and lookup_phone:
        try:
            rec = conn.execute(
                "SELECT 1 FROM consent_record WHERE phone = ? LIMIT 1", (lookup_phone,)
            ).fetchone()
        except sqlite3.Error:
            rec = None
        if rec:
            consent_at = "consent_record"

    if not consent_at or optout_at:
        logger.info(f"Refusing sequence start for lead {lead_id}: consent_at={consent_at}, optout_at={optout_at}")
        return None

    run_id = f"seq_{secrets.token_hex(6)}"
    try:
        with conn:
            conn.execute(
                "INSERT INTO sequence_run (run_id, lead_id, sequence_id, status, current_step, started_at, updated_at) "
                "VALUES (?, ?, ?, 'active', 0, datetime('now'), datetime('now'))",
                (run_id, lead_id, sequence_id)
            )
            conn.execute(
                "UPDATE lead SET sequence_id = ?, sequence_state = 'active', sequence_step = 0 WHERE lead_id = ?",
                (sequence_id, lead_id)
            )
        logger.info(f"Started sequence {sequence_id} (run {run_id}) for lead {lead_id}")
        return run_id
    except Exception as e:
        logger.error(f"Failed to start sequence for lead {lead_id}: {e}")
        return None


def handle_lead_reply(lead_id: str, reply_text: str) -> None:
    """STOP-ON-REPLY: Pause or complete active sequence upon human reply."""
    conn = _get_conn()
    text_lower = reply_text.lower()

    if any(phrase in text_lower for phrase in ("booked someone", "went with another", "hired someone", "already fixed")):
        status = "completed"
    elif any(phrase in text_lower for phrase in ("not ready", "later", "next month")):
        status = "paused"
    else:
        # Any human reply pauses automated sequence
        status = "paused"

    with conn:
        conn.execute(
            "UPDATE sequence_run SET status = ?, updated_at = datetime('now') WHERE lead_id = ? AND status = 'active'",
            (status, lead_id)
        )
        conn.execute(
            "UPDATE lead SET sequence_state = ?, last_contact_at = datetime('now') WHERE lead_id = ?",
            (status, lead_id)
        )
    logger.info(f"Sequence for lead {lead_id} updated to {status} due to incoming reply")


def execute_sequence_step(run_id: str, step_name: str, channel: str = "sms") -> bool:
    """Execute a single sequence step safely.
    Checks quiet hours and enforces UNIQUE(run_id, step) crash-safety.
    """
    conn = _get_conn()
    row = conn.execute(
        """SELECT r.lead_id, r.status, l.optout_at, l.phone_e164, l.lead_data, l.last_contact_at, r.started_at, l.tenant_id
           FROM sequence_run r
           JOIN lead l ON r.lead_id = l.lead_id
           WHERE r.run_id = ?""",
        (run_id,)
    ).fetchone()

    if not row:
        return False

    lead_id, status, optout_at, phone, lead_data_str, last_contact, started_at, lead_tenant = row

    if status != "active" or optout_at:
        return False

    # Stop-on-reply check: if user contacted after sequence started, stop
    if last_contact and started_at and last_contact > started_at:
        handle_lead_reply(lead_id, "incoming reply check")
        return False

    if not phone:
        try:
            import json
            data = json.loads(lead_data_str or "{}")
            phone = data.get("phone") or data.get("phone_number")
        except Exception:
            pass

    if not phone:
        return False

    # Quiet hours check at scheduler
    if channel == "sms" and is_quiet_hours(phone):
        logger.info(f"Deferring sequence step {step_name} for {phone}: quiet hours active")
        return False

    step_info = SEQUENCE_STEPS.get(step_name)
    if not step_info:
        return False

    event_id = f"evt_{secrets.token_hex(6)}"
    step_num = list(SEQUENCE_STEPS.keys()).index(step_name)

    # Crash-safe insert: UNIQUE(run_id, step)
    try:
        with conn:
            conn.execute(
                "INSERT INTO sequence_event (event_id, run_id, step, action, status, executed_at) "
                "VALUES (?, ?, ?, ?, 'sent', datetime('now'))",
                (event_id, run_id, step_num, step_name)
            )
    except sqlite3.IntegrityError:
        logger.info(f"Sequence step {step_name} already executed for run {run_id} — skipping double send")
        return False

    # Outbound-spend gate. The scheduler sends sequence SMS on a background
    # loop with no HTTP request in front of it, so the per-request limiter and
    # the webhook's TenantBudgetManager checks never run for this path. Without
    # this, a sequence is an unbounded Twilio bill. Same three-layer shape as
    # the inbound webhook: per-tenant LLM, per-tenant channel, platform ceiling.
    tenant_key = lead_tenant or f"anon:{phone}"
    ok_tok, _retry_tok = TenantBudgetManager.check_and_consume_llm_tokens(
        tenant_key, estimated_tokens=1000
    )
    ok_ch, _retry_ch = TenantBudgetManager.check_and_consume_channel_budget(
        tenant_key, channel
    )
    ok_plat = True
    if ok_tok and ok_ch:
        ok_plat, _retry_plat = TenantBudgetManager.check_and_consume_platform_budget(
            estimated_tokens=1000
        )
    if not (ok_tok and ok_ch and ok_plat):
        logger.warning(
            "Sequence step %s refused for %s: tenant_llm=%s tenant_channel=%s platform=%s",
            step_name, tenant_key, ok_tok, ok_ch, ok_plat,
        )
        # Undo the crash-safe marker: the row above already claims status='sent',
        # and UNIQUE(run_id, step) would otherwise block this step for the rest
        # of the run even though nothing left the building. A budget refusal
        # must be retryable, not a permanent hole in the sequence.
        try:
            with conn:
                conn.execute("DELETE FROM sequence_event WHERE event_id = ?", (event_id,))
        except sqlite3.Error:
            logger.warning("Could not roll back sequence_event %s after budget refusal", event_id)
        return False

    # Dispatch outbound message via channel adapter
    try:
        adapter = get_channel(channel)
        adapter.send_text(phone, step_info["content"])
        with conn:
            conn.execute(
                "UPDATE sequence_run SET current_step = ?, updated_at = datetime('now') WHERE run_id = ?",
                (step_num, run_id)
            )
            conn.execute(
                "UPDATE lead SET sequence_step = ? WHERE lead_id = ?",
                (step_num, lead_id)
            )
        logger.info(f"Dispatched sequence step {step_name} to {phone}")
        return True
    except Exception as e:
        logger.error(f"Failed to dispatch sequence step {step_name} to {phone}: {e}")
        return False
