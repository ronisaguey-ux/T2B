import logging
import secrets
from functools import wraps
from flask import request, jsonify, g
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from config import settings

logger = logging.getLogger("security.sessions")


_per_boot_session_secret: str | None = None


def _get_dev_session_secret() -> str:
    global _per_boot_session_secret
    if not _per_boot_session_secret:
        _per_boot_session_secret = secrets.token_urlsafe(32)
    return _per_boot_session_secret


def get_serializer() -> URLSafeTimedSerializer:
    secret = settings.session_secret
    if not secret or secret.startswith("dev-"):
        if settings.environment.lower() == "production":
            raise RuntimeError("SESSION_SECRET must be configured in production and cannot start with 'dev-'")
        logger.warning(
            "SESSION_SECRET is empty or using insecure 'dev-' prefix in development — "
            "using a per-boot random key; all sessions reset on restart (a constant fallback would be forgeable)"
        )
        secret = _get_dev_session_secret()
    return URLSafeTimedSerializer(
        secret_key=secret,
        salt="t2b-session-token"
    )


def _lookup_contractor(contractor_id: str):
    """Row for a contractor id as a dict, or None. Imported lazily to avoid cycles."""
    try:
        from state_store import _get_conn
        row = _get_conn().execute(
            "SELECT contractor_id, email, session_epoch, role FROM contractor_account WHERE contractor_id = ?",
            (contractor_id,),
        ).fetchone()
        if row is None:
            return None
        return {"contractor_id": row[0], "email": row[1], "session_epoch": row[2], "role": row[3]}
    except Exception as e:  # DB not ready (tests/boot) — treat as no actor
        logger.debug(f"contractor lookup failed: {e}")
        return None


def create_session_token(data: dict) -> str:
    """Mint a token; embeds the actor's session_epoch when the account exists
    so password changes / logout-all can revoke outstanding tokens."""
    actor_id = data.get("contractor_id") or data.get("tenant_id") or data.get("user_id")
    row = _lookup_contractor(actor_id) if actor_id else None
    if row is not None:
        data = {**data, "epoch": row["session_epoch"]}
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

        contractor_id = payload.get("contractor_id") or payload.get("tenant_id") or payload.get("user_id")
        if not contractor_id:
            return jsonify({"error": "Invalid or expired session"}), 401

        # Actor validation: token must reference a real account, and the
        # account's session_epoch must match the one embedded at mint time.
        # This blocks forged/self-asserted identities (and stale tokens after
        # logout-all or password reset) even if a signing key leaks.
        row = _lookup_contractor(contractor_id)
        if row is None:
            return jsonify({"error": "Invalid or expired session"}), 401
        # AUTH-VULN-02: the epoch claim is REQUIRED, not optional.
        #
        # This read `if payload.get("epoch") is not None and ...`, so a token
        # minted without an epoch claim skipped the comparison entirely and
        # stayed valid after logout-all or a password reset — which is precisely
        # what revocation is for. Absence of the claim must fail closed.
        if payload.get("epoch") != row["session_epoch"]:
            return jsonify({"error": "Invalid or expired session"}), 401

        g.user = payload
        g.contractor_id = contractor_id
        g.is_admin = (row["role"] or "contractor") == "admin"
        g.session_epoch = row["session_epoch"]
        return f(*args, **kwargs)
    return decorated
