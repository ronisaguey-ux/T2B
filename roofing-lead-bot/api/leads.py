import io
import json
import logging
import uuid
import time
from flask import Blueprint, Response, request, jsonify, g
from security.sessions import auth_required
from security.csrf import csrf_protect
from state_store import _get_conn
from delivery import export_leads, mime_for

logger = logging.getLogger("api.leads")
leads_bp = Blueprint("leads", __name__)


def _lead_data_to_export(lead_data: dict) -> dict:
    """Map a stored lead_data blob to the delivery column shape.

    lead_data is free-form JSON: person-centric rows carry phone/email/contact/
    company; company-centric rows (from the Overture source) carry
    phone_number/company_domain/website/address. Both must serialize into one
    spreadsheet, so the delivery module's columns are fed from whichever aliases
    are present. Unknown fields are simply not present in the export.
    """
    def pick(*keys):
        for k in keys:
            v = lead_data.get(k)
            if v not in (None, ""):
                return v
        return ""

    contact = pick("contact", "name", "full_name")
    first_name = lead_data.get("first_name", "")
    last_name = lead_data.get("last_name", "")
    # A single "contact" string is a full name; split on first space.
    if not first_name and not last_name and " " in contact:
        parts = contact.split(" ", 1)
        first_name, last_name = parts[0], parts[1]

    return {
        "company": pick("company", "business_name", "name"),
        "first_name": first_name,
        "last_name": last_name,
        "title": pick("title", "role"),
        "phone_number": pick("phone_number", "phone"),
        "email": pick("email"),
        "company_domain": pick("company_domain", "domain"),
        "website": pick("website", "url"),
        "address": pick("address"),
        "city": pick("city"),
        "state": pick("state"),
        "zip": pick("zip", "zip_code", "postal_code"),
        "category": pick("category", "vertical", "service"),
        "source": pick("source", "source_id"),
    }


def mask_phone(phone: str) -> str:
    """Mask phone number for locked leads teaser view (e.g. +19545551234 -> +1•••1234)."""
    if not phone:
        return "•••"
    s = str(phone).strip()
    if len(s) <= 4:
        return "•••" + s[-2:]
    return f"{s[:2]}•••{s[-4:]}"


def mask_email(email: str) -> str:
    """Mask email for locked leads."""
    if not email or "@" not in email:
        return "•••@•••.com"
    parts = email.split("@", 1)
    name = parts[0]
    return f"{name[0]}•••@{parts[1]}"


def mask_name(name: str) -> str:
    """Mask full name (e.g. David Miller -> D. Miller)."""
    if not name:
        return "Anonymous Lead"
    parts = name.split()
    if len(parts) > 1:
        return f"{parts[0][0]}. {' '.join(parts[1:])}"
    return name


def format_lead_payload(row, is_unlocked_bool: bool) -> dict:
    lid, tid, vert, raw_data, score, status, tier, created_at, unlocked = row[:9]
    try:
        data = json.loads(raw_data) if isinstance(raw_data, str) else (raw_data or {})
    except Exception:
        data = {"details": raw_data}

    if is_unlocked_bool:
        return {
            "lead_id": lid,
            "tenant_id": tid,
            "vertical": vert,
            "quality_score": score,
            "status": status,
            "price_tier": tier,
            "created_at": created_at,
            "is_unlocked": True,
            "lead_data": data,
            "phone": data.get("phone", ""),
            "email": data.get("email", ""),
            "contact": data.get("contact", ""),
            "company": data.get("company", ""),
            "service": data.get("service", ""),
            "urgency": data.get("urgency", "Standard"),
        }
    else:
        # Masked teaser view (Paywall Protected)
        return {
            "lead_id": lid,
            "tenant_id": tid,
            "vertical": vert,
            "quality_score": score,
            "status": status,
            "price_tier": tier,
            "created_at": created_at,
            "is_unlocked": False,
            "phone": mask_phone(data.get("phone", "")),
            "email": mask_email(data.get("email", "")),
            "contact": mask_name(data.get("contact", "")),
            "company": data.get("company", "Verified Commercial Entity"),
            "service": data.get("service", ""),
            "urgency": data.get("urgency", "Standard"),
            "teaser": True,
        }


