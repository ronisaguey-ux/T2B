"""Every process that occurs in T2B, with a priority score from 1 to 1000.

Owner: *"also u can build the same thing for t2b ... but obviously with diff priority lists cuz
diff stuff is done"*.

★ THE SCORE IS DERIVED FROM THE WORK, NOT CHOSEN. Two things decide it, same as helotron's
registry: **who is waiting** and **what it costs the machine**. A task with a human on the
other end of it outranks a batch job every time, and within that, the cheaper and faster it is
the higher it scores — so the thing that answers a text message in two seconds is admitted
before the thing that scans a hundred million public business records from S3.

★ WHY T2B'S LIST IS NOT HELOTRON'S. None of the same work happens here. There is no
humanizing, no PowerPoint, no study material, no AI detection. T2B's machine is: a conversation
that must answer a person, a lead that must be judged and stored, an outbound sequence that
sends on a rate limit, and a sourcing job that pulls Overture's Parquet from S3 through duckdb.
Scoring those on helotron's table would have given every one of them the wrong admission.

READS AS: `priority · wait_seconds` — wait_seconds is the promise made to the *user* before the
UI admits the server is busy (see `should_show_busy`).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

# ── The registry ────────────────────────────────────────────────────────────────
# Ordered highest-first for readability. `cpu_seconds`/`ram_mb` are the honest cost estimate
# the score is argued from, so a future session can audit WHY a task sits where it does
# instead of guessing at the number.
PRIORITY_REGISTRY: Dict[str, Dict[str, Any]] = {
    # ── A person is waiting on the other end of these ──────────────────────────
    "inbound_message": {
        "priority": 980, "wait_seconds": 30, "cpu_seconds": 2, "ram_mb": 60,
        "label": "Inbound SMS/Telegram turn",
        "why": "Someone texted the business and is watching for the reply. One light LLM call; "
               "the most latency-visible thing t2b runs.",
    },
    "lead_judge": {
        "priority": 960, "wait_seconds": 30, "cpu_seconds": 1, "ram_mb": 40,
        "label": "Local Laya lead judgment",
        "why": "Runs on the box, ~milliseconds, and decides keep/reject before anything "
               "expensive touches the lead. Cheapest real work in the system.",
    },
    "internal_command": {
        "priority": 950, "wait_seconds": 30, "cpu_seconds": 1, "ram_mb": 40,
        "label": "Operator command",
        "why": "An operator typing at the console; same latency expectation as a customer reply.",
    },
    "arbitration_turn": {
        "priority": 940, "wait_seconds": 60, "cpu_seconds": 4, "ram_mb": 90,
        "label": "Closing-turn arbitration",
        "why": "A buying conversation. Two LLM calls (candidates + judge) so it costs more than "
               "a plain turn, but a lost close is the most expensive outcome here.",
    },
    "lead_intake": {
        "priority": 920, "wait_seconds": 45, "cpu_seconds": 2, "ram_mb": 60,
        "label": "Lead intake from a form or webhook",
        "why": "A submission has just happened and must be acknowledged and stored. Fast, and "
               "the submitter is still on the page.",
    },

    # ── Lead processing: nobody is staring at a spinner, but it feeds the pipeline ──
    "lead_scoring": {
        "priority": 880, "wait_seconds": 60, "cpu_seconds": 1, "ram_mb": 40,
        "label": "Deterministic lead scoring",
        "why": "Pure computation over one lead. Cheap and quick, so it should not queue long.",
    },
    "ai_filter": {
        "priority": 800, "wait_seconds": 90, "cpu_seconds": 3, "ram_mb": 80,
        "label": "LLM lead filter",
        "why": "One model call per lead. Moderately heavy but it gates everything downstream, "
               "so it must not starve.",
    },
    "contact_enrich": {
        "priority": 750, "wait_seconds": 120, "cpu_seconds": 5, "ram_mb": 70,
        "label": "Contact / site enrichment",
        "why": "Network lookups against third parties we do not control. Slow because of their "
               "latency, not ours.",
    },
    "metrics_snapshot": {
        "priority": 700, "wait_seconds": 90, "cpu_seconds": 2, "ram_mb": 50,
        "label": "Metrics aggregation",
        "why": "Read-only aggregate. Light, but nothing is blocked waiting on it.",
    },

    # ── Outbound: rate-limited, network-bound, nobody waiting ──────────────────
    "sequence_plan": {
        "priority": 600, "wait_seconds": 150, "cpu_seconds": 3, "ram_mb": 60,
        "label": "Sequence planning",
        "why": "Builds the outreach plan for a lead. Cheap, but it is preparation, not delivery.",
    },
    "sequence_send": {
        "priority": 500, "wait_seconds": 240, "cpu_seconds": 4, "ram_mb": 60,
        "label": "Outbound sequence step",
        "why": "A send, on a deliberate rate limit. Slow on purpose and nobody is waiting for "
               "it — but it is the product, so it must not be starved by batch work.",
    },
    "report_export": {
        "priority": 420, "wait_seconds": 240, "cpu_seconds": 8, "ram_mb": 150,
        "label": "Report / lead export",
        "why": "Builds a CSV or spreadsheet over many rows. More memory than the interactive "
               "work and no one is blocked on it.",
    },

    # ── Batch: the heaviest things here, and the least urgent ──────────────────
    "campaign_run": {
        "priority": 320, "wait_seconds": 300, "cpu_seconds": 20, "ram_mb": 250,
        "label": "Lead campaign run",
        "why": "A whole batch of leads through filtering and outreach. Long-running by nature.",
    },
    "experiment_run": {
        "priority": 280, "wait_seconds": 300, "cpu_seconds": 20, "ram_mb": 200,
        "label": "A/B experiment batch",
        "why": "Analysis over a population. Nothing user-visible depends on its timing.",
    },
    "overture_query": {
        "priority": 150, "wait_seconds": 360, "cpu_seconds": 60, "ram_mb": 1200,
        "label": "Overture duckdb scan",
        "why": "STREAMING PARQUET FROM S3 through duckdb — the single heaviest thing t2b does, "
               "over a gigabyte of RSS and a long download. It is also pure discovery: nothing "
               "breaks if it waits, so it is admitted last.",
    },
    "lead_sourcing": {
        "priority": 140, "wait_seconds": 360, "cpu_seconds": 60, "ram_mb": 1200,
        "label": "Lead sourcing (Overture / CSV import)",
        "why": "Wraps overture_query and bulk file import. Same footprint, same patience.",
    },
}

DEFAULT_PRIORITY = 500
DEFAULT_WAIT_SECONDS = 180

# ── Anti-starvation ─────────────────────────────────────────────────────────────
# A low-priority task that has waited long enough must be able to pass a fresh high-priority
# one, or sourcing never runs on a busy box.
#
# ★ DERIVED, NOT PICKED. The climb must let the LOWEST-priority entry overtake the HIGHEST
# within its own patience window; otherwise the promise it makes the user is a lie. Lowest is
# 140, highest is 980, so the gap is 840 over the shortest window that must absorb it (30s,
# the inbound wait). 840/30 = 28.0/s. The helotron value (2.767/s) would have taken five
# minutes for sourcing to climb past a fresh text message — past the point where it either
# ran or was killed.
PRIORITY_AGING_PER_SEC = 28.0
MAX_AGE_BONUS = 900


def get_priority(process: str) -> int:
    """Priority score for a named process (1-1000, higher = admitted sooner)."""
    entry = PRIORITY_REGISTRY.get(process)
    return int(entry["priority"]) if entry else DEFAULT_PRIORITY


def wait_budget_seconds(process: str) -> float:
    """How long we keep promising before admitting the server is busy."""
    entry = PRIORITY_REGISTRY.get(process)
    return float(entry["wait_seconds"]) if entry else DEFAULT_WAIT_SECONDS


def describe(process: str) -> Dict[str, Any]:
    """Everything known about one process, for an admin surface or a test."""
    entry = PRIORITY_REGISTRY.get(process)
    if not entry:
        return {"process": process, "known": False, "priority": DEFAULT_PRIORITY,
                "wait_seconds": DEFAULT_WAIT_SECONDS}
    return {"process": process, "known": True, **entry}


def effective_priority(priority: int, waited_seconds: float) -> float:
    """Priority after aging. A long wait must be able to beat a fresh cheap task."""
    bonus = min(MAX_AGE_BONUS, max(0.0, waited_seconds) * PRIORITY_AGING_PER_SEC)
    return float(priority) + bonus


def should_show_busy(elapsed_seconds: float, process: Optional[str] = None) -> bool:
    """Whether the caller should now be told the server is busy rather than 'in progress'."""
    return float(elapsed_seconds) >= wait_budget_seconds(process or "")


def priority_table() -> List[Dict[str, Any]]:
    """The whole registry, highest score first — for a dashboard or an audit."""
    rows = [{"process": name, **entry} for name, entry in PRIORITY_REGISTRY.items()]
    return sorted(rows, key=lambda r: -int(r["priority"]))
