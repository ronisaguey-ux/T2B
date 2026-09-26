import json
import pytest
from app import app
from state_store import _get_conn
from security.sessions import create_session_token
from security.csrf import issue_csrf_token


@pytest.fixture
def auth_client():
    app.config["TESTING"] = True
    conn = _get_conn()
    contractor_id = "test_contractor_action"
    with conn:
        conn.execute(
            """INSERT OR REPLACE INTO contractor_account 
               (contractor_id, email, password_hash, phone, business_name, credit_balance)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (contractor_id, "actiontest@t2b.com", "hash", "+13055551111", "Action Test Co", 5)
        )
        conn.execute(
            """INSERT OR REPLACE INTO lead 
               (lead_id, tenant_id, vertical, lead_data, quality_score, status, price_tier, is_unlocked)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            ("lead_real_001", contractor_id, "roofing", json.dumps({
                "company": "Real Roofing Inc", "contact": "John Doe",
                "phone": "+19545551234", "email": "john@real.org", "service": "Roof repair"
            }), 0.90, "qualified", "standard", 1)
        )

    token = create_session_token({"contractor_id": contractor_id, "tenant_id": contractor_id})
    csrf = issue_csrf_token()
    with app.test_client() as client:
        client.set_cookie("t2b_session", token)
        client.set_cookie("t2b_csrf", csrf)
        client.environ_base["HTTP_X_CSRF_TOKEN"] = csrf
        yield client


@pytest.mark.parametrize("action", ["delete", "hot", "archive", "export"])
def test_lead_action_nonexistent_returns_404(auth_client, action):
    res = auth_client.post("/api/leads/lead_nonexistent/action", json={"action": action})
    assert res.status_code == 404, f"Action '{action}' on nonexistent lead should return 404, got {res.status_code}"


def test_lead_action_export_produces_export_payload(auth_client):
    res = auth_client.post("/api/leads/lead_real_001/action", json={"action": "export"})
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    assert "export" in data, "Export action must return an export payload rather than empty success"
    assert data["export"]["company"] == "Real Roofing Inc"
