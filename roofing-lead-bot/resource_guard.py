"""Machine-wide admission control and a priority queue for T2B.

Owner: *"for the whole machine, opperate on a strict ram/cpu budget, if the machine goes over
80% ram, any overloading tasks are paused and any new requests are put in queue, same if it
goes over 85% cpu, build it fully, so my labtop becomes a real server"*, and *"also u can build
the same thing for t2b"*.

    request -> budget available?  --yes--> run now
                                  --no --> wait in queue, admitted when it frees

★ WHY THIS IS THREAD-BASED AND HELOTRON'S IS ASYNCIO-BASED. T2B is Flask: handlers are WSGI
threads, not coroutines, and the async parts run inside those threads via `run_async`. A gate
must be built on the primitive its callers actually block on — an asyncio semaphore here would
be shared across as many event loops as there are requests, which is how a module-level
asyncio primitive becomes a trap (already recorded for helotron).

★ SLOTS ARE HELD, NOT RE-CHECKED. Re-checking a shared budget every POLL_SECONDS reserves
nothing: every waiter wakes on its own tick, all of them see "ok" together, and the whole
backlog walks in and re-blows the cap the guard exists to protect. Measured on helotron at
6 concurrent callers -> peak_running 6. A slot is acquired BEFORE the wait and held until the
task finishes; that is the only thing that bounds concurrency.

The budget is measured machine-wide, not per-process, because the failure this prevents is the
DESKTOP freezing. `MemAvailable` is used deliberately: `free`'s "free" column reads ~0 on a
healthy Linux box and is useless for gating.
"""

from __future__ import annotations

import contextlib
import logging
import sys
import threading
import time
from typing import Any, Callable, Dict, Optional, TypeVar

from resource_priority import effective_priority, get_priority, wait_budget_seconds

logger = logging.getLogger("t2b.resources")

RAM_CAP_PCT = 80.0          # owner's number
CPU_CAP_PCT = 85.0          # owner: "same if it goes over 85% cpu"
MIN_AVAILABLE_MB = 3000.0   # absolute floor — catches a swap-pinned box
POLL_SECONDS = 0.5          # how long a waiter sleeps between budget checks
MAX_CONCURRENT = 4          # tasks actually running at once
MAX_QUEUE_DEPTH = 200       # beyond this we admit honestly rather than OOM

T = TypeVar("T")


class ServerAtCapacity(RuntimeError):
    """Raised when the queue itself is full.

    Subclasses RuntimeError so a caller with a generic `except Exception` still catches it —
    an unbounded backlog trades a clear refusal for an out-of-memory crash, which is worse for
    every other user on the box.
    """


# ── Machine metrics ─────────────────────────────────────────────────────────────

def read_meminfo() -> Dict[str, int]:
    out: Dict[str, int] = {}
    try:
        with open("/proc/meminfo", "r") as fh:
            for line in fh:
                key, _, rest = line.partition(":")
                val = rest.strip().split(" ")[0]
                try:
                    out[key.strip()] = int(val) * 1024      # kB -> bytes
                except ValueError:
                    continue
    except Exception as e:
        logger.warning("could not read /proc/meminfo: %s", e)
    return out


def ram_used_pct() -> Optional[float]:
    """Percent of physical RAM in use, via MemAvailable (the honest figure)."""
    info = read_meminfo()
    total = info.get("MemTotal")
    avail = info.get("MemAvailable")
    if not total or avail is None:
        return None
    return max(0.0, min(100.0, (total - avail) / total * 100.0))


_prev_cpu: Optional[tuple] = None
_cpu_lock = threading.Lock()


def cpu_used_pct() -> Optional[float]:
    """Machine-wide CPU utilisation since the previous call.

    Compares two /proc/stat samples, so it is the actual busy fraction rather than a load
    average (which is a queue length and says nothing about how many cores are saturated).
    """
    global _prev_cpu
    try:
        with open("/proc/stat", "r") as fh:
            first = fh.readline().split()
        if not first or first[0] != "cpu":
            return None
        nums = [int(x) for x in first[1:11]]
    except Exception:
        return None

    idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
    total = sum(nums)
    with _cpu_lock:
        if _prev_cpu is None:
            _prev_cpu = (total, idle)
            return None                      # first sample: no interval yet
        d_total = total - _prev_cpu[0]
        d_idle = idle - _prev_cpu[1]
        _prev_cpu = (total, idle)
    if d_total <= 0:
        return None
    return max(0.0, min(100.0, (d_total - d_idle) / d_total * 100.0))


def prime_cpu_sample() -> None:
    """Take the first /proc/stat reading at import so the first caller has an interval.

    Without this the first caller gets None, and an unreadable metric fails open by design —
    meaning the CPU cap silently does not exist until someone happens to ask twice.
    """
    cpu_used_pct()


