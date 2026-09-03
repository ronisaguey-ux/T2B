import hmac
import logging
import os
import httpx
import threading
from typing import Dict, Any, Optional, Tuple

logger = logging.getLogger('channels.telegram')

_tg_client: Optional[httpx.Client] = None
_tg_lock = threading.Lock()


def _get_tg_client() -> httpx.Client:
    global _tg_client
    if _tg_client is None or _tg_client.is_closed:
        with _tg_lock:
            if _tg_client is None or _tg_client.is_closed:
                _tg_client = httpx.Client(timeout=10.0)
    return _tg_client


def make_invite_link(lead_token: str, bot_username: Optional[str] = None) -> str:
    username = bot_username or os.getenv('TELEGRAM_BOT_USERNAME', 't2b_sales_bot')
    return f'https://t.me/{username}?start={lead_token}'

class TelegramAdapter:
    """Telegram Bot API channel adapter with secret-token validation and deep linking."""

    def __init__(self, bot_token: Optional[str] = None, webhook_secret: Optional[str] = None):
        self.bot_token = bot_token or os.getenv('TELEGRAM_BOT_TOKEN', '')
        self.webhook_secret = webhook_secret or os.getenv('TELEGRAM_WEBHOOK_SECRET', '')

    def verify_signature(self, headers: Dict[str, str], expected_secret: Optional[str] = None) -> bool:
        sec = expected_secret if expected_secret is not None else self.webhook_secret
        if not sec:
            return False
        token = headers.get('X-Telegram-Bot-Api-Secret-Token') or headers.get('x-telegram-bot-api-secret-token', '')
        if not token:
            return False
        return hmac.compare_digest(token, sec)

    def send_text(self, recipient: str, text: str, tenant_id: str = 'default') -> Dict[str, Any]:
        # 1. Send Guard: verify recipient has not opted out
        from state_store import is_opted_out
        if is_opted_out(str(recipient)):
            logger.warning(f"Refusing Telegram message to opted-out recipient {recipient}")
            return {'ok': False, 'status': 'refused_optout', 'error': 'Recipient has opted out'}

        from src.channels.adapter import get_outbound_limiter
        limiter = get_outbound_limiter(tenant_id, 'telegram')
        if not limiter.consume(1):
            logger.warning(f'Outbound rate limit hit for Telegram chat {recipient}')
            return {'ok': False, 'error': 'rate_limited', 'retry_after_seconds': 1}

        if not self.bot_token or self.bot_token.startswith('test:') or self.bot_token.startswith('sk-'):
            logger.info(f'[TEST/MOCK] Sent Telegram message to {recipient}: {text[:60]}...')
            return {'ok': True, 'result': {'message_id': 12345, 'chat': {'id': recipient}}}

        url = f'https://api.telegram.org/bot{self.bot_token}/sendMessage'
        try:
            client = _get_tg_client()
            resp = client.post(url, json={'chat_id': recipient, 'text': text})
            return resp.json()
        except Exception as e:
            logger.error(f'Telegram sendMessage failed to {recipient}: {e}')
            return {'ok': False, 'error': str(e)}

    def parse_inbound(self, payload: Dict[str, Any]) -> Tuple[str, str, Dict[str, Any]]:
        message = payload.get('message', {})
        chat = message.get('chat', {})
        chat_id = str(chat.get('id', ''))
        text = (message.get('text') or '').strip()
        extra: Dict[str, Any] = {
            'message_id': message.get('message_id'),
            'date': message.get('date'),
            'from': message.get('from', {}),
            'chat': chat,
        }
        if text.startswith('/start'):
            parts = text.split(maxsplit=1)
            if len(parts) > 1:
                extra['lead_token'] = parts[1].strip()
        return chat_id, text, extra

    def handle_start_payload(self, chat_id: str, lead_token: str) -> Dict[str, Any]:
        import re
        from monitor import increment_counter

        if not lead_token or not re.match(r"^[A-Za-z0-9_-]{16,64}$", lead_token):
            logger.warning(f"Malformed lead token received on /start: {lead_token}")
            return {"ok": False, "error": "invalid link"}

        try:
            from state_store import upgrade_lead_to_telegram
            success = upgrade_lead_to_telegram(lead_token, chat_id)
            if success:
                increment_counter('telegram_upgraded')
                logger.info(f'Lead token {lead_token} resolved to Telegram chat_id {chat_id}')
                return {'ok': True, 'chat_id': chat_id, 'lead_token': lead_token}
            else:
                return {'ok': False, 'error': 'invalid link'}
        except Exception as e:
            logger.error(f'Failed upgrading lead to telegram: {e}')
            return {'ok': False, 'error': str(e)}
