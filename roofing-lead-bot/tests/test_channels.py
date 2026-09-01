import pytest
from src.channels import get_channel, make_invite_link
from src.channels.adapter import ChannelAdapter, TelegramAdapter, SmsAdapter, get_outbound_limiter
from twilio.request_validator import RequestValidator


def test_channel_factory():
    sms = get_channel("sms")
    assert isinstance(sms, SmsAdapter)
    tg = get_channel("telegram")
    assert isinstance(tg, TelegramAdapter)


def test_telegram_secret_verification():
    adapter = TelegramAdapter(bot_token="test:123", webhook_secret="secret_abc")
    assert adapter.verify_signature({"X-Telegram-Bot-Api-Secret-Token": "secret_abc"})
    assert not adapter.verify_signature({"X-Telegram-Bot-Api-Secret-Token": "wrong_secret"})
    assert not adapter.verify_signature({})


def test_twilio_signature_verification():
    v = RequestValidator("test_auth_token")
    uri = "https://t2b.example/webhooks/twilio-sms"
    params = {"To": "+15551234567", "From": "+15557654321", "Body": "hello"}
    sig = v.compute_signature(uri, params)
    assert v.validate(uri, params, sig)
    assert not v.validate(uri, params, "invalid_sig")


def test_telegram_parse_inbound_and_start_deeplink():
    adapter = TelegramAdapter()
    payload = {
        "message": {
            "message_id": 99,
            "chat": {"id": 12345678},
            "text": "/start tok_xyz123",
            "date": 1725200000
        }
    }
    chat_id, text, extra = adapter.parse_inbound(payload)
    assert chat_id == "12345678"
    assert text == "/start tok_xyz123"
    assert extra.get("lead_token") == "tok_xyz123"


def test_make_invite_link():
    url = make_invite_link("lead_tok_456", bot_username="roof_bot")
    assert url == "https://t.me/roof_bot?start=lead_tok_456"


def test_outbound_rate_limiter():
    limiter = get_outbound_limiter("test_tenant", "sms")
    # SMS bucket capacity is 3
    results = [limiter.consume(1) for _ in range(3)]
    assert all(results)
    assert not limiter.consume(1)
