import hashlib
import json
import logging
from typing import Dict, Any, Optional
from state_store import _get_conn, record_event

logger = logging.getLogger("core.experiments")


def _hash_phone(phone: str) -> str:
    return hashlib.sha256(phone.strip().encode()).hexdigest()[:16]


def assign(identifier: str, experiment_key: str = "Exp1") -> Dict[str, Any]:
    """Assign an identifier (phone, lead_token, session_id) deterministically to an experiment variant.
    Results are consistent, sticky with a 7-day TTL.
    Exp2 is gated at >= 800 pricing_view events in the past 30 days.
    """
    conn = _get_conn()
    p_hash = _hash_phone(identifier)

    # 1. Check existing active assignment
    try:
        row = conn.execute(
            "SELECT variant FROM assignments WHERE phone_hash = ? AND experiment_key = ? AND expires_at > datetime('now')",
            (p_hash, experiment_key)
        ).fetchone()
        if row:
            return {"key": experiment_key, "variant": row[0], "enrolled": True}
    except Exception as e:
        logger.warning(f"Assignment lookup error: {e}")

    # 2. Gate check for Exp2 (pricing page experiment)
    if experiment_key == "Exp2":
        try:
            views = conn.execute(
                "SELECT COUNT(*) FROM events WHERE event_name = 'pricing_view' AND ts >= datetime('now', '-30 days')"
            ).fetchone()[0] or 0
        except Exception:
            views = 0

        if views < 800:
            return {"key": experiment_key, "variant": "control", "enrolled": False, "views_count": views}

    # 3. Deterministic hashing for variants
    h_val = int(hashlib.sha256(f"{experiment_key}:{identifier}".encode()).hexdigest(), 16) % 100
    variant = "variant_b" if h_val >= 50 else "variant_a"

    # 4. Save assignment with 7-day TTL
    assign_id = f"asgn_{hashlib.md5(f'{p_hash}:{experiment_key}'.encode()).hexdigest()[:12]}"
    try:
        with conn:
            conn.execute(
                """INSERT OR REPLACE INTO assignments (assignment_id, phone_hash, experiment_key, variant, assigned_at, expires_at)
                   VALUES (?, ?, ?, ?, datetime('now'), datetime('now', '+7 days'))""",
                (assign_id, p_hash, experiment_key, variant)
            )
            # Record enrollment event with whitelisted prop 'variant'
            record_event("experiment_enrolled", props={"variant": variant})
    except Exception as e:
        logger.error(f"Failed to record assignment: {e}")

    return {"key": experiment_key, "variant": variant, "enrolled": True}
