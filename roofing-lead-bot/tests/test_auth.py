import pytest
from security.passwords import hash_password, verify_password
from security.sessions import create_session_token, verify_session_token
from security.csrf import generate_csrf_token


def test_argon2_password_hashing():
    pw = "Super!Secret#2026"
    hashed = hash_password(pw)
    assert hashed.startswith("$argon2")
    assert verify_password(pw, hashed)
    assert not verify_password("WrongPassword!", hashed)


def test_session_token_lifecycle():
    payload = {"contractor_id": "ct_123", "email": "test@t2b.com"}
    token = create_session_token(payload)
    assert isinstance(token, str)

    decoded = verify_session_token(token)
    assert decoded["contractor_id"] == "ct_123"
    assert decoded["email"] == "test@t2b.com"

    # Tampered token fails
    tampered = token[:-4] + "abcd"
    assert verify_session_token(tampered) is None


def test_csrf_token():
    t1 = generate_csrf_token()
    t2 = generate_csrf_token()
    assert len(t1) >= 32
    assert t1 != t2
