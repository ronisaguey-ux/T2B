"""Disposable email domain blocklist.

`email-validator` (the real package) does not ship a disposable-address
blocklist, but the registration path needs one to stop trial farming. This
module owns the lookup so the list is data, not code, and can be refreshed
without touching a caller.

The vendored list is the maintained community blocklist
(https://github.com/disposable-email-domains/disposable-email-domains),
stored at data/disposable_email_blocklist.conf. A small built-in fallback keeps
the check working if the data file is missing, so registration never silently
stops enforcing.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import FrozenSet

_HERE = os.path.dirname(os.path.abspath(__file__))
_BLOCKLIST_PATH = os.path.join(_HERE, "data", "disposable_email_blocklist.conf")

_FALLBACK = frozenset({
    "mailinator.com", "tempmail.com", "10minutemail.com", "guerrillamail.com",
    "sharklasers.com", "trashmail.com", "yopmail.com", "dispostable.com",
})


@lru_cache(maxsize=1)
def _load() -> FrozenSet[str]:
    try:
        with open(_BLOCKLIST_PATH, "r", encoding="utf-8", errors="ignore") as fh:
            domains = {
                line.strip().lower()
                for line in fh
                if line.strip() and not line.startswith("#")
            }
        return frozenset(domains) or _FALLBACK
    except OSError:
        return _FALLBACK


def is_disposable(domain: str) -> bool:
    """True when the domain is a known disposable/temporary mail provider."""
    return (domain or "").strip().lower() in _load()


class _DisposableDomains:
    """Membership shim so existing `x in DISPOSABLE_DOMAINS` call sites keep working."""

    def __contains__(self, domain: object) -> bool:
        return isinstance(domain, str) and is_disposable(domain)

    def __iter__(self):
        return iter(_load())

    def __len__(self) -> int:
        return len(_load())


DISPOSABLE_DOMAINS = _DisposableDomains()

__all__ = ["DISPOSABLE_DOMAINS", "is_disposable"]
