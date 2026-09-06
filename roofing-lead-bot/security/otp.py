import hmac
import hashlib
import time
import secrets
import string
import logging
import re
from typing import Tuple, Dict

logger = logging.getLogger('security.otp')

_otp_store: Dict[str, dict] = {}
_otp_lock = __import__('threading').Lock()

OTP_TTL_SECONDS = 300  # 5 minutes
MAX_ATTEMPTS = 6
LOCKOUT_SECONDS = 900  # 15 minutes

def _normalize_target(target: str) -> str:
    # M-03: Strip CR, LF, nulls to prevent log injection and header splitting
    clean = re.sub(r"[\r\n\t\x00-\x1f]", "", str(target)).strip().lower()
    return clean

def generate_otp(length: int = 6) -> str:
    # M-02: Cryptographically secure random digit generation using secrets
    return ''.join(secrets.choice(string.digits) for _ in range(length))

def request_otp(target: str, channel: str = 'sms') -> dict:
    target_key = _normalize_target(target)
    if not target_key:
        return {'success': False, 'error': 'Invalid target'}

    # M-02: Only allow channels with real delivery
    if channel not in ('sms', 'phone'):
        return {
            'success': False,
            'error': f"Channel '{channel}' is not supported. Please use SMS.",
            'supported_channels': ['sms']
        }

    now = time.time()
    with _otp_lock:
        entry = _otp_store.get(target_key)
        # Check active lockout
        if entry and (entry.get('lockout_until', 0) > now or entry.get('attempts_left', 1) <= 0):
            lockout_until = entry.get('lockout_until', 0)
            remaining = int(max(1, lockout_until - now)) if lockout_until > now else LOCKOUT_SECONDS
            return {
                'success': False,
                'error': 'Account locked out due to excessive failed attempts',
                'retry_after_seconds': remaining
            }

        # Prevent bypassing lockout by carrying over remaining attempts if active code is unexpired
        attempts = MAX_ATTEMPTS
        if entry and entry.get('expires_at', 0) > now:
            attempts = min(MAX_ATTEMPTS, entry.get('attempts_left', MAX_ATTEMPTS))
            if attempts <= 0:
                entry['lockout_until'] = now + LOCKOUT_SECONDS
                return {
                    'success': False,
                    'error': 'Account locked out due to excessive failed attempts',
                    'retry_after_seconds': LOCKOUT_SECONDS
                }

        code = generate_otp()
        code_hash = hashlib.sha256(code.encode()).hexdigest()
        _otp_store[target_key] = {
            'hash': code_hash,
            'expires_at': now + OTP_TTL_SECONDS,
            'attempts_left': attempts,
            'lockout_until': 0,
            'channel': channel,
        }

    # M-02: NEVER log cleartext OTP code
    masked_target = f"{target_key[:4]}****" if len(target_key) > 4 else "****"
    logger.info(f'OTP requested for {masked_target} via {channel}')

    try:
        from src.channels.sms import send_sms_message
        from config import settings
        msg = f'Your T2B verification code is: {code}. It expires in 5 minutes.'
        send_sms_message(target_key, msg, from_number=settings.t2b_otp_from)
    except Exception as e:
        logger.warning(f'Could not send SMS OTP to {masked_target}: {e}')

    return {
        'success': True,
        'message': f'OTP sent via {channel}',
        'ttl_seconds': OTP_TTL_SECONDS
    }

def verify_otp(target: str, code: str) -> Tuple[bool, str]:
    target_key = _normalize_target(target)
    clean_code = re.sub(r"[\r\n\t\x00-\x1f]", "", str(code)).strip()
    now = time.time()
    with _otp_lock:
        entry = _otp_store.get(target_key)
        if not entry:
            return False, 'No OTP request found for this target. Please request one.'

        if entry.get('lockout_until', 0) > now or entry.get('attempts_left', 1) <= 0:
            return False, 'Account locked out. Try again later.'

        if entry['expires_at'] < now:
            # Clean up expired un-locked entry to avoid state leak
            _otp_store.pop(target_key, None)
            return False, 'OTP has expired. Please request a new code.'

        code_hash = hashlib.sha256(clean_code.encode()).hexdigest()
        if hmac.compare_digest(entry['hash'], code_hash):
            _otp_store.pop(target_key, None)
            return True, 'Verification successful.'

        entry['attempts_left'] -= 1
        if entry['attempts_left'] <= 0:
            entry['lockout_until'] = now + LOCKOUT_SECONDS
            return False, 'Maximum attempts exceeded. Account locked out for 15 minutes.'

        return False, f'Invalid code. {entry["attempts_left"]} attempt(s) remaining.'