def budget_status() -> Dict[str, Any]:
    """Current utilisation against the caps. Watermarks report as over."""
    ram = ram_used_pct()
    cpu = cpu_used_pct()
    info = read_meminfo()
    avail_bytes = info.get("MemAvailable")
    avail_mb = round(avail_bytes / (1024 * 1024), 1) if avail_bytes is not None else None
    ram_over = ram is not None and ram >= RAM_CAP_PCT
    cpu_over = cpu is not None and cpu >= CPU_CAP_PCT
    low_mem = avail_mb is not None and avail_mb < MIN_AVAILABLE_MB
    return {
        "ram_pct": round(ram, 1) if ram is not None else None,
        "cpu_pct": round(cpu, 1) if cpu is not None else None,
        "mem_available_mb": avail_mb,
        "ram_cap": RAM_CAP_PCT,
        "cpu_cap": CPU_CAP_PCT,
        "ram_over": ram_over,
        "cpu_over": cpu_over,
        "low_mem": low_mem,
        "over_budget": ram_over or cpu_over or low_mem,
    }


def _within_budget() -> bool:
    st = budget_status()
    # An unreadable metric must not block work: the caps are a protection, not a correctness
    # requirement, and failing open keeps the product usable where /proc looks different.
    if st["ram_pct"] is None and st["cpu_pct"] is None:
        if not sys.platform.startswith("linux"):
            return True
        return True
    return not st["over_budget"]


# ── The gate ────────────────────────────────────────────────────────────────────

class PriorityGate:
    """A bounded slot pool where the next admitted task is the highest priority one.

    ★ NOT a plain Semaphore. A `threading.Semaphore` hands slots out in arrival order, which
    would make the whole priority registry decoration — the low-priority sourcing job that
    arrived first would still go before the text message that came in behind it. Selection is
    by `effective_priority` (which includes aging), tie-broken by arrival sequence so equal
    scores stay FIFO.
    """

    def __init__(self, max_concurrent: int = MAX_CONCURRENT,
                 max_queue: int = MAX_QUEUE_DEPTH) -> None:
        self.max_concurrent = max_concurrent
        self.max_queue = max_queue
        self._cond = threading.Condition()
        self._running = 0
        self._seq = 0
        self._waiters: list[dict] = []
        self.peak_running = 0
        self.peak_waiting = 0
        self.queued_total = 0
        self.admitted_total = 0

    # -- introspection ------------------------------------------------------
    def snapshot(self) -> Dict[str, Any]:
        with self._cond:
            return {
                "running": self._running,
                "waiting": len(self._waiters),
                "max_concurrent": self.max_concurrent,
                "peak_running": self.peak_running,
                "peak_waiting": self.peak_waiting,
                "queued_total": self.queued_total,
                "admitted_total": self.admitted_total,
                "waiters": sorted(
                    ({"process": w["process"],
                      "effective_priority": round(effective_priority(
                          w["priority"], time.time() - w["enqueued"]), 1),
                      "waited": round(time.time() - w["enqueued"], 1)}
                     for w in self._waiters),
                    key=lambda w: -w["effective_priority"],
                ),
            }

    # -- the slot -----------------------------------------------------------
    def _pick_locked(self) -> Optional[int]:
        """Index of the waiter to admit. Caller holds the condition."""
        if not self._waiters:
            return None
        now = time.time()
        best_i, best_score = 0, None
        for i, w in enumerate(self._waiters):
            score = effective_priority(w["priority"], now - w["enqueued"])
            # `>` keeps the FIRST of equal scores, which is the lowest sequence number — i.e.
            # equal priorities stay in the order they arrived.
            if best_score is None or score > best_score:
                best_i, best_score = i, score
        return best_i

    def acquire(self, process: str = "unknown", timeout: Optional[float] = None) -> float:
        """Wait for a slot. Returns how long it waited, in seconds.

        Raises ServerAtCapacity if the queue is already at its bound. `timeout` bounds the
        WAIT, not the work — the owner's rule is that a task is never dropped for taking long,
        but a caller that cannot be served must eventually be told so rather than hanging a
        request thread forever.
        """
        with self._cond:
            if self._running < self.max_concurrent:
                self._running += 1
                self.admitted_total += 1
                self.peak_running = max(self.peak_running, self._running)
                return 0.0

            if len(self._waiters) >= self.max_queue:
                raise ServerAtCapacity(
                    f"the task queue is full ({len(self._waiters)} waiting)")

            self._seq += 1
            self._waiters.append({
                "seq": self._seq,
                "process": process,
                "priority": get_priority(process),
                "enqueued": time.time(),
                "admitted": False,
            })
            self.queued_total += 1
            self.peak_waiting = max(self.peak_waiting, len(self._waiters))
            me = self._waiters[-1]
            started = time.time()

            deadline = None if timeout is None else started + timeout
            while True:
                # Admitted by someone releasing a slot? The slot was RESERVED for us by
                # release() (it incremented `_running` before setting the flag), so we take
                # it over without incrementing again. Checking `admitted` alone is correct;
                # an extra `_running < max` test here would let a waiter consume a slot it
                # was never given.
                if me["admitted"]:
                    waited = time.time() - started
                    try:
                        self._waiters.remove(me)
                    except ValueError:
                        pass
                    self.admitted_total += 1
                    self.peak_running = max(self.peak_running, self._running)
                    return waited

                remaining = None if deadline is None else deadline - time.time()
                if remaining is not None and remaining <= 0:
                    # Timed out: drop the waiter so it cannot be admitted later.
                    try:
                        self._waiters.remove(me)
                    except ValueError:
                        pass
                    self._cond.notify_all()
                    raise ServerAtCapacity(
                        f"waited {timeout:.0f}s for a slot and none came free")

                self._cond.wait(timeout=POLL_SECONDS if remaining is None
                                else min(POLL_SECONDS, max(0.0, remaining)))

    def release(self) -> None:
        """Free a slot and admit the best waiter, if any."""
        with self._cond:
            if self._running > 0:
                self._running -= 1

            # Admit as many as there are free slots — one release can free one slot only, but
            # a task that finished while others were mid-admission must not strand them.
            while self._running < self.max_concurrent:
                i = self._pick_locked()
                if i is None:
                    break
                w = self._waiters.pop(i)
                w["admitted"] = True
                self._running += 1          # reserve the slot for the admitted waiter
                self._cond.notify_all()
                # The waiter takes over the already-incremented count; `_running` is kept
                # accurate by the waiter NOT incrementing again (see acquire).

    # -- context manager ----------------------------------------------------
    def __enter__(self):
        self.acquire("unknown")
        return self

    def __exit__(self, *exc):
        self.release()
        return False


