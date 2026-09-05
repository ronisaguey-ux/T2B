import time
import pytest
from app import (
    MAX_BURST,
    _cleanup_stale_limiters,
    _get_user_rate_limiter,
    _limiter_last_seen,
    _user_rate_limiters,
    _LIMITER_IDLE_TTL_SECONDS,
)


@pytest.fixture(autouse=True)
def _reset_limiter_state():
    _user_rate_limiters.clear()
    _limiter_last_seen.clear()
    yield
    _user_rate_limiters.clear()
    _limiter_last_seen.clear()


def test_cleanup_evicts_only_idle_limiters():
    idle_user, active_user = "user_idle_123", "user_active_456"
    _get_user_rate_limiter(idle_user)
    _get_user_rate_limiter(active_user)
    # Age the idle bucket beyond the 24h TTL; active stays fresh.
    _limiter_last_seen[idle_user] = time.monotonic() - _LIMITER_IDLE_TTL_SECONDS - 10
    _cleanup_stale_limiters()
    assert idle_user not in _user_rate_limiters
    assert idle_user not in _limiter_last_seen
    assert active_user in _user_rate_limiters


def test_get_recreates_limiter_after_eviction():
    user = "user_802"
    _get_user_rate_limiter(user)
    _limiter_last_seen[user] = time.monotonic() - _LIMITER_IDLE_TTL_SECONDS - 5
    _cleanup_stale_limiters()
    assert user not in _user_rate_limiters
    limiter = _get_user_rate_limiter(user)
    # Fresh bucket: full burst capacity available, empty after exhausting it.
    assert all(limiter.consume(1) for _ in range(MAX_BURST))
    assert not limiter.consume(1)


def test_eviction_sweep_counts_even_without_last_seen_entry():
    # Defense against any bucket that predates last-seen tracking: treated as stale.
    _user_rate_limiters["legacy_user"] = object()
    _cleanup_stale_limiters()
    assert "legacy_user" not in _user_rate_limiters
