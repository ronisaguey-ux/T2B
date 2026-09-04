import pytest
import state_store
from app import app
from free_tier import TrialManager


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


@pytest.fixture
def trial_contractor():
    cid = "ct_test_billing_1"
    conn = state_store._get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO contractor_account (contractor_id, email, credit_balance, business_name) "
        "VALUES (?, 'trial@test.com', 3, 'Trial Roofing')",
        (cid,)
    )
    conn.commit()
    TrialManager.grant_trial(cid)
    yield cid
    conn = state_store._get_conn()
    conn.execute("DELETE FROM contractor_account WHERE contractor_id = ?", (cid,))
    conn.execute("DELETE FROM subscription WHERE tenant_id = ?", (cid,))
    conn.execute("DELETE FROM audit_log WHERE tenant_id = ?", (cid,))
    conn.commit()


def test_api_config_endpoint(client):
    res = client.get("/api/config")
    assert res.status_code == 200
    data = res.get_json()

    assert "plans" in data
    plans = {p["id"]: p for p in data["plans"]}
    assert "starter" in plans
    assert plans["starter"]["price"] == 5
    assert plans["starter"]["credits"] == 3

    assert "growth" in plans
    assert plans["growth"]["price"] == 15
    assert plans["growth"]["credits"] == 10
    assert plans["growth"]["popular"] is True

    assert "pro" in plans
    assert plans["pro"]["price"] == 30
    assert plans["pro"]["credits"] == 25

    assert "trial" in data
    assert data["trial"]["days"] == 7
    assert data["trial"]["credits"] == 3
    assert data["trial"]["card_required"] is False


def test_api_billing_endpoint_for_trial(client, trial_contractor):
    from security.sessions import create_session_token
    # Unauthenticated / query param only -> 401
    unauth_res = client.get(f"/api/billing?contractor_id={trial_contractor}")
    assert unauth_res.status_code == 401

    token = create_session_token({"contractor_id": trial_contractor, "email": "trial@test.com"})
    res = client.get("/api/billing", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    data = res.get_json()

    assert data["in_trial"] is True
    assert data["days_left"] == 7
    assert data["credits_left"] == 3
    assert data["plan"] is None
    assert isinstance(data["transactions"], list)
    assert len(data["transactions"]) > 0


def test_contact_endpoint_validation_and_persistence(client, monkeypatch):
    recorded_calls = []
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: recorded_calls.append(args))

    payload = {
        "name": "Jane Doe",
        "company": "Acme Roofing",
        "email": "jane@acmeroofing.com",
        "message": "Interested in 50 leads per month."
    }
    # T2B_TG_NOTIFY is "0" by default in conftest -> zero notification calls
    res = client.post("/api/contact", json=payload)
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "success"
    assert "contact_id" in data

    conn = state_store._get_conn()
    row = conn.execute("SELECT name, email, company FROM contact_request WHERE contact_id = ?", (data["contact_id"],)).fetchone()
    assert row is not None
    assert row[0] == "Jane Doe"
    assert row[1] == "jane@acmeroofing.com"
    assert row[2] == "Acme Roofing"

    # Regression pinned: zero calls to tg_send.sh
    assert len(recorded_calls) == 0

    # Live path: when T2B_TG_NOTIFY is unset / "1", subprocess.run is invoked
    monkeypatch.delenv("T2B_TG_NOTIFY", raising=False)
    res2 = client.post("/api/contact", json=payload)
    assert res2.status_code == 200
    assert len(recorded_calls) == 1
    assert any("tg_send.sh" in str(c) for c in recorded_calls[0])


def test_contact_endpoint_rate_limiting(client):
    payload = {
        "name": "Spam User",
        "company": "Spam Co",
        "email": "spam@example.com",
        "message": "Spam inquiry message."
    }
    # 5 allowed per hour from same IP
    for i in range(5):
        res = client.post("/api/contact", json=payload, environ_overrides={"REMOTE_ADDR": "192.168.100.50"})
        assert res.status_code == 200

    # 6th request from same IP should be 429
    res_6th = client.post("/api/contact", json=payload, environ_overrides={"REMOTE_ADDR": "192.168.100.50"})
    assert res_6th.status_code == 429
    assert "Too many" in res_6th.get_json().get("error", "")
