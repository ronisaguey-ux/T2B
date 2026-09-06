import hmac
import logging
import secrets
import time
from functools import wraps
from flask import request, jsonify, make_response
from config import settings

logger = logging.getLogger("security.csrf")

CSRF_COOKIE = "t2b_csrf"
CSRF_TTL_SECONDS = 28800  # 8 hours


_per_boot_csrf_secret: str | None = None


def _get_dev_csrf_secret() -> str:
    global _per_boot_csrf_secret
    if not _per_boot_csrf_secret:
        _per_boot_csrf_secret = secrets.token_urlsafe(32)
    return _per_boot_csrf_secret


def _get_secret() -> str:
    secret = settings.csrf_secret or settings.session_secret
    if not secret or secret.startswith("dev-"):
        if settings.environment.lower() == "production":
            raise RuntimeError("CSRF_SECRET must be configured in production and cannot start with 'dev-'")
        logger.warning(
            "CSRF_SECRET is empty or using insecure 'dev-' prefix in development — "
            "using a per-boot random key; csrf tokens reset on restart (a constant fallback would be forgeable)"
        )
        secret = _get_dev_csrf_secret()
    return secret


def _sign(raw: str) -> str:
    return hmac.new(_get_secret().encode(), raw.encode(), "sha256").hexdigest()


def generate_csrf_token() -> str:
    """Generate and return a signed CSRF token string (raw.signature)."""
    raw = secrets.token_hex(24)
    return f"{raw}.{_sign(raw)}"


def issue_csrf_token() -> str:
    """Return a newly signed CSRF token."""
    return generate_csrf_token()


def set_csrf_cookie(resp, token: str = None) -> str:
    """Set the t2b_csrf cookie on a Flask response object."""
    if not token:
        token = issue_csrf_token()
    is_secure = settings.environment.lower() == "production"
    resp.set_cookie(
        CSRF_COOKIE,
        token,
        max_age=CSRF_TTL_SECONDS,
        httponly=False,
        samesite="Lax",
        secure=is_secure,
        path="/"
    )
    return token


def validate_csrf_token(token: str, cookie_token: str) -> bool:
    """Validate that token matches cookie_token and has a valid cryptographic signature."""
    if not token or not cookie_token:
        return False
    if "." not in token:
        return False
    raw, _, sig = token.rpartition(".")
    if not raw or not sig:
        return False
    if not hmac.compare_digest(_sign(raw), sig):
        return False
    return hmac.compare_digest(cookie_token, token)


def csrf_protect(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return f(*args, **kwargs)

        cookie_token = request.cookies.get(CSRF_COOKIE, "")
        # If client doesn't use cookie authentication (e.g. pure Bearer-token API calls), exempt
        if not cookie_token and "t2b_session" not in request.cookies:
            return f(*args, **kwargs)

        # If session cookie is present, CSRF cookie and valid matching header are required
        header_token = (
            request.headers.get("X-CSRF-Token")
            or (request.get_json(silent=True) or {}).get("csrf_token", "")
            or request.form.get("csrf_token", "")
        )

        if not validate_csrf_token(header_token, cookie_token):
            return jsonify({"error": "CSRF token invalid. Refresh the page and retry."}), 403

        return f(*args, **kwargs)
    return decorated
