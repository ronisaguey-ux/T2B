import pytest
from security.otp import request_otp, verify_otp, _otp_store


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

    for _ in range(5):
        ok, msg = verify_otp(target, "111111")

    assert not ok
    assert "locked out" in msg.lower()

    # Further requests should fail immediately
    req2 = request_otp(target, channel="sms")
    assert not req2["success"]
    assert "locked out" in req2["error"].lower()
