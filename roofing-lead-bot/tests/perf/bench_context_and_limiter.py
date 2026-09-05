#!/usr/bin/env python3
"""A4 baseline probes: rolling context append + per-user rate limiter growth.

Two hot paths measured with run-artifacts (every number below is produced by
this executed script, never estimated):

  1. `_append_context` (app.py) — runs on EVERY inbound turn. Latency over
     2000 turns (median/p95), output bytes produced per turn, and peak
     transient allocation for the long-window stress case: OLD implementation
     (full concat + slice, inlined below as reference) vs the implementation
     present in the tree at run time.

  2. `_get_user_rate_limiter` (app.py) — creates a per-user
     TokenBucketRateLimiter + bookkeeping on first message. 20,000 fake users
     are inserted through the real getter; memory growth (tracemalloc net +
     RSS peak delta) is measured in bytes/user, then extrapolated to 1M users
     and the eviction steady-state ceiling.

NOTE: the fixer batch works in this same working tree. Run timestamp + the
state of the eviction callables are recorded so the artifact is unambiguous.

Run from repo root with the repo venv:
  cd /home/roni/Roni_workspace/t2b/roofing-lead-bot
  .venv/bin/python tests/perf/bench_context_and_limiter.py
"""

import json
import os
import platform
import random
import statistics
import sys
import time

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
sys.path.insert(0, REPO_ROOT)

JSON_OUT = "/tmp/t2b-perf-reports/a4-baseline-context-limiter.json"

N_TURNS = 2000
N_USERS = 20_000
SEED = 20260905


def machine_readings() -> dict:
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


def bench_append_context() -> dict:
    """2000 turns of _append_context: latency, output bytes, worst-case allocs."""
    from app import _append_context, MAX_CONTEXT_LENGTH
    from sys import getsizeof

    def ref_old(existing: str, entry: str) -> str:
        """PRE-FIX implementation (app.py before this batch): concat + strip + slice."""
        return (f"{existing}\n{entry}").strip()[-MAX_CONTEXT_LENGTH:]

    rng = random.Random(SEED)
    words = ["need", "roofing", "estimate", "quote", "repair", "leak", "shingle",
             "storm", "insurance", "price", "today", "ok", "yes", "what", "time"]
    turns = []
    for i in range(N_TURNS):
        body = " ".join(rng.choice(words) for _ in range(rng.randint(4, 12)))
        turns.append(f"Lead RoofPro: {body[:2000]}")

    # Identity check first: whatever is in the tree must be byte-identical to
    # the pre-fix reference on a spread of shapes, so the latency comparison is
    # apples-to-apples.
    shape_cases = [("", "hello"), ("hello", "world"),
                   ("a" * 100, "b" * 3000),
                   ("a" * MAX_CONTEXT_LENGTH, "b" * 50),
                   ("a" * 5000, "b" * 5000),
                   (" " * 2100 + "a" * 2000, "b" * 10)]
    identical = all(_append_context(e, x) == ref_old(e, x) for e, x in shape_cases)

    # Latency: 2000 turns (growth phase -> steady state).
    ctx = ""
    lat_ns = []
    t_loop0 = time.perf_counter()
    for t in turns:
        t0 = time.perf_counter_ns()
        ctx = _append_context(ctx, t)
        lat_ns.append(time.perf_counter_ns() - t0)
    loop_ms = (time.perf_counter() - t_loop0) * 1000.0
    lat_ms = sorted(n / 1e6 for n in lat_ns)

    # Output bytes produced per turn (getsizeof of the result, measured).
    produced = sum(getsizeof(_append_context(ctx, t)) for t in turns)

    # Peak transient allocation, single worst-case call: existing window 3x MAX.
    # get_traced_memory() -> (current, peak); keep the output arg alive below.
    long_ctx = "a" * (MAX_CONTEXT_LENGTH * 3) + "\nlead: x"
    entry = "b" * 100
    tracemalloc_import = __import__("tracemalloc")
    tracemalloc_import.start()
    tracemalloc_import.reset_peak()
    keep = _append_context(long_ctx, entry)
    _, peak_new = tracemalloc_import.get_traced_memory()
    tracemalloc_import.reset_peak()
    keep_old = ref_old(long_ctx, entry)
    _, peak_old = tracemalloc_import.get_traced_memory()
    assert keep == keep_old  # same semantics on the stress shape
    tracemalloc_import.stop()

    # Worst-case sustained churn: entry longer than the window every turn.
    big_entry = "x" * (MAX_CONTEXT_LENGTH + 256)
    tracemalloc_import.start()
    tracemalloc_import.reset_peak()
    ctx3 = ""
    t_wc0 = time.perf_counter()
    for _ in range(N_TURNS):
        ctx3 = _append_context(ctx3, big_entry)
    wc_ms = (time.perf_counter() - t_wc0) * 1000.0
    peak_wc, _ = tracemalloc_import.get_traced_memory()
    tracemalloc_import.stop()

    return {
        "n_turns": N_TURNS,
        "max_context_length": MAX_CONTEXT_LENGTH,
        "final_context_len": len(ctx),
        "identical_to_prefix_reference": identical,
        "total_loop_ms": round(loop_ms, 2),
        "median_us": round(statistics.median(lat_ms) * 1000, 2),
        "p95_us": round(lat_ms[max(0, int(0.95 * len(lat_ms)) - 1)] * 1000, 2),
        "max_ms": round(lat_ms[-1], 3),
        "output_bytes_produced_total": produced,
        "output_bytes_produced_per_turn": round(produced / N_TURNS, 1),
        "worst_case_peak_allocation_single_call_bytes_new": peak_new,
        "worst_case_peak_allocation_single_call_bytes_old": peak_old,
        "worst_case_entry_gt_max": {
            "total_ms": round(wc_ms, 2),
            "peak_bytes": peak_wc,
            "final_len": len(ctx3),
            "tail_preserved": ctx3.endswith(big_entry[-100:]),
        },
    }


