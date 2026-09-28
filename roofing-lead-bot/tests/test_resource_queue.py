"""Does t2b's gate actually BOUND concurrency, and does it pick by priority?

★ THE CLAIM THAT MATTERS. Helotron's first version re-checked a shared budget and reserved
nothing: measured 6 concurrent callers -> peak_running 6, so the whole backlog walked in at
once and re-blew the cap the guard existed to protect. The test that catches that is a
CONCURRENCY count, not a yes/no on the gate existing.

A priority gate that admits in arrival order would pass a "does it limit to N" test while the
priority registry was pure decoration, so both are checked here.
"""

import sys
import threading
import time

sys.path.insert(0, "/home/roni/Roni_workspace/t2b/roofing-lead-bot")

import resource_guard as RG  # noqa: E402
import resource_priority as P  # noqa: E402


def main() -> int:
    ok = True

    # ── 1. concurrency is bounded ───────────────────────────────────────────
    print("\n  --- the gate BOUNDS concurrency (the bug that made helotron's a stampede) ---")
    g = RG.PriorityGate(max_concurrent=4, max_queue=50)
    peak = {"n": 0}
    lock = threading.Lock()

    def worker():
        g.acquire("ai_filter")
        try:
            with lock:
                peak["n"] = max(peak["n"], g.snapshot()["running"])
            time.sleep(0.05)
        finally:
            g.release()

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    print(f"    6 callers at max_concurrent=4 -> peak_running {peak['n']}")
    if peak["n"] <= 4:
        print("    PASS — the cap held.")
    else:
        print("    FAIL — the backlog walked in together.")
        ok = False

    # ── 2. the queue drains by PRIORITY, not arrival ────────────────────────
    print("\n  --- the queue picks by PRIORITY, not by arrival order ---")
    g2 = RG.PriorityGate(max_concurrent=1, max_queue=50)
    order = []
    olk = threading.Lock()

    gate_open = threading.Event()   # release only after every waiter is enqueued

    def hold_slot():
        g2.acquire("inbound_message")
        time.sleep(0.4)             # long enough for all waiters to queue
        g2.release()

    def waiter(name):
        gate_open.wait()
        g2.acquire(name)
        try:
            with olk:
                order.append(name)
        finally:
            g2.release()

    holder = threading.Thread(target=hold_slot)
    holder.start()
    # Arrival order is deliberately the REVERSE of priority order.
    for name in ["lead_sourcing", "sequence_send", "ai_filter", "inbound_message"]:
        threading.Thread(target=waiter, args=(name,), daemon=True).start()
        time.sleep(0.06)
    gate_open.set()
    holder.join()
    time.sleep(2.0)

    print(f"    arrival order  : ['lead_sourcing', 'sequence_send', 'ai_filter', 'inbound_message']")
    print(f"    drain order    : {order}")
    if order and order[0] == "inbound_message":
        print("    PASS — the HIGHEST priority task drained first.")
    else:
        print("    FAIL — arrival order won.")
        ok = False

    # ── 3. the queue refuses rather than growing without bound ──────────────
    print("\n  --- a full queue refuses instead of OOMing the box ---")
    g3 = RG.PriorityGate(max_concurrent=1, max_queue=2)
    g3.acquire("campaign_run")
    errors = []

    def flood():
        try:
            g3.acquire("campaign_run", timeout=0.2)
        except RG.ServerAtCapacity as e:
            errors.append(str(e))
        except Exception as e:
            errors.append(f"WRONG TYPE {type(e).__name__}: {e}")

    flooders = [threading.Thread(target=flood, daemon=True) for _ in range(4)]
    for t in flooders:
        t.start()
    time.sleep(0.3)
    g3.release()
    for t in flooders:
        t.join(timeout=2)

    refused = sum(1 for e in errors if "queue is full" in e or "waited" in e)
    print(f"    4 flooders into a 2-deep queue -> {refused} refused ({errors[:2]})")
    if refused >= 1:
        print("    PASS — the bound is enforced and it is a catchable RuntimeError.")
    else:
        print("    FAIL — nothing was refused.")
        ok = False

    print("\n  --- the registry's anti-starvation claim holds ---")
    low, high = P.get_priority("overture_query"), P.get_priority("inbound_message")
    secs = (high - low) / P.PRIORITY_AGING_PER_SEC
    print(f"    sourcing({low}) vs inbound({high}) -> overtakes a fresh highest in {secs:.1f}s")
    if secs <= P.wait_budget_seconds("overture_query"):
        print("    PASS — within its own patience window, so the promise is not a lie.")
    else:
        print("    FAIL — it can never climb in time.")
        ok = False

    print("\n  " + ("ALL CLAIMS HOLD" if ok else "SOMETHING FAILED"))
    return 0 if ok else 1


def test_t2b_queue():
    """The gate bounds concurrency and honours priority."""
    assert main() == 0


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q", "--tb=short", "-p", "no:cacheprovider"]))
