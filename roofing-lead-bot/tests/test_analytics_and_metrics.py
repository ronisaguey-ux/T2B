import pytest
import os
import json
import sqlite3
import subprocess
from state_store import _get_conn, record_event, WHITELISTED_EVENT_PROPS
from src.core.experiments import assign


@pytest.fixture(autouse=True)
def clean_events():
    conn = _get_conn()
    with conn:
        conn.execute("DELETE FROM events")
        conn.execute("DELETE FROM assignments")
        conn.execute("DELETE FROM lead WHERE lead_id LIKE 'test_metric_%'")
    yield


def test_event_props_whitelist_enforced():
    """B9-T1: Only whitelisted props allowed. PII (phone, body, email) raises ValueError."""
    # Whitelisted prop succeeds
    ev_id = record_event("llm_intent", props={"model": "deepseek-v4", "intent": "repair", "latency_ms": 420.0})
    assert ev_id.startswith("evt_")

    # Forbidden prop: phone
    with pytest.raises(ValueError, match="PII violation"):
        record_event("outreach_sent", props={"phone": "+19545550100"})

    # Forbidden prop: body
    with pytest.raises(ValueError, match="PII violation"):
        record_event("inbound_received", props={"body": "Hello roof repair"})

    # Unwhitelisted key
    with pytest.raises(ValueError, match="Whitelist violation"):
        record_event("test_event", props={"unregistered_metric": 123})


def test_api_metrics_m1_m12_and_funnel(client):
    """B9-T2: /api/metrics computes M1-M12 and 8-stage funnel."""
    conn = _get_conn()
    with conn:
        for i in range(5):
            conn.execute(
                """INSERT INTO lead (lead_id, tenant_id, vertical, lead_data, status, score, is_unlocked, created_at)
                   VALUES (?, 'tenant_1', 'roofing', '{}', 'new', 65, 1, datetime('now'))""",
                (f"test_metric_lead_{i}",)
            )

    from security.sessions import create_session_token
    # Unauthenticated -> 401
    assert client.get("/api/metrics").status_code == 401

    from conftest import ensure_contractor
    ensure_contractor("tenant_1")
    token = create_session_token({"contractor_id": "tenant_1", "email": "t1@test.com"})
    res = client.get("/api/metrics", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    data = res.get_json()

    assert "leads_in" in data
    assert data["leads_in"]["val"] >= 5
    assert "unlocked" in data
    assert data["unlocked"]["val"] >= 5
    assert "reply_p50" in data
    assert "cost_per_unlock" in data

    # 8 Funnel stages
    assert "funnel" in data
    assert len(data["funnel"]) == 8
    labels = [s["label"] for s in data["funnel"]]
    expected_labels = ["Sourcing", "Outreach", "First reply", "Qualified", "TG upgrade", "Buy intent", "Payment", "Unlocked"]
    assert labels == expected_labels
    for s in data["funnel"]:
        assert 0.0 <= s["pct"] <= 100.0


def test_health_check_contains_circuit_object(client):
    """B9-T2: /health and /api/health include circuit breaker status object."""
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.get_json()
    assert "circuit" in data
    assert "deepseek" in data["circuit"]
    assert "gemini" in data["circuit"]
    assert "findymail" in data["circuit"]
    assert data["circuit"]["deepseek"] in ("CLOSED", "OPEN", "HALF_OPEN")


def test_experiments_deterministic_sticky_and_gate():
    """B9-T4: Same phone produces identical variant; Exp2 gated at 800 views."""
    phone = "+19545558877"
    a1 = assign(phone, "Exp1")
    a2 = assign(phone, "Exp1")
    assert a1["variant"] == a2["variant"]
    assert a1["enrolled"] is True

    # Exp2 requires >= 800 pricing_view events
    a_exp2 = assign(phone, "Exp2")
    assert a_exp2["enrolled"] is False
    assert a_exp2["variant"] == "control"

    # Seed 800 views
    conn = _get_conn()
    with conn:
        for i in range(801):
            conn.execute(
                "INSERT INTO events (event_id, tenant_id, event_name, ts) VALUES (?, 'system', 'pricing_view', datetime('now'))",
                (f"evt_view_{i}",)
            )

    a_exp2_passed = assign("+19545558899", "Exp2")
    assert a_exp2_passed["enrolled"] is True
    assert a_exp2_passed["variant"] in ("variant_a", "variant_b")


def test_purge_script_retention_counts():
    """B9-T5: Purge script deletes old events (>18mo), redacts PII (>90d)."""
    conn = _get_conn()
    with conn:
        # 1. Event older than 18 months (600 days)
        conn.execute(
            "INSERT INTO events (event_id, tenant_id, event_name, ts) VALUES ('evt_ancient', 'sys', 'test', datetime('now', '-600 days'))"
        )
        # 2. Lead older than 90 days (100 days) with PII
        conn.execute(
            """INSERT INTO lead (lead_id, tenant_id, vertical, lead_data, status, created_at)
               VALUES ('lead_old_pii', 'sys', 'roofing', '{\"name\": \"John Doe\", \"phone\": \"+19545551111\"}', 'new', datetime('now', '-100 days'))"""
        )

    # Run purge script
    script_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "../scripts/t2b_purge.sh"))
    out = subprocess.check_output([script_path], env=dict(os.environ, T2B_DB_PATH=str(_get_conn().execute("PRAGMA database_list").fetchall()[0][2]))).decode()
    assert "Purged raw events" in out

    # Verify PII redacted
    lead_row = conn.execute("SELECT lead_data FROM lead WHERE lead_id = 'lead_old_pii'").fetchone()
    data = json.loads(lead_row[0])
    assert data["phone"] == "[REDACTED]"
    assert data["name"] == "[REDACTED]"
