import hmac
import hashlib
import time
import random
import logging
from typing import Tuple, Dict

logger = logging.getLogger('security.otp')

_otp_store: Dict[str, dict] = {}
_otp_lock = __import__('threading').Lock()

OTP_TTL_SECONDS = 300  # 5 minutes
MAX_ATTEMPTS = 6
LOCKOUT_SECONDS = 900  # 15 minutes

def _normalize_target(target: str) -> str:
    return target.strip().lower()

def generate_otp(length: int = 6) -> str:
    return ''.join(random.choices('0123456789', k=length))

def request_otp(target: str, channel: str = 'sms') -> dict:
    target_key = _normalize_target(target)
    now = time.time()
    with _otp_lock:
        entry = _otp_store.get(target_key)
        if entry and entry.get('lockout_until', 0) > now:
            remaining = int(entry['lockout_until'] - now)
            return {
                'success': False,
                'error': 'Account locked out due to excessive failed attempts',
                'retry_after_seconds': remaining
            }

        code = generate_otp()
        code_hash = hashlib.sha256(code.encode()).hexdigest()
        _otp_store[target_key] = {
            'hash': code_hash,
            'expires_at': now + OTP_TTL_SECONDS,
            'attempts_left': MAX_ATTEMPTS,
            'lockout_until': 0,
            'channel': channel,
        }

    if channel in ('sms', 'phone'):
        try:
            from src.channels.sms import send_sms_message
            from config import settings
            msg = f'Your T2B verification code is: {code}. It expires in 5 minutes.'
            send_sms_message(target, msg, from_number=settings.t2b_otp_from)
        except Exception as e:
            logger.warning(f'Could not send SMS OTP to {target}: {e}')
    else:
        logger.info(f'OTP requested for {target}: code={code}')

    return {
        'success': True,
        'message': f'OTP sent via {channel}',
        'ttl_seconds': OTP_TTL_SECONDS
    }

def verify_otp(target: str, code: str) -> Tuple[bool, str]:
    target_key = _normalize_target(target)
    now = time.time()
    with _otp_lock:
        entry = _otp_store.get(target_key)
        if not entry:
            return False, 'No OTP request found for this target. Please request one.'

        if entry.get('lockout_until', 0) > now:
            return False, 'Account locked out. Try again later.'

        if entry['expires_at'] < now:
            return False, 'OTP has expired. Please request a new code.'

        code_hash = hashlib.sha256(code.strip().encode()).hexdigest()
        if hmac.compare_digest(entry['hash'], code_hash):
            del _otp_store[target_key]
            return True, 'Verification successful.'

        entry['attempts_left'] -= 1
        if entry['attempts_left'] <= 0:
            entry['lockout_until'] = now + LOCKOUT_SECONDS
            return False, 'Maximum attempts exceeded. Account locked out for 15 minutes.'

        return False, f'Invalid code. {entry["attempts_left"]} attempt(s) remaining.'