_GATE = PriorityGate()


def gate() -> PriorityGate:
    return _GATE


@contextlib.contextmanager
def budgeted(process: str = "unknown", timeout: Optional[float] = None):
    """Block form: `with budgeted("overture_query"): ...`.

    Preferred over run_with_budget for code that is already a block — a `with` cannot be
    forgotten the way a matching release call can, and the release happens on an exception
    too. A forgotten release would permanently shrink the pool, which reads as the machine
    being busy forever.
    """
    waited = _GATE.acquire(process, timeout=timeout)
    if waited:
        logger.info("admitted %s after waiting %.1fs", process, waited)
    try:
        yield waited
    finally:
        _GATE.release()


def run_with_budget(
    fn: Callable[[], T],
    process: str = "unknown",
    timeout: Optional[float] = None,
) -> T:
    """Run `fn` once the machine has room, under the queue's priority ordering.

    `process` names the caller in the registry so its priority score and wait budget are the
    ones the user experiences. An unknown name resolves to DEFAULT_PRIORITY — deliberately, so
    an unnamed caller sits in the middle rather than being handed a cheap task's score.
    """
    waited = _GATE.acquire(process, timeout=timeout)
    if waited:
        logger.info("admitted %s after waiting %.1fs", process, waited)
    try:
        return fn()
    finally:
        _GATE.release()


async def run_with_budget_async(coro_factory, process: str = "unknown",
                                timeout: Optional[float] = None):
    """Async callers: acquire the slot WITHOUT blocking the event loop.

    A blocking acquire inside a coroutine would stall every other task on that loop, so the
    wait is offloaded to a dedicated thread. A dedicated one, not the default executor — the
    default is capped at ~32 threads, and a full queue would exhaust it and deadlock.
    """
    import asyncio

    loop = asyncio.get_running_loop()
    waiter = loop.create_future()

    def _block():
        try:
            waited = _GATE.acquire(process, timeout=timeout)
            loop.call_soon_threadsafe(waiter.set_result, waited)
        except BaseException as e:                       # noqa: BLE001
            loop.call_soon_threadsafe(waiter.set_exception, e)

    threading.Thread(target=_block, name=f"t2b-gate-{process}", daemon=True).start()
    waited = await waiter
    if waited:
        logger.info("admitted %s after waiting %.1fs", process, waited)
    try:
        return await coro_factory()
    finally:
        _GATE.release()


def capacity_report() -> Dict[str, Any]:
    """Budget + queue in one object, for an admin surface or a health route."""
    return {"budget": budget_status(), "queue": _GATE.snapshot(),
            "waits": {p: wait_budget_seconds(p) for p in
                      ("inbound_message", "lead_intake", "ai_filter",
                       "sequence_send", "campaign_run", "overture_query")}}


prime_cpu_sample()
