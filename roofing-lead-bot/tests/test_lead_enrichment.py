import pytest
import lead_enrichment as le
from circuit_breaker import CircuitBreaker, CircuitState


def test_enrichment_ttl_cache():
    le._enrich_cache.clear()
    calls = {"n": 0}

    def fake_get(*args, **kwargs):
        calls["n"] += 1
        return type("R", (), {
            "status_code": 200,
            "raise_for_status": lambda s: None,
            "json": lambda s: {"email": "john@domain.com"}
        })()

    old_get = le.requests.get
    le.requests.get = fake_get
    try:
        r1 = le._enrich_single({"company_domain": "DOMAIN.com", "first_name": "John", "last_name": "Doe"})
        r2 = le._enrich_single({"company_domain": "domain.com", "first_name": "john", "last_name": "doe"})
        assert r1["email"] == "john@domain.com"
        assert r2["email"] == "john@domain.com"
        assert calls["n"] == 1  # 2nd call served from cache
    finally:
        le.requests.get = old_get


def test_enrichment_circuit_breaker():
    le._enrich_cache.clear()
    le.findymail_breaker = CircuitBreaker(name="findymail_test", failure_threshold=2, recovery_timeout=60.0)

    # Trip breaker
    for _ in range(2):
        try:
            le.findymail_breaker.call(lambda: (_ for _ in ()).throw(Exception("API rate limit")))
        except Exception:
            pass

    assert le.findymail_breaker.state == CircuitState.OPEN

    # Next call should be intercepted without calling HTTP
    r = le._enrich_single({"company_domain": "new.com", "first_name": "Alice", "last_name": "Smith"})
    assert r["enrichment_status"] == "circuit_open"
    assert r["email"] == ""


@pytest.mark.anyio
async def test_async_enrichment_success():
    le._enrich_cache.clear()
    le.findymail_breaker = CircuitBreaker(name="findymail_async_success", failure_threshold=5, recovery_timeout=60.0)

    class FakeResponse:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"email": "async@test.com"}

    class FakeAsyncClient:
        is_closed = False
        async def get(self, *args, **kwargs):
            return FakeResponse()

    old_client = le._enrich_client
    le._enrich_client = FakeAsyncClient()
    try:
        results = await le.enrich_emails_async([
            {"company_domain": "async.com", "first_name": "Async", "last_name": "User"}
        ])
        assert results[0]["email"] == "async@test.com"
        assert results[0]["enrichment_status"] == "found"
    finally:
        le._enrich_client = old_client


@pytest.mark.anyio
async def test_async_enrichment_circuit_breaker_open():
    import httpx
    le._enrich_cache.clear()
    le.findymail_breaker = CircuitBreaker(name="findymail_async_open", failure_threshold=3, recovery_timeout=60.0)

    http_call_count = 0

    class FailingAsyncClient:
        is_closed = False
        async def get(self, *args, **kwargs):
            nonlocal http_call_count
            http_call_count += 1
            raise httpx.ConnectError("Connection refused")

    old_client = le._enrich_client
    le._enrich_client = FailingAsyncClient()
    try:
        # 3 failing leads naturally trip the breaker
        leads = [
            {"company_domain": f"fail{i}.com", "first_name": f"User{i}", "last_name": "Test"}
            for i in range(3)
        ]
        results = await le.enrich_emails_async(leads)
        for res in results:
            assert res["enrichment_status"] == "error"
        assert http_call_count == 3
        assert le.findymail_breaker.state == CircuitState.OPEN

        # 4th lead must return "circuit_open" with email "" and ZERO additional HTTP attempts
        fourth_lead = [{"company_domain": "fail4.com", "first_name": "User4", "last_name": "Test"}]
        fourth_res = await le.enrich_emails_async(fourth_lead)
        assert fourth_res[0]["enrichment_status"] == "circuit_open"
        assert fourth_res[0]["email"] == ""
        assert http_call_count == 3
    finally:
        le._enrich_client = old_client


@pytest.mark.anyio
async def test_async_failed_probe_returns_to_open():
    import time
    import httpx
    le._enrich_cache.clear()
    breaker = CircuitBreaker(name="findymail_probe_test", failure_threshold=1, recovery_timeout=60.0)
    le.findymail_breaker = breaker

    # Trip from sync side
    try:
        breaker.call(lambda: (_ for _ in ()).throw(Exception("Sync failure")))
    except Exception:
        pass
    assert breaker.state == CircuitState.OPEN

    # Set last_failure_time far in past so next call attempts probe (half_open)
    breaker.last_failure_time = time.monotonic() - 100.0

    class FailingAsyncClient:
        is_closed = False
        async def get(self, *args, **kwargs):
            raise httpx.ConnectError("Probe connection failed")

    old_client = le._enrich_client
    le._enrich_client = FailingAsyncClient()
    try:
        results = await le.enrich_emails_async([
            {"company_domain": "probe.com", "first_name": "Probe", "last_name": "Test"}
        ])
        assert results[0]["enrichment_status"] == "error"
        assert breaker.state == CircuitState.OPEN
        assert breaker.failure_count >= breaker.failure_threshold
    finally:
        le._enrich_client = old_client
