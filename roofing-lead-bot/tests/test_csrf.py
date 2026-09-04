import pytest
from app import app
from security.csrf import issue_csrf_token, validate_csrf_token, set_csrf_cookie, CSRF_COOKIE
from security.sessions import create_session_token


def test_csrf_token_issuance_and_validation():
    t = issue_csrf_token()
    assert validate_csrf_token(t, t) is True
    assert validate_csrf_token("invalid.sig", t) is False
    assert validate_csrf_token(t, "invalid.sig") is False
    assert validate_csrf_token("", "") is False
    assert validate_csrf_token("deadbeef.0000", t) is False


def test_csrf_protection_with_session_cookie(client):
    from conftest import ensure_contractor
    ensure_contractor("test_csrf_contractor")
    token = create_session_token({
        "contractor_id": "test_csrf_contractor",
        "email": "csrf@test.com"
    })
    csrf_token = issue_csrf_token()

    client.set_cookie("t2b_session", token)
    client.set_cookie("t2b_csrf", csrf_token)

    # 1. Mutating POST with missing CSRF header -> 403
    res = client.post("/api/settings", json={"business_name": "New Name"})
    assert res.status_code == 403
    assert "CSRF" in res.get_json()["error"]

    # 2. Mutating POST with invalid CSRF header -> 403
    res = client.post(
        "/api/settings",
        json={"business_name": "New Name"},
        headers={"X-CSRF-Token": "bad.token"}
    )
    assert res.status_code == 403

    # 3. Mutating POST with valid matching signed CSRF header -> 200
    res = client.post(
        "/api/settings",
        json={"business_name": "New Name"},
        headers={"X-CSRF-Token": csrf_token}
    )
    assert res.status_code == 200


def test_csrf_protection_bearer_auth_exempt(client):
    from conftest import ensure_contractor
    ensure_contractor("test_csrf_contractor")
    token = create_session_token({
        "contractor_id": "test_csrf_contractor",
        "email": "csrf@test.com"
    })

    # Pure Bearer authentication (no session cookies) is exempt from CSRF
    res = client.post(
        "/api/settings",
        json={"business_name": "Bearer Updated"},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert res.status_code == 200