@leads_bp.route("/leads", methods=["GET"])
@auth_required
def list_leads():
    contractor_id = g.contractor_id
    status_filter = request.args.get("status")
    search_query = request.args.get("q", "").lower()

    conn = _get_conn()
    query = """SELECT lead_id, tenant_id, vertical, lead_data, COALESCE(quality_score, score, 0.0), status, price_tier, created_at, is_unlocked 
               FROM lead WHERE (tenant_id = ? OR contractor_id = ?)"""
    params = [contractor_id, contractor_id]

    if status_filter:
        query += " AND status = ?"
        params.append(status_filter)

    query += " ORDER BY created_at DESC"
    rows = conn.execute(query, params).fetchall()

    leads = []
    for r in rows:
        is_unlocked = bool(r[8])
        item = format_lead_payload(r, is_unlocked)
        if search_query:
            text = f"{item.get('company', '')} {item.get('service', '')} {item.get('contact', '')}".lower()
            if search_query not in text:
                continue
        leads.append(item)

    return jsonify({"leads": leads, "count": len(leads)}), 200


@leads_bp.route("/leads/export", methods=["GET"])
@auth_required
def export_leads_file():
    """Download the contractor's unlocked leads as CSV, XLSX or Markdown.

    This is the "we deliver a file" half of the product. Before it, the per-lead
    `export` action returned `{"success": True}` and produced nothing, so a
    customer who had paid to unlock leads could never actually take them away.

    Only unlocked leads are exported: a lead the customer has not paid to unlock
    stays masked in the list view and is excluded here, so the download cannot
    leak contact details through a wider surface than the unlock action already
    gates.
    """
    contractor_id = g.contractor_id
    fmt = (request.args.get("format") or "csv").lower()

    conn = _get_conn()
    # Filter in SQL, not in Python: the previous version selected EVERY lead for the tenant and
    # discarded the locked ones in a loop, so the cost of the download grew with the full lead
    # table rather than with the rows actually exported. `is_unlocked` is exactly what this
    # endpoint exports, so it belongs in the WHERE clause.
    rows = conn.execute(
        """SELECT lead_data, is_unlocked
           FROM lead WHERE (tenant_id = ? OR contractor_id = ?)
             AND is_unlocked = 1
           ORDER BY created_at DESC""",
        (contractor_id, contractor_id),
    ).fetchall()

    leads = []
    for raw_data, unlocked in rows:
        try:
            data = json.loads(raw_data) if isinstance(raw_data, str) else (raw_data or {})
        except Exception:
            data = {}
        leads.append(_lead_data_to_export(data))

    try:
        payload = export_leads(leads, fmt)
    except ValueError:
        return jsonify({"error": f"unsupported format {fmt!r}; use csv, xlsx or md"}), 400

    ext = {"xlsx": "xlsx", "md": "md"}.get(fmt, "csv")
    return Response(
        payload,
        mimetype=mime_for(fmt),
        headers={
            "Content-Disposition": f"attachment; filename=leads-{contractor_id}.{ext}",
        },
    )


@leads_bp.route("/leads/<lead_id>", methods=["GET"])
@auth_required
def get_lead(lead_id: str):
    contractor_id = g.contractor_id
    conn = _get_conn()
    row = conn.execute(
        """SELECT lead_id, tenant_id, vertical, lead_data, COALESCE(quality_score, score, 0.0), status, price_tier, created_at, is_unlocked 
           FROM lead WHERE lead_id = ? AND (tenant_id = ? OR contractor_id = ?)""",
        (lead_id, contractor_id, contractor_id)
    ).fetchone()

    if not row:
        return jsonify({"error": "Lead not found"}), 404

    is_unlocked = bool(row[8])
    return jsonify(format_lead_payload(row, is_unlocked)), 200


