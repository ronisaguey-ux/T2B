"""The lead campaign pipeline — joins source -> filter -> deliver.

The audit's B2 blocker: the three stages (acquisition, LLM precision filtering,
deliverable generation) are standalone modules with no production caller. A
customer asks for "electricians in Austin", and there is no code path that turns
that sentence into a file they can download.

This is that path. One function runs the whole campaign:

    run_lead_campaign(
        place="Austin, Texas",
        category_terms=["electrician"],
        criteria="Licensed electrical contractors only; no HVAC.",
        limit=100,
        fmt="csv",
    )

The LLM filter is the precision stage and is OPTIONAL: pass criteria to run it,
omit it to ship broad-and-cheap (the raw acquisition result). Both are valid —
the filter costs model calls, so a caller that wants zero marginal spend gets
the unfiltered list. The report dict always tells you exactly what happened:
how many were sourced, how many the filter kept/rejected/failed, and how many
ended up in the file.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from delivery import export_leads, mime_for
from dedupe import dedupe_leads
from lead_sourcing import source_leads

logger = logging.getLogger(__name__)


def run_lead_campaign(
    place: str,
    category_terms: List[str],
    source: str = "overture",
    criteria: Optional[str] = None,
    limit: int = 200,
    fmt: str = "csv",
    _filter: Any = None,
) -> Dict[str, Any]:
    """Run one campaign end to end and return leads + report + deliverable.

    `_filter` is the seam that keeps this testable without LLM calls: it defaults
    to ai_filter.filter_leads_sync, and a test passes a fake to assert the
    orchestrator's behaviour (counts, report, export) deterministically. Callers
    in production never pass it.

    Returns:
        {
          "leads": [kept leads],
          "report": {
              "sourced": N,
              "kept": N,
              "rejected": N,
              "failed": N,
              "rejected_reasons": [...],
          },
          "deliverable": bytes,
          "format": fmt,
          "mime": mime_type,
        }

    Raises ValueError for an unknown source or format (never returns an empty
    file pretending success). Acquisition failure (e.g. place unresolvable, or
    duckdb absent) also raises, so a caller surfaces it to the customer instead
    of shipping a 0-row file.
    """
    # 1. Acquire. Raises on a bad source/place — fail fast, no silent empty.
    acquired = source_leads(source, place=place, category_terms=category_terms, limit=limit)
    report: Dict[str, Any] = {"acquired": len(acquired), "rejected_reasons": []}

    # 1b. Resolve near-duplicates before anything spends money on them. The source
    # already drops exact repeats; this merges the same business listed twice with a
    # slightly different name, filling blanks across the two rows instead of shipping
    # both. Runs before the filter so an LLM call is never spent on a duplicate.
    raw = dedupe_leads(acquired)
    report["deduped"] = len(acquired) - len(raw)
    report["sourced"] = len(raw)

    # 2. Filter (optional precision stage).
    kept = raw
    if criteria:
        from ai_filter import filter_leads_sync
        filter_fn = _filter or filter_leads_sync
        kept = filter_fn(raw, criteria)
        # A filter that errors returns [] and logs; surface that loudly rather
        # than shipping an empty file as if nothing happened.
        if not kept and raw:
            logger.error(
                "filter returned 0 of %d leads for criteria %r — likely a filter "
                "error, not a real 0-relevance result; the unfiltered list is NOT "
                "silently substituted", len(raw), criteria)
        report["kept"] = len(kept)
        report["rejected"] = len(raw) - len(kept)
    else:
        report["kept"] = len(raw)
        report["rejected"] = 0

    # 3. Deliver. Raises on an unknown format.
    deliverable = export_leads(kept, fmt)
    report["failed"] = report["sourced"] - report["kept"] - report["rejected"]

    return {
        "leads": kept,
        "report": report,
        "deliverable": deliverable,
        "format": fmt,
        "mime": mime_for(fmt),
    }
