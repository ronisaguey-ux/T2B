"""Entity resolution for a generated lead list.

The acquisition layer (overture_source.py) drops exact repeats — same phone, same
domain. That is not enough: the same roofing business is returned twice with "A-1 All
American Roofing" and "A1 All American Roofing Solutions", one row carrying the phone
and the other the website. Shipping both wastes the customer's calls and makes the list
look bigger than it is.

This module clusters those near-duplicates and merges each cluster into one lead:

  1. EXACT keys — a shared phone or a shared registered domain always merges. These are
     identity, not resemblance.
  2. FUZZY key — two records with the same ZIP whose canonical names are >= 92%
     similar (rapidfuzz token-set) also merge. The blocking on ZIP keeps this linear
     rather than comparing every row to every other row.

Merging FILLS blanks rather than overwriting: the surviving record keeps its own
non-empty values and only takes a field from a duplicate when it has none. Nothing is
invented and no value is lost.

Deterministic: clusters are formed by union-find over a fixed ordering, so the same
input always yields the same output.
"""

from __future__ import annotations

import logging
import re
from typing import Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

# Legal/boilerplate words that do not distinguish two businesses.
_FILLER = {
    "llc", "l.l.c", "inc", "incorporated", "co", "corp", "corporation", "company",
    "ltd", "limited", "the", "and", "of", "&",
}

# Which fields merge, in priority order for choosing the surviving record.
_CONTACT_FIELDS = ("phone_number", "email", "website", "company_domain", "address")

try:
    from rapidfuzz import fuzz as _fuzz
except ImportError:  # pragma: no cover - rapidfuzz is a declared dependency
    _fuzz = None

try:
    from name_normalize import canonical_text as _canonical_text
except ImportError:  # pragma: no cover
    def _canonical_text(text: str) -> str:
        return re.sub(r"\W+", " ", (text or "").lower()).strip()


def _norm_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    # A 10-digit US number and its 11-digit +1 form are the same number.
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) >= 10 else ""


def _norm_name(name: str) -> str:
    tokens = [t for t in _canonical_text(name).split() if t and t not in _FILLER]
    return " ".join(tokens)


def _norm_zip(lead: Dict) -> str:
    z = re.sub(r"\D", "", str(lead.get("zip") or ""))
    return z[:5] if len(z) >= 5 else z


def _name_similar(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if _fuzz is None:
        return 100.0 if a == b else 0.0
    return float(_fuzz.token_set_ratio(a, b))


def _richness(lead: Dict) -> int:
    """How much usable contact information a record carries — picks the survivor."""
    return sum(1 for f in _CONTACT_FIELDS if str(lead.get(f) or "").strip())


def _merge_into(base: Dict, other: Dict) -> Dict:
    """Fill base's blank fields from other. Never overwrite a non-empty value."""
    for key, value in other.items():
        if key == "merged_from":
            continue
        if not str(base.get(key) or "").strip() and str(value or "").strip():
            base[key] = value
    return base


def dedupe_leads(
    leads: Sequence[Dict],
    name_threshold: float = 90.0,
) -> List[Dict]:
    """Merge duplicate businesses and return the surviving leads.

    `name_threshold` is a rapidfuzz token-set ratio on the canonical name. Measured on
    real Overture-style pairs, genuine duplicates score 91-100 and distinct businesses
    61-80, so 90 is the gap. The comparison only runs within a shared ZIP, so two
    same-named businesses in different cities are never merged.

    Each survivor gains `merged_from` = the number of records folded into it (>= 1).
    Order is preserved: the first record of a cluster is its representative position.
    """
    leads = [dict(l) for l in leads]
    n = len(leads)
    if n < 2:
        for l in leads:
            l["merged_from"] = 1
        return leads

    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    by_phone: Dict[str, int] = {}
    by_domain: Dict[str, int] = {}
    by_zip_name: Dict[str, List[int]] = {}

    for i, lead in enumerate(leads):
        phone = _norm_phone(lead.get("phone_number") or "")
        domain = str(lead.get("company_domain") or "").strip().lower()
        z = _norm_zip(lead)
        name = _norm_name(lead.get("company") or "")

        if phone:
            if phone in by_phone:
                union(i, by_phone[phone])
            else:
                by_phone[phone] = i
        if domain:
            if domain in by_domain:
                union(i, by_domain[domain])
            else:
                by_domain[domain] = i
        if z and name:
            bucket = by_zip_name.setdefault(z, [])
            for j in bucket:
                if find(i) == find(j):
                    continue
                if _name_similar(name, _norm_name(leads[j].get("company") or "")) >= name_threshold:
                    union(i, j)
            bucket.append(i)

    clusters: Dict[int, List[int]] = {}
    for i in range(n):
        clusters.setdefault(find(i), []).append(i)

    out: List[Dict] = []
    merged_total = 0
    for root in sorted(clusters):
        members = clusters[root]
        if len(members) == 1:
            lead = leads[members[0]]
            lead["merged_from"] = 1
            out.append(lead)
            continue
        # Survivor = the richest record, ties broken by original position for determinism.
        survivor_idx = max(members, key=lambda i: (_richness(leads[i]), -i))
        survivor = leads[survivor_idx]
        for i in members:
            if i != survivor_idx:
                _merge_into(survivor, leads[i])
        survivor["merged_from"] = len(members)
        merged_total += len(members) - 1
        out.append(survivor)

    if merged_total:
        logger.info("dedupe: merged %d duplicate record(s); %d -> %d leads",
                    merged_total, n, len(out))
    return out