@leads_bp.route("/leads/available", methods=["GET"])
@auth_required
def available_leads():
    """Unassigned leads any contractor may claim — first to unlock wins.

    Website leads are written with `tenant_id` NULL because no contractor owns them
    yet, and every other lead endpoint filters on `tenant_id = ? OR contractor_id = ?`.
    So a submitted lead was invisible to everyone: it could not be listed, opened or
    unlocked. This is the listing half of the marketplace.

    Contact details are deliberately withheld until the lead is unlocked — that is
    what the credit buys. Contractors see enough to judge the job (vertical, score,
    size, issue, area) without the phone number.
    """
    conn = _get_conn()
    rows = conn.execute(
        """SELECT lead_id, vertical, lead_data, COALESCE(quality_score, score, 0.0),
                  status, price_tier, created_at
           FROM lead
           WHERE is_unlocked = 0
             AND tenant_id IS NULL
             AND (contractor_id IS NULL OR contractor_id = '')
             AND status NOT IN ('disputed', 'archived')
           ORDER BY COALESCE(quality_score, score, 0.0) DESC, created_at DESC
           LIMIT 100"""
    ).fetchall()

    out = []
    for r in rows:
        try:
            data = json.loads(r[2]) if isinstance(r[2], str) else (r[2] or {})
        except Exception:
            data = {}
        out.append({
            "lead_id": r[0],
            "vertical": r[1],
            "score": r[3],
            "status": r[4],
            "price_tier": r[5],
            "created_at": r[6],
            # Preview only: never the phone number or exact address pre-purchase.
            "issue": data.get("issue") or data.get("damage_type") or "",
            "roof_size": data.get("roof_size") or "",
            "roof_age": data.get("roof_age") or "",
            "zip": data.get("zip") or "",
        })
    return jsonify({"leads": out, "count": len(out)}), 200


@leads_bp.route("/leads/<lead_id>/unlock", methods=["POST"])
@auth_required
@csrf_protect
def unlock_lead(lead_id: str):
    """Server-side Paywall: Atomically deduct credits and flip is_unlocked."""
    contractor_id = g.contractor_id
    credit_cost = 1

    conn = _get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")

        # 1. The lead must exist and either already belong to this contractor, or be
        #    unassigned and therefore claimable. Unassigned is the marketplace case:
        #    a website lead nobody owns yet. `BEGIN IMMEDIATE` holds the write lock for
        #    the whole check-then-claim, so two contractors racing for the same lead
        #    cannot both pass this test.
        row = conn.execute(
            """SELECT lead_id, tenant_id, vertical, lead_data, quality_score, status, price_tier, created_at, is_unlocked, contractor_id
               FROM lead
               WHERE lead_id = ?
                 AND (tenant_id = ? OR contractor_id = ? OR (tenant_id IS NULL AND (contractor_id IS NULL OR contractor_id = '')))""",
            (lead_id, contractor_id, contractor_id)
        ).fetchone()

        if not row:
            # Distinguish "no such lead" from "someone else already took it". Both are
            # a 404 to the caller's query, but the second is not an error the contractor
            # made and should not read like one.
            exists = conn.execute(
                "SELECT 1 FROM lead WHERE lead_id = ?", (lead_id,)
            ).fetchone()
            conn.rollback()
            if exists:
                return jsonify({
                    "error": "This lead has already been claimed by another contractor",
                    "code": "LEAD_ALREADY_CLAIMED",
                }), 409
            return jsonify({"error": "Lead not found"}), 404

        is_unassigned = row[1] is None and not row[9]

        if row[5] == "disputed":
            conn.rollback()
            return jsonify({"error": "Cannot unlock a disputed lead without new payment or resolution"}), 409

        if row[8]:  # Already unlocked
            conn.rollback()
            return jsonify({
                "message": "Lead already unlocked",
                "lead": format_lead_payload(row, True)
            }), 200

        # 2. Atomic credit deduction with rowcount guard
        cur = conn.execute(
            """UPDATE contractor_account 
               SET credit_balance = credit_balance - ? 
               WHERE contractor_id = ? AND credit_balance >= ?""",
            (credit_cost, contractor_id, credit_cost)
        )
        if cur.rowcount == 0:
            conn.rollback()
            return jsonify({
                "error": "Insufficient credits",
                "required": credit_cost,
                "code": "PAYWALL_CREDITS_EXHAUSTED"
            }), 402

        # 3. Flip is_unlocked in the SAME transaction (atomic CAS guard).
        #    For an unassigned lead this also CLAIMS it: the tenant_id predicate means
        #    a second contractor racing for the same lead matches zero rows and is told
        #    it is gone, having been charged nothing (the credit deduction below is
        #    rolled back with the rest of the transaction).
        if is_unassigned:
            lead_cur = conn.execute(
                "UPDATE lead SET is_unlocked = 1, status = 'unlocked', "
                "tenant_id = ?, contractor_id = ? "
                "WHERE lead_id = ? AND is_unlocked = 0 "
                "AND tenant_id IS NULL AND (contractor_id IS NULL OR contractor_id = '')",
                (contractor_id, contractor_id, lead_id)
            )
        else:
            lead_cur = conn.execute(
                "UPDATE lead SET is_unlocked = 1, status = 'unlocked' WHERE lead_id = ? AND is_unlocked = 0",
                (lead_id,)
            )
        if lead_cur.rowcount == 0:
            conn.rollback()
            return jsonify({
                "error": "This lead has already been claimed by another contractor",
                "code": "LEAD_ALREADY_CLAIMED",
            }), 409

        # 4. Write audit log
        conn.execute(
            """INSERT INTO audit_log (log_id, tenant_id, action, amount_cents, delta_credits, notes, created_at) 
               VALUES (?, ?, 'credit_spend', 0, -1, ?, datetime('now'))""",
            (str(uuid.uuid4())[:8], contractor_id, f"lead_unlock:{lead_id}")
        )

        conn.commit()

        # Fetch updated unlocked lead
        updated_row = conn.execute(
            """SELECT lead_id, tenant_id, vertical, lead_data, COALESCE(quality_score, score, 0.0), status, price_tier, created_at, is_unlocked 
               FROM lead WHERE lead_id = ?""",
            (lead_id,)
        ).fetchone()

        return jsonify({
            "success": True,
            "message": "Lead unlocked successfully",
            "lead": format_lead_payload(updated_row, True)
        }), 200

    except Exception as e:
        conn.rollback()
        logger.error(f"Error unlocking lead {lead_id}: {e}")
        return jsonify({"error": "Failed to unlock lead"}), 500


