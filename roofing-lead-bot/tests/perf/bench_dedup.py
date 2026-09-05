#!/usr/bin/env python3
"""Baseline benchmark for find_fuzzy_duplicate_lead (EVIDENCE agent, A4).

Measures the PRE-FIX cost of the fuzzy dedup scan at lead ingress
(state_store.find_fuzzy_duplicate_lead): a full 30-day table scan with a
per-row JSON parse, because there is no SQL pre-filter today.

Dataset: synthetic SQLite DB (~/t2b-synth DB in /tmp, never the real
user_state.db) with 10,000 leads over 30 days, realistic skewed name/zip
distribution, deliberate duplicate couples, plus a full-scan timing probe
to separate the SELECT/fetch cost from the fuzzy-loop cost.

Output: prints a summary table and writes raw JSON to
/tmp/t2b-perf-reports/a4-baseline-dedup.json

Run from repo root with the repo venv:
  cd /home/roni/Roni_workspace/t2b/roofing-lead-bot
  .venv/bin/python tests/perf/bench_dedup.py
"""

import json
import math
import os
import platform
import random
import statistics
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

# Ensure roofing-lead-bot is on the path (mirrors probe_latency.py pattern)
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
sys.path.insert(0, REPO_ROOT)

import state_store  # noqa: E402

DB_PATH = "/tmp/t2b-perf-db/bench_dedup.db"
LABEL = sys.argv[1] if len(sys.argv) > 1 else "baseline"
JSON_OUT = f"/tmp/t2b-perf-reports/a4-{LABEL}-dedup.json"

N_LEADS = 10_000
DAYS_SPAN = 30
N_QUERIES = 50
SEED = 20260905

FIRST_NAMES = (
    ["Robert", "Bob", "James", "John", "Michael", "David", "Carlos", "Jose",
     "Luis", "Juan", "Miguel", "Angel", "William", "Richard", "Mark", "Jorge",
     "Pedro", "Frank", "Antonio", "Chris"]
    + ["Aaron", "Adam", "Andrew", "Anthony", "Arthur", "Bryan", "Daniel", "Dennis",
       "Dylan", "Edward", "Ernest", "Felix", "George", "Gregory", "Hector", "Henry",
       "Israel", "Jack", "Jason", "Kevin", "Leo", "Lorenzo", "Manuel", "Mario",
       "Nathan", "Nelson", "Oscar", "Patrick", "Ramon", "Raymond", "Roger", "Samuel",
       "Scott", "Sergio", "Thomas", "Tony", "Victor", "Vincent", "Walter"]
)
LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis",
    "Rodriguez", "Martinez", "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson",
    "Thomas", "Taylor", "Moore", "Jackson", "Martin", "Lee", "Perez", "Thompson",
    "White", "Harris", "Sanchez", "Clark", "Ramirez", "Lewis", "Robinson", "Walker",
    "Young", "Allen", "King", "Wright", "Scott", "Torres", "Nguyen", "Hill", "Flores",
    "Green", "Adams", "Baker", "Rivera", "Campbell", "Mitchell", "Carter", "Reyes",
] + ["Bailey", "Fernandez", "Castillo", "Mendoza", "Griffin", "Duarte", "Vega",
     "Moreno", "Fuentes", "Campos", "Silva", "Vasquez", "Rojas", "Mora", "Cruz",
     "Aguilar", "Santos", "Quinn", "Becker", "Marsh", "Turner", "Cole", "Fox",
     "Hayes", "Lane"]
NICKNAMES = {"Robert": ["Bob", "Bobby", "Rob"], "James": ["Jim", "Jimmy"],
             "William": ["Bill", "Will"], "Richard": ["Rick", "Rich"],
             "Michael": ["Mike", "Mikey"], "Anthony": ["Tony"],
             "Christopher": ["Chris"], "Jonathan": ["Johnny"],
             "Thomas": ["Tommy", "Tom"]}
ZIPS = [
    "78701", "78702", "78703", "78704", "78705", "78717", "78723", "78727",
    "78731", "78735", "78741", "78745", "78748", "78749", "78753", "78754",
    "78756", "78757", "78758", "78759", "73301", "73344",
] + ["33101", "33125", "33127", "33132", "33134", "33135", "33139", "33142",
     "33144", "33145", "33147", "33150", "33155", "33156", "33165", "33172",
     "33174", "33176", "33178", "33180", "33186", "33239", "33054", "33055",
     "33056", "33012", "33015", "33018", "33030", "33101", "33109", "33116",
     "33125", "33126", "33129", "33130", "33131", "33133", "33136", "33137",
     "33138", "33140", "33141", "33143", "33146", "33149", "33152", "33160",
     "33161", "33162", "33163", "33166", "33167", "33168", "33169", "33170",
     "33173", "33179", "33181", "33183", "33184", "33185", "33188", "33189",
     "33190", "33192", "33193", "33194", "33195", "33196", "33199", "33206",
     "33231", "33233", "33234", "33238", "33239", "33242", "33243", "33245",
     "33247", "33255", "33256", "33257", "33261", "33265", "33266", "33280",
     "33283", "33296"]


