import time
import logging
import threading
from enum import Enum
from functools import wraps
from typing import Callable, Any

logger = logging.getLogger("circuit_breaker")


class CircuitState(Enum):
    CLOSED = "closed"        # Normal operation — requests pass through
    OPEN = "open"            # Failing — requests rejected immediately
    HALF_OPEN = "half_open"  # Testing if recovered — allow one probe request


class CircuitBreakerOpenError(Exception):
    """Raised when a call is rejected because the circuit breaker is OPEN."""
    pass


class CircuitBreaker:
    """Thread-safe circuit breaker for external API calls.
    
    Prevents cascading failures by tracking failure counts and
    temporarily blocking calls to degraded services.
    """
    
    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        recovery_timeout: float = 30.0,
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failure_count = 0
        self.last_failure_time = 0.0
        self.state = CircuitState.CLOSED
        self._lock = threading.Lock()
    
    def _transition_to(self, new_state: CircuitState) -> None:
        """Transition the circuit to a new state and log the change."""
        old_state = self.state
        self.state = new_state
        logger.warning(
            f"CircuitBreaker[{self.name}]: {old_state.value} -> {new_state.value} "
            f"(failures={self.failure_count}, threshold={self.failure_threshold})"
        )
        if new_state == CircuitState.OPEN:
            try:
                from state_store import record_event
                record_event("breaker_open", props={"model": self.name, "error_code": "CIRCUIT_OPEN"})
            except Exception:
                pass
    
    def call(self, func: Callable, *args: Any, **kwargs: Any) -> Any:
        """Execute the function with circuit breaker protection.
        
        Returns:
            The result of func(*args, **kwargs).
            
        Raises:
            CircuitBreakerOpenError: If the circuit is OPEN.
            Original exception: If the call fails while in CLOSED or HALF_OPEN.
        """
        with self._lock:
            if self.state == CircuitState.OPEN:
                if time.monotonic() - self.last_failure_time > self.recovery_timeout:
                    self._transition_to(CircuitState.HALF_OPEN)
                else:
                    raise CircuitBreakerOpenError(
                        f"CircuitBreaker[{self.name}] is OPEN — rejecting call"
                    )
        
        try:
            result = func(*args, **kwargs)
            with self._lock:
                if self.state == CircuitState.HALF_OPEN:
                    # Probe succeeded — circuit is healthy again
                    self._transition_to(CircuitState.CLOSED)
                    self.failure_count = 0
            return result
        except Exception as e:
            with self._lock:
                self.failure_count += 1
                self.last_failure_time = time.monotonic()
                if self.failure_count >= self.failure_threshold:
                    self._transition_to(CircuitState.OPEN)
            raise

    async def async_call(self, afunc: Callable, *args: Any, **kwargs: Any) -> Any:
        """Execute an async function with the same circuit breaker protection as call()."""
        with self._lock:
            if self.state == CircuitState.OPEN:
                if time.monotonic() - self.last_failure_time > self.recovery_timeout:
                    self._transition_to(CircuitState.HALF_OPEN)
                else:
                    raise CircuitBreakerOpenError(
                        f"CircuitBreaker[{self.name}] is OPEN — rejecting call"
                    )

        try:
            result = await afunc(*args, **kwargs)
            with self._lock:
                if self.state == CircuitState.HALF_OPEN:
                    self._transition_to(CircuitState.CLOSED)
                    self.failure_count = 0
            return result
        except Exception as e:
            with self._lock:
                self.failure_count += 1
                self.last_failure_time = time.monotonic()
                if self.failure_count >= self.failure_threshold:
                    self._transition_to(CircuitState.OPEN)
            raise


# Module-level circuit breakers for external services
openrouter_breaker = CircuitBreaker(
    name="openrouter",
    failure_threshold=5,
    recovery_timeout=30.0,
)

findymail_breaker = CircuitBreaker(
    name="findymail",
    failure_threshold=3,
    recovery_timeout=60.0,
)

deepseek_breaker = CircuitBreaker(
    name="deepseek",
    failure_threshold=3,
    recovery_timeout=60.0,
)

gemini_breaker = CircuitBreaker(
    name="gemini",
    failure_threshold=3,
    recovery_timeout=60.0,
)