@leads_bp.route("/leads/<lead_id>/action", methods=["POST"])
@auth_required
@csrf_protect
def lead_action(lead_id: str):
    contractor_id = g.contractor_id
    body = request.get_json(silent=True) or {}
    action = body.get("action", "").lower()

    if action not in ("hot", "export", "delete", "archive"):
        return jsonify({"error": "Invalid action. Choose hot, export, archive, or delete."}), 400

    conn = _get_conn()
    with conn:
        if action == "delete":
            cur = conn.execute("DELETE FROM lead WHERE lead_id = ? AND (tenant_id = ? OR contractor_id = ?)", (lead_id, contractor_id, contractor_id))
            if cur.rowcount == 0:
                return jsonify({"error": "Lead not found"}), 404
            return jsonify({"success": True, "action": "deleted", "lead_id": lead_id}), 200
        elif action == "hot":
            cur = conn.execute("UPDATE lead SET status = 'hot' WHERE lead_id = ? AND (tenant_id = ? OR contractor_id = ?)", (lead_id, contractor_id, contractor_id))
            if cur.rowcount == 0:
                return jsonify({"error": "Lead not found"}), 404
            return jsonify({"success": True, "action": "marked_hot", "lead_id": lead_id}), 200
        elif action == "export":
            row = conn.execute(
                "SELECT lead_data FROM lead WHERE lead_id = ? AND (tenant_id = ? OR contractor_id = ?)",
                (lead_id, contractor_id, contractor_id),
            ).fetchone()
            if not row:
                return jsonify({"error": "Lead not found"}), 404
            try:
                data = json.loads(row[0]) if isinstance(row[0], str) else (row[0] or {})
            except Exception:
                data = {}
            return jsonify({"success": True, "action": "exported", "lead_id": lead_id, "export": _lead_data_to_export(data)}), 200
        else:
            cur = conn.execute("UPDATE lead SET status = 'archived' WHERE lead_id = ? AND (tenant_id = ? OR contractor_id = ?)", (lead_id, contractor_id, contractor_id))
            if cur.rowcount == 0:
                return jsonify({"error": "Lead not found"}), 404
            return jsonify({"success": True, "action": "archived", "lead_id": lead_id}), 200


