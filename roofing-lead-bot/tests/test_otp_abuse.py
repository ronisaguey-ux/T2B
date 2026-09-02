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
