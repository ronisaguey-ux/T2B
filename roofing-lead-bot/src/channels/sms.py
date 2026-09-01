import logging
import os
from typing import Dict, Any, Optional, Tuple
from twilio.request_validator import RequestValidator

logger = logging.getLogger('channels.sms')

class SmsAdapter:
    """Twilio SMS channel adapter with signature verification and E.164 parsing."""

    def __init__(
        self,
        account_sid: Optional[str] = None,
        auth_token: Optional[str] = None,
        messaging_sid: Optional[str] = None,
    ):
        self.account_sid = account_sid or os.getenv('TWILIO_ACCOUNT_SID', '')
        self.auth_token = auth_token or os.getenv('TWILIO_AUTH_TOKEN', '')
        self.messaging_sid = messaging_sid or os.getenv('TWILIO_MESSAGING_SID', '')

    def verify_signature(self, uri: str, params: Dict[str, Any], signature: str) -> bool:
        if not self.auth_token:
            return False
        validator = RequestValidator(self.auth_token)
        return validator.validate(uri, params, signature)

    def send_text(self, recipient: str, text: str, tenant_id: str = 'default') -> Dict[str, Any]:
        from src.channels.adapter import get_outbound_limiter
        limiter = get_outbound_limiter(tenant_id, 'sms')
        if not limiter.consume(1):
            logger.warning(f'Outbound rate limit hit for SMS to {recipient}')
            return {'status': 'rate_limited', 'retry_after_seconds': 1}

        from monitor import increment_counter
        increment_counter('sms_sent')

        if not self.account_sid or self.account_sid.startswith(('AC_placeholder', 'test', 'sk-')):
            logger.info(f'[TEST/MOCK] Outbound Twilio SMS to {recipient}: {text[:60]}...')
            return {'sid': 'SM_mock_simulated_id', 'status': 'queued', 'to': recipient}

        try:
            from twilio.rest import Client
            client = Client(self.account_sid, self.auth_token)
            kwargs = {'body': text, 'to': recipient}
            if self.messaging_sid:
                kwargs['messaging_service_sid'] = self.messaging_sid
            else:
                from_num = os.getenv('TWILIO_PHONE_NUMBER', '+15005550006')
                kwargs['from_'] = from_num
            message = client.messages.create(**kwargs)
            return {'sid': message.sid, 'status': message.status, 'to': recipient}
        except Exception as e:
            logger.error(f'Twilio SMS send error to {recipient}: {e}')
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


def send_sms_message(to_number: str, body: str) -> str:
    """Convenience procedural helper for SMS sending."""
    adapter = SmsAdapter()
    res = adapter.send_text(to_number, body)
    return res.get('sid', 'error_sms_failed')
