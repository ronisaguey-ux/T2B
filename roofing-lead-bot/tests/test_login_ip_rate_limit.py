import pytest
from app import app
from rate_limiter import _sliding_limiters, _sliding_lock


@pytest.fixture(autouse=True)
def clear_rate_limiters():
    with _sliding_lock:
        _sliding_limiters.clear()
    yield
    with _sliding_lock:
        _sliding_limiters.clear()


def test_ip_wide_login_rate_limiting():
    """Spraying >30 distinct emails from one IP within window triggers 429."""
    app.config["TESTING"] = True
    test_ip = "198.51.100.55"
    with app.test_client() as client:
        # First 30 requests with distinct emails from same IP should get 401 (failed creds), not 429
        for i in range(30):
            res = client.post(
                "/api/auth/login",
                json={"email": f"victim_{i}@example.com", "password": "WrongPassword123!"},
                environ_overrides={"REMOTE_ADDR": test_ip}
            )
            assert res.status_code == 401, f"Request {i+1} got {res.status_code} instead of 401"

        # 31st request from same IP with yet another email should trigger IP rate limit (429)
        res_31 = client.post(
            "/api/auth/login",
            json={"email": "victim_31@example.com", "password": "WrongPassword123!"},
            environ_overrides={"REMOTE_ADDR": test_ip}
        )
        assert res_31.status_code == 429
        data = res_31.get_json()
        assert "retry_after" in data or "Retry-After" in res_31.headers
