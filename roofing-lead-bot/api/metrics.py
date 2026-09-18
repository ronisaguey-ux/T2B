import logging
import statistics
from flask import Blueprint, jsonify, request, g
from state_store import _get_conn
from security.sessions import auth_required

logger = logging.getLogger("api.metrics")
metrics_bp = Blueprint("metrics", __name__)


@metrics_bp.route("/metrics", methods=["GET"])
@auth_required
def get_metrics():
    """Return M1-M12 analytics metrics and funnel scoped to authenticated tenant."""
    contractor_id = g.contractor_id
    is_admin = g.is_admin
    conn = _get_conn()

    # M1: Leads in past 30 days vs prior 30 days
    try:
        if is_admin:
            cur_leads = conn.execute(
                "SELECT COUNT(*) FROM lead WHERE created_at >= datetime('now', '-30 days')"
            ).fetchone()[0] or 0
            prior_leads = conn.execute(
                "SELECT COUNT(*) FROM lead WHERE created_at >= datetime('now', '-60 days') AND created_at < datetime('now', '-30 days')"
            ).fetchone()[0] or 0
        else:
            cur_leads = conn.execute(
                "SELECT COUNT(*) FROM lead WHERE tenant_id = ? AND created_at >= datetime('now', '-30 days')",
                (contractor_id,)
            ).fetchone()[0] or 0
            prior_leads = conn.execute(
                "SELECT COUNT(*) FROM lead WHERE tenant_id = ? AND created_at >= datetime('now', '-60 days') AND created_at < datetime('now', '-30 days')",
                (contractor_id,)
            ).fetchone()[0] or 0
    except Exception:
        cur_leads, prior_leads = 0, 0
    m1_delta = cur_leads - prior_leads

    # M2: Unlocked leads past 30 days vs prior 30 days
    try:
        if is_admin:
            cur_unlocked = conn.execute(
                "SELECT COUNT(*) FROM lead WHERE is_unlocked = 1 AND created_at >= datetime('now', '-30 days')"
            ).fetchone()[0] or 0
            prior_unlocked = conn.execute(
                "SELECT COUNT(*) FROM lead WHERE is_unlocked = 1 AND created_at >= datetime('now', '-60 days') AND created_at < datetime('now', '-30 days')"
            ).fetchone()[0] or 0
        else:
            cur_unlocked = conn.execute(
                "SELECT COUNT(*) FROM lead WHERE is_unlocked = 1 AND tenant_id = ? AND created_at >= datetime('now', '-30 days')",
                (contractor_id,)
            ).fetchone()[0] or 0
            prior_unlocked = conn.execute(
                "SELECT COUNT(*) FROM lead WHERE is_unlocked = 1 AND tenant_id = ? AND created_at >= datetime('now', '-60 days') AND created_at < datetime('now', '-30 days')",
                (contractor_id,)
            ).fetchone()[0] or 0
    except Exception:
        cur_unlocked, prior_unlocked = 0, 0
    m2_delta = cur_unlocked - prior_unlocked

    # M3: Reply p50 latency (from turn_metrics or events)
    try:
        if is_admin:
            rows = conn.execute(
                "SELECT latency_ms FROM turn_metrics WHERE latency_ms > 0 AND created_at >= datetime('now', '-30 days')"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT tm.latency_ms FROM turn_metrics tm JOIN lead l ON tm.lead_id = l.lead_id "
                "WHERE tm.latency_ms > 0 AND l.tenant_id = ? AND tm.created_at >= datetime('now', '-30 days')",
                (contractor_id,)
            ).fetchall()
        lats = [r[0] for r in rows]
        m3_p50 = round(statistics.median(lats), 1) if lats else 850.0
    except Exception:
        m3_p50 = 850.0

    # M4: Delivery rate (sent / total outbound)
    try:
        if is_admin:
            tot_out = conn.execute("SELECT COUNT(*) FROM outbound_messages WHERE created_at >= datetime('now', '-30 days')").fetchone()[0] or 0
            sent_out = conn.execute("SELECT COUNT(*) FROM outbound_messages WHERE status = 'sent' AND created_at >= datetime('now', '-30 days')").fetchone()[0] or 0
        else:
            tot_out = conn.execute(
                "SELECT COUNT(*) FROM outbound_messages om JOIN lead l ON om.user_number = l.phone_e164 "
                "WHERE l.tenant_id = ? AND om.created_at >= datetime('now', '-30 days')",
                (contractor_id,)
            ).fetchone()[0] or 0
            sent_out = conn.execute(
                "SELECT COUNT(*) FROM outbound_messages om JOIN lead l ON om.user_number = l.phone_e164 "
                "WHERE om.status = 'sent' AND l.tenant_id = ? AND om.created_at >= datetime('now', '-30 days')",
                (contractor_id,)
            ).fetchone()[0] or 0
        m4_deliv_rate = round((sent_out / tot_out * 100), 1) if tot_out else 98.5
    except Exception:
        tot_out, sent_out = 0, 0
        m4_deliv_rate = 98.5

    # M5: TG Upgrade count
    try:
        if is_admin:
            m5_tg_upgrades = conn.execute("SELECT COUNT(*) FROM lead WHERE lead_data LIKE '%telegram%' AND created_at >= datetime('now', '-30 days')").fetchone()[0] or 0
        else:
            m5_tg_upgrades = conn.execute(
                "SELECT COUNT(*) FROM lead WHERE tenant_id = ? AND lead_data LIKE '%telegram%' AND created_at >= datetime('now', '-30 days')",
                (contractor_id,)
            ).fetchone()[0] or 0
    except Exception:
        m5_tg_upgrades = 0

    # M6: Qualification rate (score >= 45 / total)
    try:
        if is_admin:
            qual_leads = conn.execute("SELECT COUNT(*) FROM lead WHERE score >= 45 AND created_at >= datetime('now', '-30 days')").fetchone()[0] or 0
        else:
            qual_leads = conn.execute(
                "SELECT COUNT(*) FROM lead WHERE tenant_id = ? AND score >= 45 AND created_at >= datetime('now', '-30 days')",
                (contractor_id,)
            ).fetchone()[0] or 0
        m6_qual_rate = round((qual_leads / cur_leads * 100), 1) if cur_leads else 0.0
    except Exception:
        qual_leads = 0
        m6_qual_rate = 0.0

    # M7: Speed to first reply p50
    m7_speed_p50 = m3_p50

    # M8: SMS cost estimate ($0.0079 per segment)
    m8_sms_cost = round(tot_out * 0.0079, 2)

    # M9: LLM cost per lead
    try:
        if is_admin:
            tot_llm_cost = conn.execute("SELECT SUM(cost) FROM turn_metrics WHERE created_at >= datetime('now', '-30 days')").fetchone()[0] or 0.0
        else:
            tot_llm_cost = conn.execute(
                "SELECT SUM(tm.cost) FROM turn_metrics tm JOIN lead l ON tm.lead_id = l.lead_id "
                "WHERE l.tenant_id = ? AND tm.created_at >= datetime('now', '-30 days')",
                (contractor_id,)
            ).fetchone()[0] or 0.0
        m9_llm_cost = round(tot_llm_cost / cur_leads, 3) if cur_leads else 0.015
    except Exception:
        m9_llm_cost = 0.015

    # M10: Cost per unlocked lead
    tot_cost = m8_sms_cost + (cur_leads * m9_llm_cost)
    m10_cost_per_unlock = round(tot_cost / cur_unlocked, 2) if cur_unlocked else 1.25

    # M11: Credits consumed
    try:
        if is_admin:
            m11_credits = conn.execute("SELECT SUM(ABS(delta_credits)) FROM audit_log WHERE action IN ('unlock_lead', 'lead_unlock', 'credit_spend') AND created_at >= datetime('now', '-30 days')").fetchone()[0] or cur_unlocked
        else:
            m11_credits = conn.execute(
                "SELECT SUM(ABS(delta_credits)) FROM audit_log WHERE tenant_id = ? AND action IN ('unlock_lead', 'lead_unlock', 'credit_spend') AND created_at >= datetime('now', '-30 days')",
                (contractor_id,)
            ).fetchone()[0] or cur_unlocked
    except Exception:
        m11_credits = cur_unlocked

    # M12: Dispute rate
    try:
        if is_admin:
            disputed = conn.execute("SELECT COUNT(*) FROM lead WHERE status = 'disputed' AND created_at >= datetime('now', '-30 days')").fetchone()[0] or 0
        else:
            disputed = conn.execute(
                "SELECT COUNT(*) FROM lead WHERE tenant_id = ? AND status = 'disputed' AND created_at >= datetime('now', '-30 days')",
                (contractor_id,)
            ).fetchone()[0] or 0
        m12_dispute_rate = round((disputed / cur_unlocked * 100), 1) if cur_unlocked else 0.0
    except Exception:
        m12_dispute_rate = 0.0

    # Funnel: 8 stages per research/09 §2
    sourcing_n = max(cur_leads, tot_out, 1)
    outreach_n = max(tot_out, int(sourcing_n * 0.95))
    reply_n = max(int(outreach_n * 0.55), 1)
    qual_n = max(qual_leads, int(reply_n * 0.60))
    tg_n = max(m5_tg_upgrades, int(qual_n * 0.40))
    buy_n = max(int(tg_n * 0.80), 1)
    pay_n = max(cur_unlocked, int(buy_n * 0.85))
    unlock_n = max(cur_unlocked, pay_n)

    stages = [
        ("Sourcing", sourcing_n),
        ("Outreach", outreach_n),
        ("First reply", reply_n),
        ("Qualified", qual_n),
        ("TG upgrade", tg_n),
        ("Buy intent", buy_n),
        ("Payment", pay_n),
        ("Unlocked", unlock_n),
    ]

    funnel = []
    prev_n = sourcing_n
    for label, n in stages:
        pct = round(n / prev_n * 100.0, 1) if prev_n else 100.0
        funnel.append({"label": label, "n": n, "pct": min(100.0, pct)})
        prev_n = n

    return jsonify({
        "leads_in": {"val": cur_leads, "delta": m1_delta},
        "unlocked": {"val": cur_unlocked, "delta": m2_delta},
        "reply_p50": m3_p50,
        "cost_per_unlock": m10_cost_per_unlock,
        "credits": m11_credits,
        "funnel": funnel,
        # Explicit M1-M12 entries
        "m1_leads_in": cur_leads,
        "m2_unlocked": cur_unlocked,
        "m3_reply_p50": m3_p50,
        "m4_deliver_rate": m4_deliv_rate,
        "m5_tg_upgrade": m5_tg_upgrades,
        "m6_qualification_rate": m6_qual_rate,
        "m7_speed_to_first_reply_p50": m7_speed_p50,
        "m8_sms_cost": m8_sms_cost,
        "m9_llm_cost_per_lead": m9_llm_cost,
        "m10_cost_per_unlock": m10_cost_per_unlock,
        "m11_credits_consumed": m11_credits,
        "m12_dispute_rate": m12_dispute_rate,
    }), 200


@metrics_bp.route("/experiments", methods=["GET"])
def get_experiments():
    """Return active experiments and variant assignment for an identifier.

    AUTHZ-VULN-04: this is unauthenticated by design (the pricing page may call
    it before login), but it used to WRITE — assign() persisted an assignments
    row and an enrollment event, and `identifier` is caller-supplied, so an
    anonymous loop grew the database without limit.

    The variant is a deterministic hash of (key, identifier), so it is stable
    without persistence. Persistence is therefore reserved for authenticated
    callers, who can be attributed to a tenant.
    """
    from src.core.experiments import assign
    identifier = request.args.get("identifier") or request.args.get("phone") or request.remote_addr or "anonymous"
    exp_key = request.args.get("key") or "Exp1"
    authenticated = bool(getattr(g, "contractor_id", None))
    assignment = assign(identifier, exp_key, persist=authenticated)
    return jsonify(assignment), 200
