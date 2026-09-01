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
            raise
    return wrapper
