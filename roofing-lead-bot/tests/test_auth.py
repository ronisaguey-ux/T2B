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


def test_session_secret_dev_prefix_rejected_in_production(monkeypatch):
    from config import settings
    from security.sessions import get_serializer
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "session_secret", "dev-session-token-fallback-local-testing-only")
    with pytest.raises(RuntimeError) as exc_info:
        get_serializer()
    assert "cannot start with 'dev-'" in str(exc_info.value)


def test_csrf_secret_dev_prefix_rejected_in_production(monkeypatch):
    from config import settings
    from security.csrf import _get_secret
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "csrf_secret", "dev-insecure-session-secret-csrf")
    monkeypatch.setattr(settings, "session_secret", "dev-insecure-session-secret-csrf")
    with pytest.raises(RuntimeError) as exc_info:
        _get_secret()
    assert "cannot start with 'dev-'" in str(exc_info.value)


def test_session_dev_fallback_uses_consistent_per_boot_key(monkeypatch):
    from config import settings
    from security.sessions import get_serializer, create_session_token, verify_session_token
    monkeypatch.setattr(settings, "environment", "development")
    monkeypatch.setattr(settings, "session_secret", "dev-fallback-key")
    s1 = get_serializer()
    s2 = get_serializer()
    assert s1.secret_key == s2.secret_key
    assert s1.secret_key != "dev-fallback-key"
    assert len(s1.secret_key) >= 32
