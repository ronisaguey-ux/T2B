"""Contact verification — the difference between a list and a callable list.

Two things make a lead list expensive to use: phone numbers that cannot receive a
text, and email addresses that bounce. Both are checked here with local, keyless
tools, so verification costs nothing per record and never touches a paid API.

  - Phones: Google's libphonenumber (the `phonenumbers` package). Offline, exact,
    and it knows line type — a landline cannot receive the SMS this product sends,
    so shipping one wastes a Twilio send and damages sender reputation. It also
    normalizes every number to E.164 for dedupe.
  - Email: DNS MX lookup by default (fast, universally allowed). An optional real
    SMTP handshake (RCPT, never DATA) can confirm a mailbox without sending anything,
    but outbound port 25 is blocked on many hosts and greylisting is common, so it is
    opt-in and its failure is reported as UNVERIFIED rather than UNDELIVERABLE.

Nothing here rewrites a lead's contact values: it only adds verification fields, so a
caller can still see what was originally scraped.
"""

from __future__ import annotations

import logging
import re
import socket
from typing import Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

# Region used when a number has no country code. This product is US-first; a caller
# can override. A wrong region mostly yields "invalid", never a wrong-but-valid number.
DEFAULT_REGION = "US"

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")

# Line types that can receive an SMS. FIXED_LINE_OR_MOBILE is the ambiguous US NANP
# case and is treated as sendable; VOIP often works but is flagged separately.
SMS_CAPABLE = {"MOBILE", "FIXED_LINE_OR_MOBILE"}

_mx_cache: Dict[str, Dict] = {}


def validate_phone(raw: str, default_region: str = DEFAULT_REGION) -> Dict:
    """Parse and classify a phone number. Never raises; returns a status dict.

    Keys: is_valid, e164, national, line_type, can_receive_sms, region, carrier,
    reason (when invalid).
    """
    out = {
        "is_valid": False, "e164": "", "national": "", "line_type": "UNKNOWN",
        "can_receive_sms": False, "region": "", "carrier": "", "reason": "",
    }
    text = (raw or "").strip()
    if not text:
        out["reason"] = "EMPTY"
        return out
    try:
        import phonenumbers
        from phonenumbers import carrier as _carrier, geocoder as _geocoder, number_type
    except ImportError:
        out["reason"] = "PHONENUMBERS_UNAVAILABLE"
        return out

    try:
        parsed = phonenumbers.parse(text, default_region)
    except phonenumbers.NumberParseException as exc:
        out["reason"] = f"PARSE_FAILURE:{getattr(exc, 'error_type', 'unknown')}"
        return out

    if not phonenumbers.is_valid_number(parsed):
        out["reason"] = "INVALID_NUMBER"
        return out

    type_map = {
        phonenumbers.PhoneNumberType.MOBILE: "MOBILE",
        phonenumbers.PhoneNumberType.FIXED_LINE: "LANDLINE",
        phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE: "FIXED_LINE_OR_MOBILE",
        phonenumbers.PhoneNumberType.VOIP: "VOIP",
        phonenumbers.PhoneNumberType.TOLL_FREE: "TOLL_FREE",
        phonenumbers.PhoneNumberType.PREMIUM_RATE: "PREMIUM_RATE",
        phonenumbers.PhoneNumberType.SHARED_COST: "SHARED_COST",
        phonenumbers.PhoneNumberType.PERSONAL_NUMBER: "PERSONAL_NUMBER",
        phonenumbers.PhoneNumberType.PAGER: "PAGER",
        phonenumbers.PhoneNumberType.UAN: "UAN",
        phonenumbers.PhoneNumberType.VOICEMAIL: "VOICEMAIL",
    }
    ltype = type_map.get(number_type(parsed), "UNKNOWN")
    out.update({
        "is_valid": True,
        "e164": phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164),
        "national": phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.NATIONAL),
        "line_type": ltype,
        "can_receive_sms": ltype in SMS_CAPABLE,
        "region": _geocoder.description_for_number(parsed, "en") or "",
        "carrier": _carrier.name_for_number(parsed, "en") or "",
    })
    return out


def probe_mx(domain: str) -> Dict:
    """DNS MX lookup for a domain, cached in-process. Keys: has_mx, mx, reason."""
    d = (domain or "").strip().lower().rstrip(".")
    if not d:
        return {"has_mx": False, "mx": "", "reason": "EMPTY"}
    if d in _mx_cache:
        return _mx_cache[d]
    try:
        import dns.resolver
    except ImportError:
        return {"has_mx": False, "mx": "", "reason": "DNSPYTHON_UNAVAILABLE"}
    try:
        answers = dns.resolver.resolve(d, "MX")
        if answers:
            best = sorted(answers, key=lambda r: r.preference)[0]
            res = {"has_mx": True, "mx": str(best.exchange).rstrip("."), "reason": ""}
        else:
            res = {"has_mx": False, "mx": "", "reason": "NULL_MX"}
    except Exception as exc:
        res = {"has_mx": False, "mx": "", "reason": f"DNS_ERROR:{type(exc).__name__}"}
    _mx_cache[d] = res
    return res


