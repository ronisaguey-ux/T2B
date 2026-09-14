import time
import functools
import logging
import uuid
import contextvars

logger = logging.getLogger("perf")

# Request-scoped trace context (auto-propagates to child asyncio tasks and threads)
_trace_id_var: contextvars.ContextVar[str] = contextvars.ContextVar('trace_id', default='')


def set_trace_id(trace_id: str) -> None:
    """Set the trace ID for the current request context."""
    _trace_id_var.set(trace_id)


def get_trace_id() -> str:
    """Get the current trace ID, or generate a new one.
    
    Uses contextvars which automatically resets per-request in async contexts
    and propagates correctly to child threads/tasks.
    """
    tid = _trace_id_var.get()
    if not tid:
        tid = str(uuid.uuid4())[:8]
        _trace_id_var.set(tid)
    return tid


def clear_trace_id() -> None:
    """Reset trace ID at start of new request to prevent cross-request contamination."""
    _trace_id_var.set('')
def timed(func):
    """Decorator that logs function timing with trace context.

    Log format: PERF trace=<8-char-id> fn=<name> ms=<elapsed>
    On error:    PERF trace=<8-char-id> fn=<name> ms=<elapsed> error=<ExceptionType>: <msg>
    """
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        trace_id = get_trace_id()
        start = time.perf_counter()
        try:
            result = func(*args, **kwargs)
            elapsed = (time.perf_counter() - start) * 1000.0
            logger.info(f"PERF trace={trace_id} fn={func.__name__} ms={elapsed:.1f}")
            return result
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000.0
            logger.error(
                f"PERF trace={trace_id} fn={func.__name__} ms={elapsed:.1f} "
                f"error={type(e).__name__}: {e}"
            )
            # RE-RAISE. This used to fall off the end of the except block, which
            # made the wrapper return None on every failure: the caller could not
            # tell a timed function that succeeded-and-returned-None from one that
            # blew up, and any retry decorator sitting ABOVE @timed never saw an
            # exception, so it never retried. Both decorated paths here are
            # critical — Stripe checkout and lead enrichment. A timing decorator
            # must not change the behaviour of the function it wraps.
            raise
    return wrapper


# Thread-safe in-memory metrics counters
_counters: dict[str, int] = {
    "sms_sent": 0,
    "telegram_upgraded": 0,
}
_counter_lock = __import__('threading').Lock()

def increment_counter(name: str, delta: int = 1) -> int:
    with _counter_lock:
        _counters[name] = _counters.get(name, 0) + delta
        return _counters[name]

def get_counter(name: str) -> int:
    with _counter_lock:
        return _counters.get(name, 0)

def get_conversion_stats() -> dict:
    with _counter_lock:
        sms = _counters.get("sms_sent", 0)
        tg = _counters.get("telegram_upgraded", 0)
        rate = (tg / sms) if sms > 0 else 0.0
        return {
            "sms_sent": sms,
            "telegram_upgraded": tg,
            "sms_to_tg_conversion_rate": round(rate, 4),
        }


def redact(val: str | None) -> str:
    """Redact phone numbers and emails for safe logging.
    Phone: middle digits redacted (e.g. +1954••••34).
    Email: name redacted (e.g. j•••e@example.com).
    """
    if not val:
        return ""
    s = str(val).strip()
    if "@" in s:
        parts = s.split("@", 1)
        name = parts[0]
        masked = (name[0] + "•••" + name[-1]) if len(name) > 2 else "•••"
        return f"{masked}@{parts[1]}"
    if len(s) >= 7:
        return f"{s[:4]}••••{s[-2:]}"
    return "••••"

