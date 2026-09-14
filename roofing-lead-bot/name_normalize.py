"""Name canonicalization for lead deduplication.

This logic used to live in a repo-root ``rapidfuzz/`` package that shadowed the
real ``rapidfuzz`` install. That shim silently replaced a properly maintained
library, and its ``token_sort_ratio`` was nickname-aware in a way the real
library is not — so removing the shim without moving this code here would have
changed dedup semantics and left old rows (backfilled with canonicalized
nicknames) unable to match new ones.

The mapping is deliberately small and explicit. It is not a general
first-name database; it covers the variants that actually appear in US
contractor lead lists.
"""

from __future__ import annotations

import re
from typing import List

NICKNAME_MAP = {
    "bob": "robert",
    "bobby": "robert",
    "rob": "robert",
    "bill": "william",
    "billy": "william",
    "will": "william",
    "jim": "james",
    "jimmy": "james",
    "mike": "michael",
    "dave": "david",
    "dan": "daniel",
    "danny": "daniel",
    "tom": "thomas",
    "tommy": "thomas",
    "chris": "christopher",
    "dick": "richard",
    "rick": "richard",
}


def canonical_tokens(name_text: str) -> List[str]:
    """Lowercase word tokens with nicknames mapped to a canonical form."""
    tokens = re.findall(r"\w+", (name_text or "").lower())
    return [NICKNAME_MAP.get(t, t) for t in tokens]


def canonical_text(name_text: str) -> str:
    """Canonical tokens joined by a single space.

    Both the dedup pre-filter key and the fuzzy scorer normalize through this,
    so a stored key and a query key can never disagree about what "Bob Smith"
    means.
    """
    return " ".join(canonical_tokens(name_text))


def sorted_token_key(name_text: str) -> str:
    """Canonical tokens sorted — order-insensitive form used for dedup keys."""
    return " ".join(sorted(canonical_tokens(name_text)))


__all__ = ["NICKNAME_MAP", "canonical_tokens", "canonical_text", "sorted_token_key"]
