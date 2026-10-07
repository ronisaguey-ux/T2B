import logging
import os
import threading
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, Tuple
from twilio.request_validator import RequestValidator
from state_store import is_opted_out
from monitor import redact, increment_counter

logger = logging.getLogger('channels.sms')

# One shared Twilio REST Client per credential pair, created once and reused across
# sends: each Client builds its own requests.Session (connection pool), so creating
# a new Client per message threw away the pool and forced a fresh TCP/TLS handshake
# (and DNS + auth request) on every SMS send.
_twilio_clients: Dict[Tuple[str, str], Any] = {}
_twilio_lock = threading.Lock()


def _get_twilio_client(account_sid: str, auth_token: str) -> Any:
    """Return or create the shared Twilio REST client for these credentials."""
    key = (account_sid, auth_token)
    client = _twilio_clients.get(key)
    if client is None:
        with _twilio_lock:
            client = _twilio_clients.get(key)
            if client is None:
                from twilio.rest import Client
                from twilio.http.http_client import TwilioHttpClient
                # A provider that accepts the connection and then stalls would block this
                # thread indefinitely; Twilio's client has NO default request timeout. 10s
                # connect/read is generous for an SMS API and keeps a provider outage from
                # becoming a request-thread outage. max_retries=0 because delivery is retried
                # by the caller's own queue, and a silent client-level retry would double-send.
                client = Client(
                    account_sid, auth_token,
                    http_client=TwilioHttpClient(timeout=10, max_retries=0),
                )
                _twilio_clients[key] = client
    return client


def is_quiet_hours(recipient: str, current_dt: Optional[datetime] = None) -> bool:
    """Check if recipient local time is currently within TCPA/TX quiet hours.
    Permitted windows:
    - Mon - Sat: 09:00 - 20:00 (outside is quiet hours)
    - Sun: 12:00 - 21:00 (outside is quiet hours)
    """
    try:
        import phonenumbers
        from phonenumbers.timezone import time_zones_for_number
        import zoneinfo

        parsed = phonenumbers.parse(recipient, "US")
        tz_names = time_zones_for_number(parsed)
        tz_str = tz_names[0] if tz_names else "America/New_York"
        if tz_str == "Etc/Unknown":
            tz_str = "America/New_York"
        tz = zoneinfo.ZoneInfo(tz_str)
        now = current_dt or datetime.now(tz)
        weekday = now.weekday()  # 0=Mon, ..., 6=Sun
        hour = now.hour
        minute = now.minute
        time_val = hour + minute / 60.0

        if weekday == 6:  # Sunday: 12:00 - 21:00
            return time_val < 12.0 or time_val >= 21.0
        else:  # Mon - Sat: 09:00 - 20:00
            return time_val < 9.0 or time_val >= 20.0
    except Exception as e:
        logger.debug(f"Error checking quiet hours for {redact(recipient)}: {e}")
        return False


def next_send_window(recipient: str, current_dt: Optional[datetime] = None) -> float:
    """Unix timestamp of the next moment `recipient` may legally be texted.

    A deferred message has to know WHEN to come back. Without this, quiet hours
    silently dropped the reply: the send returned 'deferred', the worker marked the
    row 'sent', and nothing was ever attempted again.

    Windows mirror is_quiet_hours exactly: Mon-Sat 09:00-20:00, Sun 12:00-21:00, in
    the RECIPIENT's timezone (the area code decides it, not the server's clock).
    """
    import zoneinfo
    from datetime import time as _time
    try:
        import phonenumbers
        from phonenumbers.timezone import time_zones_for_number
        parsed = phonenumbers.parse(recipient, "US")
        tz_names = time_zones_for_number(parsed)
        tz_str = tz_names[0] if tz_names else "America/New_York"
        if tz_str == "Etc/Unknown":
            tz_str = "America/New_York"
        tz = zoneinfo.ZoneInfo(tz_str)
    except Exception as e:
        logger.debug(f"Could not resolve a timezone for {redact(recipient)}: {e}; using New York")
        tz = zoneinfo.ZoneInfo("America/New_York")

    now = current_dt.astimezone(tz) if current_dt else datetime.now(tz)

    # Walk forward day by day and take the first opening that is still ahead of us.
    # Written as a scan rather than arithmetic because the weekday/hour rules differ
    # (Sunday opens at 12, closes at 21) and an off-by-one there silently texts someone
    # outside the legal window.
    for offset in range(0, 8):
        day = (now + timedelta(days=offset)).date()
        is_sunday = day.weekday() == 6
        opens = datetime.combine(day, _time(12 if is_sunday else 9, 0), tz)
        closes = datetime.combine(day, _time(21 if is_sunday else 20, 0), tz)
        if now < opens:
            return opens.timestamp()
        if opens <= now < closes:
            return now.timestamp()  # a window is open right now
    # Unreachable for any real calendar, but never silently return a bad time.
    return (now + timedelta(days=1)).timestamp()