def bench_rate_limiter_growth() -> dict:
    """20k unique users through the real _get_user_rate_limiter getter."""
    import resource
    import tracemalloc
    from app import _get_user_rate_limiter, _user_rate_limiters
    import app as app_mod

    saved_l = dict(_user_rate_limiters)
    saved_seen = dict(getattr(app_mod, "_limiter_last_seen", {}))
    _user_rate_limiters.clear()
    getattr(app_mod, "_limiter_last_seen", {}).clear()

    rss_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss  # KB (Linux)

    tracemalloc.start()
    t0 = time.perf_counter()
    for i in range(N_USERS):
        _get_user_rate_limiter(f"+1{5550000000 + i:09d}")
    fill_s = time.perf_counter() - t0
    cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    rss_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    n_users_in = len(_user_rate_limiters)
    n_seen_in = len(getattr(app_mod, "_limiter_last_seen", {}))

    evictors = [n for n in dir(app_mod) if callable(getattr(app_mod, n))
                and ("evict" in n.lower() or ("limit" in n.lower() and
                     any(k in n.lower() for k in ("cleanup", "prune", "purge", "ttl"))))]

    threshold = getattr(app_mod, "_LIMITER_EVICT_THRESHOLD", None)
    ttl = getattr(app_mod, "_LIMITER_IDLE_TTL_SECONDS", None)

    # PRE-FIX memory shape: the original code only had _user_rate_limiters
    # (no last-seen dict). Measure the per-user cost of that single dict so
    # the unbounded-growth baseline is unambiguous.
    from rate_limiter import TokenBucketRateLimiter
    _user_rate_limiters.clear()
    tracemalloc.start()
    for i in range(N_USERS):
        _user_rate_limiters[f"+1{5550000000 + i:09d}"] = TokenBucketRateLimiter(
            capacity=app_mod.MAX_BURST, fill_rate=app_mod.REFILL_RATE)
    cur_prefix, _ = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    prefix_bytes_user = cur_prefix / N_USERS if N_USERS else 0.0

    result = {
        "n_users_filled": N_USERS,
        "n_users_in_limiters_dict": n_users_in,
        "n_users_in_last_seen_dict": n_seen_in,
        "fill_total_s": round(fill_s, 2),
        "users_per_sec": round(N_USERS / fill_s, 1),
        "rss_peak_delta_kb": (rss_after - rss_before),
        "rss_peak_delta_mb": round((rss_after - rss_before) / 1024, 2),
        "bytes_allocated_total_both_dicts": cur,
        "bytes_per_user": round(cur / N_USERS, 1),
        "peak_bytes": peak,
        "prefix_single_dict_bytes_total": cur_prefix,
        "prefix_single_dict_bytes_per_user": round(prefix_bytes_user, 1),
        "prefix_single_dict_mb_at_1m_users": round(prefix_bytes_user * 1_000_000 / 1024 / 1024, 1),
        "per_user_cost_gb_at_1m": round(cur / N_USERS * 1_000_000 / 1024**3, 2),
        "eviction_callables_found": evictors,
        "evict_threshold": threshold,
        "idle_ttl_seconds": ttl,
        "steady_state_ceiling_mb_est": round(
            (threshold or 0) * (cur / N_USERS) / 1024 / 1024, 1) if threshold else None,
        "note": "bytes/user tracks limiter object + dict entries + last-seen "
                "bookkeeping (the real getter path). If no eviction is present, "
                "growth is unbounded; per_user_cost_gb_at_1m shows the trajectory.",
    }

    _user_rate_limiters.clear()
    _user_rate_limiters.update(saved_l)
    last_seen = getattr(app_mod, "_limiter_last_seen", {})
    last_seen.clear()
    last_seen.update(saved_seen)
    return result


