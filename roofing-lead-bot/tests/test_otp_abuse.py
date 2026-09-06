import pytest
from security.otp import request_otp, verify_otp, _otp_store
from app import app


def test_otp_generation_and_success():
    target = "+13055550001"
    req = request_otp(target, channel="sms")
    assert req["success"] is True
    assert target in _otp_store

    # Test wrong code decreases attempts
    ok, msg = verify_otp(target, "000000")
    assert not ok
    assert "attempt(s) remaining" in msg


def test_otp_lockout_after_max_failures():
    target = "+13055550002"
    request_otp(target, channel="sms")

    # 6 attempts allowed before lockout
    for _ in range(6):
        ok, msg = verify_otp(target, "111111")

    assert not ok
    assert "locked out" in msg.lower()

    # Further requests should fail immediately
    req2 = request_otp(target, channel="sms")
    assert not req2["success"]
    assert "locked out" in req2["error"].lower()


def test_api_request_otp_rate_limiting():
    """New test: 4th request-otp same phone in an hour -> 429."""
    app.config["TESTING"] = True
    with app.test_client() as client:
        phone = "+19545550099"
        for i in range(3):
            res = client.post("/auth/request-otp", json={"target": phone, "channel": "sms"})
            assert res.status_code == 200

        # 4th request from same phone should be rate-limited (429)
        res_4th = client.post("/auth/request-otp", json={"target": phone, "channel": "sms"})
        assert res_4th.status_code == 429
        assert "Retry-After" in res_4th.headers


def test_api_request_otp_rate_limiting_target_normalization():
    """Rate limit applies to normalized target regardless of casing or whitespace."""
    app.config["TESTING"] = True
    with app.test_client() as client:
        email = "contractor_RL@example.com"
        # 3 allowed
        for variant in ["contractor_RL@example.com", "CONTRACTOR_RL@EXAMPLE.COM", "  contractor_rl@example.com  "]:
            res = client.post("/auth/request-otp", json={"target": variant, "channel": "sms"})
            assert res.status_code == 200

        # 4th attempt with another casing variant must be rate limited (429)
        res_4th = client.post("/auth/request-otp", json={"target": "Contractor_RL@Example.Com", "channel": "sms"})
        assert res_4th.status_code == 429
        assert "Retry-After" in res_4th.headers


def test_otp_cannot_bypass_lockout_via_request():
    """Attacker cannot reset failed attempt counter by requesting new code before lockout."""
    target = "+13055550099"
    request_otp(target, channel="sms")

    # Fail 5 times
    for _ in range(5):
        ok, msg = verify_otp(target, "000000")
        assert not ok

    assert _otp_store[target]["attempts_left"] == 1

    # Request new code while active — attempt counter must NOT reset back to 6
    req2 = request_otp(target, channel="sms")
    assert req2["success"] is True
    assert _otp_store[target]["attempts_left"] == 1

    # One more failed attempt triggers lockout
    ok, msg = verify_otp(target, "000000")
    assert not ok
    assert "locked out" in msg.lower()


def test_api_request_otp_locked_out_returns_429():
    """Locked out account requesting OTP via API returns 429 with Retry-After."""
    app.config["TESTING"] = True
    with app.test_client() as client:
        phone = "+13055550088"
        request_otp(phone, channel="sms")

        # Exhaust 6 attempts
        for _ in range(6):
            verify_otp(phone, "000000")

        res = client.post("/auth/request-otp", json={"target": phone, "channel": "sms"})
        assert res.status_code == 429
        data = res.get_json()
        assert "locked out" in data.get("error", "").lower()
        assert "Retry-After" in res.headers
