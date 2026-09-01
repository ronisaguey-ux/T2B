import pytest
import json
from app import app
from state_store import _get_conn


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_auth_register_and_login(client):
    email = f"user_{int(pytest.__file__.__hash__())}@example.com"
    reg_payload = {
        "email": email,
        "password": "SecurePassword123!",
        "phone": "+19545550099",
        "business_name": "Test Pro Roofing"
    }
    # Register
    res = client.post("/api/auth/register", json=reg_payload)
    assert res.status_code == 201
    data = res.get_json()
    assert data["success"] is True
    assert "token" in data

    # Login
    login_payload = {"email": email, "password": "SecurePassword123!"}
    login_res = client.post("/api/auth/login", json=login_payload)
    assert login_res.status_code == 200
    login_data = login_res.get_json()
    assert login_data["success"] is True
    assert "token" in login_data

    # Me (authenticated via cookie or header)
    token = login_data["token"]
    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    me_data = me_res.get_json()
    assert me_data["email"] == email


def test_auth_unauthorized_access(client):
    res = client.get("/api/leads")
    assert res.status_code == 401