class SmsAdapter:
    """Twilio SMS channel adapter with signature verification, send guard, and quiet hours."""

    def __init__(
        self,
        account_sid: Optional[str] = None,
        auth_token: Optional[str] = None,
        messaging_sid: Optional[str] = None,
        from_number: Optional[str] = None,
    ):
        self.account_sid = account_sid or os.getenv('TWILIO_ACCOUNT_SID', '')
        self.auth_token = auth_token or os.getenv('TWILIO_AUTH_TOKEN', '')
        self.messaging_sid = messaging_sid or os.getenv('TWILIO_MESSAGING_SID', '')
        self.from_number = from_number or os.getenv('T2B_SMS_FROM') or os.getenv('TWILIO_PHONE_NUMBER', '+15005550001')

    def verify_signature(self, uri: str, params: Dict[str, Any], signature: str) -> bool:
        if not self.auth_token:
            return False
        validator = RequestValidator(self.auth_token)
        return validator.validate(uri, params, signature)

    def send_text(self, recipient: str, text: str, tenant_id: str = 'default', current_dt: Optional[datetime] = None) -> Dict[str, Any]:
        # 1. Send Guard: verify recipient has not opted out
        if is_opted_out(recipient):
            logger.warning(f"Refusing SMS to opted-out recipient {redact(recipient)}")
            return {'status': 'refused_optout', 'error': 'Recipient has opted out'}

        # 2. Quiet hours guard
        if is_quiet_hours(recipient, current_dt=current_dt):
            logger.info(f"Quiet hours in effect for {redact(recipient)} — deferring message")
            return {'status': 'deferred_quiet_hours', 'deferred': True}

        # 3. Rate limiting
        from src.channels.adapter import get_outbound_limiter
        limiter = get_outbound_limiter(tenant_id, 'sms')
        if not limiter.consume(1):
            logger.warning(f'Outbound rate limit hit for SMS to {redact(recipient)}')
            return {'status': 'rate_limited', 'retry_after_seconds': 1}

        increment_counter('sms_sent')

        if not self.account_sid or self.account_sid.startswith(('AC_placeholder', 'test', 'sk-')):
            logger.info(f'[TEST/MOCK] Outbound Twilio SMS to {redact(recipient)}: {text[:60]}...')
            return {'sid': 'SM_mock_simulated_id', 'status': 'queued', 'to': recipient}

        try:
            client = _get_twilio_client(self.account_sid, self.auth_token)
            kwargs = {'body': text, 'to': recipient}
            if self.messaging_sid:
                kwargs['messaging_service_sid'] = self.messaging_sid
            else:
                kwargs['from_'] = self.from_number
            message = client.messages.create(**kwargs)
            return {'sid': message.sid, 'status': message.status, 'to': recipient}
        except Exception as e:
            logger.error(f'Twilio SMS send error to {redact(recipient)}: {e}')
            return {'status': 'failed', 'error': str(e)}

    def parse_inbound(self, params: Dict[str, Any]) -> Tuple[str, str, Dict[str, Any]]:
        from_phone = params.get('From', '')
        body = (params.get('Body') or '').strip()
        extra = {
            'message_sid': params.get('MessageSid'),
            'to': params.get('To'),
            'account_sid': params.get('AccountSid'),
            'num_media': params.get('NumMedia', '0'),
        }
        return from_phone, body, extra


def send_sms_message(to_number: str, body: str, from_number: Optional[str] = None) -> str:
    """Convenience procedural helper for SMS sending."""
    adapter = SmsAdapter(from_number=from_number)
    res = adapter.send_text(to_number, body)
    return res.get('sid', 'error_sms_failed')
