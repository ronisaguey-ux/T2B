"""Do-Not-Call scrubbing and an SMS eligibility gate.

Two compliance checks that decide whether a lead may be contacted, both local and
free — no per-record API:

  1. A DNC list. The federal DNC registry is not openly downloadable; the FTC provides
     access per area code, and the paid scrub services cost per record. What this module
     gives you is the mechanism: load whatever DNC numbers you are entitled to hold
     (your own opt-out history is the one list every sender is entitled to and must
     honour), keyed on the E.164 form, and check contacts against it. Loading from a
     file keeps the data the operator's responsibility rather than inventing a list.

  2. Line-type eligibility. This product sends SMS. A landline cannot receive one, so
     sending to it wastes a Twilio charge and damages sender reputation. contact_verify
     already classifies the line; this makes the send decision from that classification
     in one place.

`screen_lead` is the single decision function: given a lead dict, it returns whether the
lead is contactable and why not when it is not. Nothing here sends anything; it only
answers the question, so the caller stays in control.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from typing import Dict, Iterable, List, Optional, Sequence, Set

logger = logging.getLogger(__name__)

# Line types that CANNOT receive an SMS. FIXED_LINE_OR_MOBILE is ambiguous in the US
# NANP and is treated as sendable; VOIP usually works and is left to the caller's policy.
NON_SMS_LINE_TYPES = {"LANDLINE"}

_DIGITS = re.compile(r"\D")


def _e164_key(phone: str) -> str:
    """Last 10 digits of a number — the comparison key.

    The same US number appears as +13055551234, 305-555-1234 and 13055551234 across
    sources and DNC lists; the national significant number is what they share, so keying
    on the last 10 digits makes all three match without guessing a country code.
    """
    digits = _DIGITS.sub("", phone or "")
    # Fewer than 10 digits is not a phone number; return "" so junk never enters the
    # list and never silently matches. The last 10 digits are the national significant
    # number shared by +1/US and 10-digit forms.
    return digits[-10:] if len(digits) >= 10 else ""


class DncList:
    """An in-memory set of suppressed numbers, loaded from any of several sources."""

    def __init__(self) -> None:
        self._keys: Set[str] = set()
        self._lock = threading.Lock()
        self._sources: Dict[str, int] = {}

    def add(self, phone: str, source: str = "manual") -> bool:
        key = _e164_key(phone)
        if not key:
            return False
        with self._lock:
            self._keys.add(key)
            self._sources[source] = self._sources.get(source, 0) + 1
        return True

    def add_many(self, phones: Iterable[str], source: str = "bulk") -> int:
        added = 0
        with self._lock:
            for p in phones:
                key = _e164_key(p)
                if key:
                    self._keys.add(key)
                    added += 1
            if added:
                self._sources[source] = self._sources.get(source, 0) + added
        return added

    def load_file(self, path: str, source: Optional[str] = None) -> int:
        """Load suppressed numbers from a text file, one per line.

        Blank lines and '#' comments are ignored; anything with at least 10 digits is
        taken. A missing file is NOT an error — it means 'no extra list configured' —
        but it is logged once so an operator notices an empty scrub.
        """
        if not path or not os.path.exists(path):
            logger.info("DNC file not present (%s) — proceeding with no file-loaded list", path)
            return 0
        count = 0
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if self.add(line, source or f"file:{os.path.basename(path)}"):
                    count += 1
        logger.info("DNC file %s: loaded %d numbers", path, count)
        return count

    def is_suppressed(self, phone: str) -> bool:
        key = _e164_key(phone)
        return bool(key) and key in self._keys

    def __len__(self) -> int:
        return len(self._keys)

    def stats(self) -> Dict[str, int]:
        return dict(self._sources)


# The process-wide list. Loaded once from DNC_FILE when first used; callers may also
# add their own numbers (e.g. internal opt-outs) at runtime.
_default: Optional[DncList] = None
_default_lock = threading.Lock()


def default_list() -> DncList:
    global _default
    if _default is None:
        with _default_lock:
            if _default is None:
                lst = DncList()
                lst.load_file(os.environ.get("DNC_FILE", ""))
                _default = lst
    return _default


def is_opted_out_phone(phone: str) -> bool:
    """Check the process DNC list. Cheap; safe to call per record."""
    return default_list().is_suppressed(phone)


def screen_lead(lead: Dict, dnc: Optional[DncList] = None) -> Dict:
    """Decide whether a lead may be contacted by SMS, and why not.

    Returns the lead with `contactable` (bool) and `contact_block_reason` (str, empty
    when contactable). Reasons, in priority order:

      dnc           — the number is on a do-not-call / opt-out list
      invalid_phone — no usable number
      landline      — a fixed line, which cannot receive an SMS
      no_phone      — the record carries no number at all

    The line type is read from `phone_type` if contact_verify has already run, else
    derived here so a caller can screen a raw list without a separate pass.
    """
    lead = dict(lead)
    phone = str(lead.get("phone_number") or lead.get("phone_e164") or "").strip()

    if not phone:
        lead["contactable"] = False
        lead["contact_block_reason"] = "no_phone"
        return lead

    lst = dnc or default_list()
    if lst.is_suppressed(phone):
        lead["contactable"] = False
        lead["contact_block_reason"] = "dnc"
        return lead

    ltype = lead.get("phone_type")
    valid = lead.get("phone_valid")
    if ltype is None or valid is None:
        try:
            from contact_verify import validate_phone
            v = validate_phone(phone)
            ltype = ltype or v["line_type"]
            valid = v["is_valid"] if valid is None else valid
        except Exception:
            ltype = ltype or "UNKNOWN"
    if valid is False:
        lead["contactable"] = False
        lead["contact_block_reason"] = "invalid_phone"
        return lead
    if ltype in NON_SMS_LINE_TYPES:
        lead["contactable"] = False
        lead["contact_block_reason"] = "landline"
        return lead

    lead["contactable"] = True
    lead["contact_block_reason"] = ""
    return lead


def screen_leads(leads: Sequence[Dict], dnc: Optional[DncList] = None) -> List[Dict]:
    """Screen a batch. Every lead gains contactable + contact_block_reason."""
    return [screen_lead(l, dnc) for l in leads]


def summarise(leads: Sequence[Dict]) -> Dict[str, int]:
    """Counts by outcome, for a campaign report."""
    out: Dict[str, int] = {"contactable": 0}
    for l in leads:
        if l.get("contactable"):
            out["contactable"] += 1
        else:
            reason = l.get("contact_block_reason") or "unknown"
            out[reason] = out.get(reason, 0) + 1
    return out