def _name_zip_pool(rng: random.Random) -> List[Tuple[str, str, str]]:
    """Skewed (first, last, zip) pool: Zipf-ish weight on the first zips."""
    weights = [max(1, 90 - i) for i in range(len(ZIPS))]
    zips = rng.choices(ZIPS, weights=weights, k=N_LEADS * 2)
    pool = []
    for _ in range(N_LEADS):
        pool.append((rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES), zips.pop()))
    return pool


def seed_database(rng: random.Random) -> None:
    """Build the synthetic lead table directly over state_store's own conn.

    Insertion is a single transaction (executemany) for speed. created_at
    is spread over the last 30 days so the dedup '30 days' window sees
    everything the real table would.
    """
    # Point state_store at the synthetic DB BEFORE first connection.
    state_store.cleanup_connections()
    for ext in ["", "-wal", "-shm"]:
        p = DB_PATH + ext
        if os.path.exists(p):
            os.remove(p)
    state_store.DB_FILE = DB_PATH

    conn = state_store._get_conn()  # creates schema incl. `lead` table
    now_ts = time.time()

    rows = []
    pool = _name_zip_pool(rng)
    # Deliberate duplicate couples: the same (first,last,zip) repeated 2-4x
    # at different timestamps, so 'hit' queries actually hit.
    for _ in range(60):
        first, last, zip_ = rng.choice(pool)
        for _rep in range(rng.randint(2, 4)):
            pool.append((first, last, zip_))
    # A few exact 1:1 pairs of the SAME couple back-to-back.
    for _ in range(20):
        first, last, zip_ = rng.choice(pool)
        pool.append((first, last, zip_))

    for first, last, zip_ in pool[:N_LEADS]:
        created = now_ts - rng.random() * DAYS_SPAN * 86400
        # UTC: sqlite datetime('now') is UTC; localtime would misalign the window
        created_at = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(created))
        lead_data = json.dumps({
            "first_name": first,
            "last_name": last,
            "zip": zip_,
            "phone": f"+1512555{rng.randint(1000, 9999)}",
        })
        rows.append((f"lead_synth_{len(rows):06d}", "tenant_1", "roofing",
                     lead_data, "new", created_at))

    t0 = time.perf_counter()
    with conn:
        conn.executemany(
            "INSERT INTO lead (lead_id, tenant_id, vertical, lead_data, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
    t1 = time.perf_counter()
    n = conn.execute("SELECT COUNT(*) FROM lead").fetchone()[0]
    print(f"[seed] inserted {n} leads in {t1 - t0:.2f}s via state_store conn "
          f"(db: {DB_PATH})")
    assert n >= N_LEADS


def make_queries(rng: random.Random, conn) -> List[Dict[str, Any]]:
    """50 representative lookups mixed: hit-heavy, wrong-zip full scans,
    unknown names, and exact repeated queries."""
    sample = conn.execute(
        "SELECT lead_data, created_at FROM lead ORDER BY created_at DESC LIMIT 200"
    ).fetchall()
    sampled_rows = []
    for ld, ts in sample:
        d = json.loads(ld or "{}")
        sampled_rows.append((
            d.get("first_name", ""),
            d.get("last_name", ""),
            str(d.get("zip", "")).strip(),
        ))

    queries: List[Dict[str, Any]] = []

    # 1) 20 lookups from rows actually in the DB (mostly hits).
    for _ in range(20):
        first, last, zip_ = rng.choice(sampled_rows)
        nick = NICKNAMES.get(first)
        # ~half the time present as a nickname variant ('Bob' vs 'Robert')
        if nick and rng.random() < 0.5:
            first = rng.choice(nick)
        queries.append({"name": f"{first} {last}", "zip": zip_,
                        "category": "present"})

    # 2) 15 lookups: real zip distribution but a zip the name never had
    #    (guaranteed miss => full scan across all 10k rows, slow path).
    for _ in range(15):
        first, last, _zip_ = rng.choice(sampled_rows)
        wrong_zip = rng.choice([z for z in ZIPS if z != _zip_])
        queries.append({"name": f"{first} {last}", "zip": wrong_zip,
                        "category": "wrong_zip_miss"})

    # 3) 10 lookups: names not present at all.
    for _ in range(10):
        first = f"Zander{rng.randint(100, 999)}"  # invented name
        last = f"Novax{rng.randint(10, 99)}"      # invented name
        queries.append({"name": f"{first} {last}", "zip": rng.choice(ZIPS),
                        "category": "absent"})

    # 4) 5 lookups: exact duplicate couples, repeated (hot path for Twilio retry? no: ingress).
    for _ in range(5):
        first, last, zip_ = rng.choice(sampled_rows)
        queries.append({"name": f"{first} {last}", "zip": zip_,
                        "category": "exact_repeat"})
    return queries


def timed_fuzzy(name: str, zip_code: str, days: int = 30) -> Tuple[float, Optional[Dict[str, Any]]]:
    t0 = time.perf_counter()
    res = state_store.find_fuzzy_duplicate_lead(name=name, zip_code=zip_code, days=days)
    t1 = time.perf_counter()
    return (t1 - t0) * 1000.0, res


def machine_readings() -> Dict[str, Any]:
    mem_total_kb = 0
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    mem_total_kb = int(line.split()[1])
                    break
    except OSError:
        pass
    return {
        "host": platform.node(),
        "platform": platform.platform(),
        "python": sys.version,
        "cpu_count": os.cpu_count(),
        "mem_total_gb": round(mem_total_kb / 1024 / 1024, 2) if mem_total_kb else None,
        "load_avg": list(os.getloadavg()),
        "run_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def reference_full_scan(name: str, zip_code: str, days: int = 30):
    """Inlined PRE-FIX full-scan algorithm (state_store.find_fuzzy_duplicate_lead
    before the pre-filter fix). Used to time the old code inside this same
    process/dataset for an apples-to-apples comparison."""
    from rapidfuzz import fuzz
    from typing import Optional

    conn = state_store._get_conn()
    rows = conn.execute(
        "SELECT lead_id, lead_data, created_at FROM lead "
        "WHERE created_at >= datetime('now', ? || ' days')", (f"-{days}",)
    ).fetchall()

    clean_name = name.strip()
    clean_zip = str(zip_code).strip()

    for lead_id, lead_data_str, created_at in rows:
        try:
            data = json.loads(lead_data_str or "{}")
            lead_name = (data.get("name") or f"{data.get('first_name', '')} {data.get('last_name', '')}").strip()
            lead_zip = str(data.get("zip") or data.get("zip_code") or "").strip()

            if clean_zip and lead_zip and clean_zip == lead_zip:
                sim = fuzz.token_sort_ratio(clean_name, lead_name)
                if sim >= 80.0:
                    return {"lead_id": lead_id, "matched_name": lead_name,
                            "similarity": sim, "created_at": created_at}
        except Exception:
            pass
    return None


def main() -> int:
    rng = random.Random(SEED)
    print(f"=== A4 dedup [{LABEL}]: {N_LEADS} leads / {DAYS_SPAN} days / {N_QUERIES} queries ===")
    seed_database(rng)

    conn = state_store._get_conn()

    # Dedup pre-filter bookkeeping: count rows the pre-filter would silently
    # skip (normalized columns NULL) and try the fixer's own backfill when the
    # tree exposes it (prod does this once per process start).
    try:
        null_rows = conn.execute(
            "SELECT COUNT(*) FROM lead WHERE normalized_name IS NULL"
        ).fetchone()[0]
    except Exception:  # pre-fix tree: columns do not exist yet
        null_rows = None
    backfilled = 0
    if hasattr(state_store, "backfill_dedup_columns"):
        backfilled = state_store.backfill_dedup_columns(conn)
        null_rows = conn.execute(
            "SELECT COUNT(*) FROM lead WHERE normalized_name IS NULL").fetchone()[0]
    print(f"[dedup cols] rows with NULL normalized_name after seed+backfill: "
          f"{null_rows} (backfilled now: {backfilled})")

    # Raw full-scan component probe: the SELECT that the fuzzy loop consumes.
    t0 = time.perf_counter()
    scan_rows = conn.execute(
        "SELECT lead_id, lead_data, created_at FROM lead "
        "WHERE created_at >= datetime('now', ? || ' days')", (f"-{DAYS_SPAN}",)
    ).fetchall()
    scan_ms = (time.perf_counter() - t0) * 1000.0

    queries = make_queries(rng, conn)
    print(f"[scan] SELECT returned {len(scan_rows)} rows in {scan_ms:.1f} ms "
          f"({scan_ms / len(scan_rows):.3f} ms/row fetch + rowbuild)")

    # Warm-up (3 calls): python imports/path caches settled.
    for q in queries[:3]:
        timed_fuzzy(q["name"], q["zip"])
        reference_full_scan(q["name"], q["zip"])

    per_query_ms: List[float] = []
    ref_ms_list: List[float] = []
    hits = 0
    ref_hits = 0
    for q in queries:
        ms, res = timed_fuzzy(q["name"], q["zip"])
        per_query_ms.append(ms)
        if res is not None:
            hits += 1
        t0 = time.perf_counter()
        ref_res = reference_full_scan(q["name"], q["zip"])
        ref_ms_list.append((time.perf_counter() - t0) * 1000.0)
        if ref_res is not None:
            ref_hits += 1
        q["matched"] = bool(res)
        q["ref_matched"] = bool(ref_res)
        q["latency_ms"] = round(ms, 3)
        q["ref_latency_ms"] = round(ref_ms_list[-1], 3)

    per_query_ms.sort()
    ref_ms_list.sort()
    median_ms = statistics.median(per_query_ms)
    p95_ms = per_query_ms[max(0, math.ceil(0.95 * len(per_query_ms)) - 1)]
    mean_ms = statistics.mean(per_query_ms)
    ref_median_ms = statistics.median(ref_ms_list)
    ref_p95_ms = ref_ms_list[max(0, math.ceil(0.95 * len(ref_ms_list)) - 1)]
    ref_mean_ms = statistics.mean(ref_ms_list)
    p50_ops = 1000.0 / median_ms if median_ms > 0 else float("inf")
    mean_ops = 1000.0 / mean_ms if mean_ms > 0 else float("inf")
    ref_ops = 1000.0 / ref_median_ms if ref_median_ms > 0 else float("inf")

    report: Dict[str, Any] = {
        "script": "tests/perf/bench_dedup.py",
        "label": LABEL,
        "command": f"cd {REPO_ROOT} && .venv/bin/python tests/perf/bench_dedup.py {LABEL}",
        "tree_has_prefilter": hasattr(state_store, "backfill_dedup_columns"),
        "machine": machine_readings(),
        "dataset": {
            "n_leads": N_LEADS,
            "days_span": DAYS_SPAN,
            "sortable_zips": len(ZIPS),
            "names_pool": len(FIRST_NAMES) * len(LAST_NAMES),
            "db_path": DB_PATH,
            "db_size_bytes": os.path.getsize(DB_PATH),
            "scan_rows_returned": len(scan_rows),
            "scan_select_ms": round(scan_ms, 2),
            "scan_ms_per_row": round(scan_ms / len(scan_rows), 4),
            "dedup_columns_null_after_seed_backfill": null_rows,
            "rows_backfilled_by_fixer_backfill": backfilled,
        },
        "timing_new_find_fuzzy": {
            "n_queries": len(per_query_ms),
            "median_ms": round(median_ms, 3),
            "mean_ms": round(mean_ms, 3),
            "p95_ms": round(p95_ms, 3),
            "min_ms": round(min(per_query_ms), 3),
            "max_ms": round(max(per_query_ms), 3),
            "ops_per_sec_median": round(p50_ops, 2),
            "ops_per_sec_mean": round(mean_ops, 2),
            "hits": hits,
        },
        "timing_reference_full_scan_inline": {
            "n_queries": len(ref_ms_list),
            "median_ms": round(ref_median_ms, 3),
            "mean_ms": round(ref_mean_ms, 3),
            "p95_ms": round(ref_p95_ms, 3),
            "ops_per_sec_median": round(ref_ops, 2),
            "hits": ref_hits,
        },
        "per_query": queries,
        "note": "PRE-FIX label: no SQL pre-filter; every call scans all 30-day "
                "rows + json.loads each lead_data. FIXED label: pre-filter "
                "landed in the tree; dedup columns populated via the fixer's "
                "backfill before timing.",
    }
    os.makedirs(os.path.dirname(JSON_OUT), exist_ok=True)
    with open(JSON_OUT, "w") as f:
        json.dump(report, f, indent=2)
    print(f"[out] raw JSON -> {JSON_OUT}")

    print(f"\n{'Metric':<28} | {'current impl':<14} | {'inline ref (old)':<16}")
    print("-" * 62)
    print(f"{'median (ms)':<28} | {median_ms:<14.2f} | {ref_median_ms:<16.2f}")
    print(f"{'mean (ms)':<28} | {mean_ms:<14.2f} | {ref_mean_ms:<16.2f}")
    print(f"{'p95 (ms)':<28} | {p95_ms:<14.2f} | {ref_p95_ms:<16.2f}")
    print(f"{'min (ms)':<28} | {min(per_query_ms):<14.2f} | {min(ref_ms_list):<16.2f}")
    print(f"{'max (ms)':<28} | {max(per_query_ms):<14.2f} | {max(ref_ms_list):<16.2f}")
    print(f"{'ops/sec (median)':<28} | {p50_ops:<14.2f} | {ref_ops:<16.2f}")
    print(f"{'hits / queries':<28} | {hits}/{len(per_query_ms)} | {ref_hits}/{len(ref_ms_list)}")
    print(f"{'full-scan SELECT (ms)':<28} | {scan_ms:<14.1f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