def _read_line(sock: "socket.socket", limit: int = 1024) -> str:
    try:
        return sock.recv(limit).decode("utf-8", errors="ignore")
    except OSError:
        return ""


def smtp_verify(email: str, sender_domain: str = "t2bleads.com",
                timeout: float = 6.0) -> Dict:
    """Handshake-level mailbox check via RCPT (no message is ever sent).

    Returns status: DELIVERABLE / UNDELIVERABLE / CATCH_ALL / UNVERIFIED (server
    refused or greylisted) / NO_MX / INVALID_SYNTAX / PORT_BLOCKED / TIMEOUT.

    Cloud and residential hosts often block outbound :25 — that surfaces as
    PORT_BLOCKED and must never be read as an undeliverable address.
    """
    email = (email or "").strip()
    if not _EMAIL_RE.match(email):
        return {"status": "INVALID_SYNTAX", "mx": "", "detail": ""}
    domain = email.split("@", 1)[1].lower()
    mx = probe_mx(domain)
    if not mx["has_mx"]:
        return {"status": "NO_MX", "mx": "", "detail": mx.get("reason", "")}

    try:
        sock = socket.create_connection((mx["mx"], 25), timeout=timeout)
    except (socket.timeout, TimeoutError):
        return {"status": "TIMEOUT", "mx": mx["mx"], "detail": ""}
    except (ConnectionRefusedError, PermissionError, OSError) as exc:
        # Distinguish "port 25 blocked locally" from "server refused" where we can.
        status = "PORT_BLOCKED" if isinstance(exc, (PermissionError,)) or getattr(exc, "errno", None) in (13, 101, 111) else "UNVERIFIED"
        return {"status": status, "mx": mx["mx"], "detail": str(exc)[:120]}

    try:
        sock.settimeout(timeout)
        banner = _read_line(sock)
        if not banner.startswith("220"):
            return {"status": "UNVERIFIED", "mx": mx["mx"], "detail": banner[:80]}
        sock.sendall(f"HELO {sender_domain}\r\n".encode())
        _read_line(sock)
        sock.sendall(f"MAIL FROM:<check@{sender_domain}>\r\n".encode())
        _read_line(sock)
        sock.sendall(f"RCPT TO:<{email}>\r\n".encode())
        resp = _read_line(sock)
        try:
            sock.sendall(b"QUIT\r\n")
        except OSError:
            pass
    except (socket.timeout, TimeoutError):
        return {"status": "TIMEOUT", "mx": mx["mx"], "detail": ""}
    except OSError as exc:
        return {"status": "UNVERIFIED", "mx": mx["mx"], "detail": str(exc)[:120]}
    finally:
        try:
            sock.close()
        except OSError:
            pass

    code = resp[:3]
    if code == "250":
        return {"status": "DELIVERABLE", "mx": mx["mx"], "detail": resp.strip()[:120]}
    if code in ("550", "551", "553"):
        return {"status": "UNDELIVERABLE", "mx": mx["mx"], "detail": resp.strip()[:120]}
    if code.startswith("4"):
        return {"status": "UNVERIFIED", "mx": mx["mx"], "detail": resp.strip()[:120]}
    return {"status": "UNVERIFIED", "mx": mx["mx"], "detail": resp.strip()[:120]}


def verify_leads(leads: Sequence[Dict], check_email: bool = False) -> List[Dict]:
    """Annotate every lead with phone verification, and optionally email status.

    Phone fields added: phone_valid, phone_e164, phone_type, phone_can_sms,
    phone_region. Email fields added: email_status — "missing", "syntax", "no_mx",
    or (with check_email) a handshake status such as DELIVERABLE/UNVERIFIED.

    Original values are never overwritten.
    """
    out: List[Dict] = []
    for lead in leads:
        lead = dict(lead)
        raw_phone = lead.get("phone_number") or ""
        v = validate_phone(raw_phone)
        lead["phone_valid"] = v["is_valid"]
        lead["phone_type"] = v["line_type"]
        lead["phone_can_sms"] = v["can_receive_sms"]
        if v["is_valid"]:
            lead["phone_e164"] = v["e164"]
            if v.get("region"):
                lead["phone_region"] = v["region"]

        addr = (lead.get("email") or "").strip()
        if not addr:
            lead["email_status"] = "missing"
        elif not _EMAIL_RE.match(addr):
            lead["email_status"] = "syntax"
        elif check_email:
            lead["email_status"] = smtp_verify(addr)["status"]
        else:
            dom = addr.split("@", 1)[1].lower()
            lead["email_status"] = "mx" if probe_mx(dom)["has_mx"] else "no_mx"
        out.append(lead)
    return out