@leads_bp.route("/leads/<lead_id>/dispute", methods=["POST"])
@auth_required
@csrf_protect
def lead_dispute(lead_id: str):
    """Dispute a bad lead (e.g. wrong number, disconnected, out of area) and auto-refund credit."""
    contractor_id = g.contractor_id
    body = request.get_json(silent=True) or {}
    reason = body.get("reason", "wrong_number").lower()

    from pricing import calculate_dispute_refund
    calc = calculate_dispute_refund(reason)
    if not calc["approved"]:
        return jsonify({"error": calc["message"]}), 400

    conn = _get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        lead = conn.execute(
            "SELECT lead_id, is_unlocked, status FROM lead WHERE lead_id = ? AND (tenant_id = ? OR contractor_id = ?)",
            (lead_id, contractor_id, contractor_id)
        ).fetchone()

        if not lead:
            conn.rollback()
            return jsonify({"error": "Lead not found"}), 404

        lead_status = lead[2] if len(lead) > 2 else lead["status"]
        is_unlocked = bool(lead[1] if len(lead) > 1 else lead["is_unlocked"])

        if lead_status == "disputed":
            conn.rollback()
            return jsonify({"error": "Lead has already been disputed"}), 400

        # Mark lead as disputed and revoke unlock
        conn.execute("UPDATE lead SET status = 'disputed', is_unlocked = 0 WHERE lead_id = ?", (lead_id,))

        # Refund 1 credit if lead was previously unlocked
        if is_unlocked:
            conn.execute(
                "UPDATE contractor_account SET credit_balance = credit_balance + 1 WHERE contractor_id = ?",
                (contractor_id,)
            )
            conn.execute(
                """INSERT INTO audit_log (log_id, tenant_id, action, amount_cents, delta_credits, notes, created_at)
                   VALUES (?, ?, 'dispute_refund', 0, 1, ?, datetime('now'))""",
                (str(uuid.uuid4()), contractor_id, f"Dispute for lead {lead_id}")
            )

        conn.commit()

        # Get updated balance
        bal_row = conn.execute("SELECT credit_balance FROM contractor_account WHERE contractor_id = ?", (contractor_id,)).fetchone()
        new_balance = bal_row[0] if bal_row else 0

        return jsonify({
            "success": True,
            "message": calc["message"],
            "lead_id": lead_id,
            "status": "disputed",
            "new_credit_balance": new_balance
        }), 200

    except Exception as e:
        conn.rollback()
        logger.error(f"Error processing dispute for lead {lead_id}: {e}")
        return jsonify({"error": "Failed to process dispute"}), 500


@leads_bp.route("/steps", methods=["GET"])
@auth_required
def get_steps_funnel():
    """Return sequence step funnel analytics and leaderboard scoped to tenant."""
    contractor_id = g.contractor_id
    is_admin = g.is_admin
    conn = _get_conn()
    step_names = ["S0", "S1", "S2", "S3", "S4", "S5", "d45"]
    step_counts = {k: 0 for k in step_names}

    try:
        if is_admin:
            rows = conn.execute("SELECT action, COUNT(*) FROM sequence_event GROUP BY action").fetchall()
        else:
            rows = conn.execute(
                """SELECT se.action, COUNT(*) 
                   FROM sequence_event se
                   JOIN sequence_run sr ON se.run_id = sr.run_id
                   JOIN lead l ON sr.lead_id = l.lead_id
                   WHERE l.tenant_id = ?
                   GROUP BY se.action""",
                (contractor_id,)
            ).fetchall()
        for r in rows:
            if r[0] in step_counts:
                step_counts[r[0]] = r[1]
    except Exception:
        pass

    try:
        if is_admin:
            total_active = conn.execute("SELECT COUNT(*) FROM sequence_run WHERE status = 'active'").fetchone()[0] or 0
            total_completed = conn.execute("SELECT COUNT(*) FROM sequence_run WHERE status = 'completed'").fetchone()[0] or 0
        else:
            total_active = conn.execute(
                """SELECT COUNT(*) FROM sequence_run sr
                   JOIN lead l ON sr.lead_id = l.lead_id
                   WHERE sr.status = 'active' AND l.tenant_id = ?""",
                (contractor_id,)
            ).fetchone()[0] or 0
            total_completed = conn.execute(
                """SELECT COUNT(*) FROM sequence_run sr
                   JOIN lead l ON sr.lead_id = l.lead_id
                   WHERE sr.status = 'completed' AND l.tenant_id = ?""",
                (contractor_id,)
            ).fetchone()[0] or 0
    except Exception:
        total_active = 0
        total_completed = 0

    base_s0 = max(1, step_counts["S0"])
    return jsonify({
        "steps": step_counts,
        "total_active_sequences": total_active,
        "total_completed": total_completed,
        "funnel": [{"step": s, "count": step_counts[s], "pct": round(step_counts[s] / base_s0 * 100, 1)} for s in step_names]
    }), 200

