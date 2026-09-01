import time
import functools
import logging
import random
from typing import Tuple, Type

logger = logging.getLogger("retry")

DEFAULT_RETRYABLE: Tuple[Type[BaseException], ...] = (
    ConnectionError,
    TimeoutError,
)

def retry_with_backoff(
    max_retries: int = 3,
    base_delay: float = 1.0,
    backoff_factor: float = 2.0,
    max_delay: float = 30.0,
    retryable_exceptions: Tuple[Type[BaseException], ...] = DEFAULT_RETRYABLE,
):
    """Decorator to retry API tasks with exponential backoff and decorrelated jitter.
    
    max_retries=3 means 3 RETRIES after the initial attempt (4 total attempts).
    Only retries on transient network/I/O errors. Does NOT retry on:
    - SyntaxError, KeyboardInterrupt, SystemExit
    - ValueError, TypeError (programmer errors)
    - HTTP 4xx errors (client mistakes)
    """
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            delay = base_delay
            last_exception = None
            total_attempts = max_retries + 1  # 1 initial + N retries
            for attempt in range(total_attempts):
                try:
                    return func(*args, **kwargs)
                except retryable_exceptions as e:
                    last_exception = e
                    if attempt == total_attempts - 1:
                        logger.error(
                            f"All {total_attempts} attempts exhausted for {func.__name__}: {e}"
                        )
                        raise
                    # Decorrelated jitter: random(0, delay) added to base
                    # Prevents thundering herd while maintaining minimum backoff
                    jitter = random.uniform(0, delay)
                    sleep_time = min(delay + jitter, max_delay)
                    logger.warning(
                        f"Retry {attempt+1}/{max_retries} for {func.__name__} "
                        f"in {sleep_time:.2f}s: {type(e).__name__}: {e}"
                    )
                    time.sleep(sleep_time)
                    delay *= backoff_factor
        return wrapper
    return decorator
