import logging
from functools import wraps
from flask import request, jsonify, g
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from config import settings

logger = logging.getLogger("security.sessions")


def get_serializer() -> URLSafeTimedSerializer:
    secret = settings.session_secret
    if not secret:
        if settings.environment.lower() == "production":
            raise RuntimeError("SESSION_SECRET must be configured in production")
        logger.warning("SESSION_SECRET is empty in development")
        secret = "ephemeral-dev-session-secret"
    return URLSafeTimedSerializer(
        secret_key=secret,
        salt="t2b-session-token"
    )


def create_session_token(data: dict) -> str:
    s = get_serializer()
    return s.dumps(data)


def verify_session_token(token: str, max_age: int = 86400 * 7) -> dict | None:
    s = get_serializer()
    try:
        return s.loads(token, max_age=max_age)
    except (BadSignature, SignatureExpired) as e:
        logger.debug(f"Invalid session token: {e}")
        return None


def auth_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = None
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header.split(" ", 1)[1].strip()
        elif "t2b_session" in request.cookies:
            token = request.cookies.get("t2b_session")

        if not token:
            return jsonify({"error": "Authentication required"}), 401

        payload = verify_session_token(token)
        if not payload:
            return jsonify({"error": "Invalid or expired session"}), 401

        g.user = payload
        g.contractor_id = payload.get("contractor_id") or payload.get("tenant_id") or payload.get("user_id")
        return f(*args, **kwargs)
    return decorated
