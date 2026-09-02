import pytest
from config import Settings, REQUIRED_PROD_KEYS


def test_development_boot_allows_empty_keys():
    """In development mode, Settings boots gracefully with empty keys."""
    s = Settings(environment="development")
    assert s.environment == "development"


def test_production_boot_fails_fast_missing_all_keys():
    """In production mode with missing keys, Settings raises RuntimeError listing missing keys."""
    with pytest.raises(RuntimeError) as exc_info:
        Settings(
            environment="production",
            deepseek_api_key="",
            stripe_secret_key="",
            stripe_webhook_secret="",
            twilio_account_sid="",
            twilio_auth_token="",
            twilio_messaging_sid="",
            telegram_bot_token="",
            telegram_webhook_secret="",
            session_secret="",
            csrf_secret="",
            allowed_origins=""
        )
    msg = str(exc_info.value)
    assert "missing token configuration:" in msg
    assert "DEEPSEEK_API_KEY" in msg
    assert "STRIPE_SECRET_KEY" in msg
    assert "SESSION_SECRET" in msg
    assert "CSRF_SECRET" in msg
    assert "TWILIO_ACCOUNT_SID" in msg
    assert "TELEGRAM_BOT_TOKEN" in msg


def test_production_boot_fails_fast_missing_single_key():
    """In production mode with only one missing key, RuntimeError mentions that exact key."""
    with pytest.raises(RuntimeError) as exc_info:
        Settings(
            environment="production",
            deepseek_api_key="sk_valid_key",
            stripe_secret_key="sk_stripe_valid",
            stripe_webhook_secret="whsec_valid",
            twilio_account_sid="AC_valid_sid",
            twilio_auth_token="",  # Missing!
            twilio_messaging_sid="MG_valid",
            telegram_bot_token="bot_valid",
            telegram_webhook_secret="tg_sec_valid",
            session_secret="valid_secret_token",
            csrf_secret="valid_csrf_token",
            allowed_origins="http://localhost:3000"
        )
    msg = str(exc_info.value)
    assert "missing token configuration:" in msg
    assert "TWILIO_AUTH_TOKEN" in msg
    assert "DEEPSEEK_API_KEY" not in msg


def test_production_boot_succeeds_with_full_config():
    """In production mode with all required keys supplied, Settings boots cleanly."""
    s = Settings(
        environment="production",
        deepseek_api_key="sk_valid_key",
        openrouter_api_key="sk_valid_key",
        stripe_secret_key="sk_stripe_valid",
        stripe_webhook_secret="whsec_valid",
        twilio_account_sid="AC_valid_sid",
        twilio_auth_token="auth_valid_token",
        twilio_messaging_sid="MG_valid",
        telegram_bot_token="bot_valid",
        telegram_webhook_secret="tg_sec_valid",
        session_secret="valid_secret_token",
        csrf_secret="valid_csrf_token",
        allowed_origins="http://localhost:3000"
    )
    assert s.environment == "production"
    assert s.stripe == "sk_stripe_valid"
