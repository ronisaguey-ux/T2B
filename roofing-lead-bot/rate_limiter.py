import time
import threading
from typing import Optional

class TokenBucketRateLimiter:
    """A thread-safe token bucket rate limiter using a single Condition variable."""

    def __init__(self, capacity: int, fill_rate: float):
        self.capacity = float(capacity)
        self.fill_rate = float(fill_rate)  # tokens per second
        self.tokens = float(capacity)
        self.last_update = time.monotonic()
        self._cond = threading.Condition()

    def _refill(self) -> None:
        """Refill tokens based on elapsed time. Call with _cond lock held."""
        now = time.monotonic()
        elapsed = now - self.last_update
        self.tokens = min(self.capacity, self.tokens + elapsed * self.fill_rate)
        self.last_update = now

    def consume(self, tokens: int = 1) -> bool:
        """Attempt to consume tokens immediately. Returns True if successful.
        
        Uses the Condition's underlying lock for synchronization.
        """
        with self._cond:
            self._refill()
            if self.tokens >= tokens:
                self.tokens -= tokens
                self._cond.notify_all()
                return True
            return False

    def wait_and_consume(self, tokens: int = 1, timeout: Optional[float] = None) -> bool:
        """Block until tokens are available, or timeout expires. Returns True if consumed.
        
        All synchronization goes through the same Condition variable,
        eliminating the nested-lock antipattern present in the original.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._cond:
            while True:
                self._refill()
                if self.tokens >= tokens:
                    self.tokens -= tokens
                    self._cond.notify_all()
                    return True
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return False
                    self._cond.wait(timeout=remaining)
                else:
                    # Safety timeout: recheck every second to avoid permanent deadlock
                    self._cond.wait(timeout=1.0)