def main() -> int:
    print("=== A4 context + rate limiter probes ===")
    ctx = bench_append_context()
    lim = bench_rate_limiter_growth()

    ctx["machine"] = machine_readings()
    lim["machine"] = machine_readings()

    os.makedirs(os.path.dirname(JSON_OUT), exist_ok=True)
    with open(JSON_OUT, "w") as f:
        json.dump({"append_context": ctx, "rate_limiter_growth": lim}, f, indent=2)
    print(f"[out] raw JSON -> {JSON_OUT}")

    print(f"\n--- _append_context over {ctx['n_turns']} turns "
          f"(byte-identical to pre-fix reference: {ctx['identical_to_prefix_reference']}) ---")
    print(f"median: {ctx['median_us']} us | p95: {ctx['p95_us']} us | "
          f"max: {ctx['max_ms']} ms | total: {ctx['total_loop_ms']} ms")
    print(f"output bytes/turn: {ctx['output_bytes_produced_per_turn']} B "
          f"(total {ctx['output_bytes_produced_total'] / 1024 / 1024:.1f} MB)")
    print(f"worst-case single-call peak alloc: NEW={ctx['worst_case_peak_allocation_single_call_bytes_new']} B "
          f"vs OLD(full concat)={ctx['worst_case_peak_allocation_single_call_bytes_old']} B")
    wc = ctx["worst_case_entry_gt_max"]
    print(f"worst case (entry > max): {wc['total_ms']:.1f} ms total, peak {wc['peak_bytes'] / 1024:.1f} KB, "
          f"tail preserved: {wc['tail_preserved']}")

    print(f"\n--- _get_user_rate_limiter over {lim['n_users_filled']} users ---")
    print(f"dict sizes after fill: limiters={lim['n_users_in_limiters_dict']} "
          f"last_seen={lim['n_users_in_last_seen_dict']} "
          f"| fill: {lim['fill_total_s']}s ({lim['users_per_sec']}/s)")
    print(f"allocated: {lim['bytes_allocated_total_both_dicts'] / 1024 / 1024:.1f} MB total "
          f"({lim['bytes_per_user']:.0f} B/user both dicts), "
          f"{lim['prefix_single_dict_bytes_per_user']:.0f} B/user pre-fix single-dict shape, "
          f"RSS peak delta: {lim['rss_peak_delta_mb']} MB")
    print(f"eviction callables present: {lim['eviction_callables_found'] or 'NONE — unbounded'}")
    print(f"threshold: {lim['evict_threshold']} | TTL: {lim['idle_ttl_seconds']}s | "
          f"steady-state ceiling est: {lim['steady_state_ceiling_mb_est']} MB")
    print(f"1M users trajectory: {lim['per_user_cost_gb_at_1m']} GB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
