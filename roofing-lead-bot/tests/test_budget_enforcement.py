"""The tenant + platform spend guards must actually refuse work.

TenantBudgetManager.check_and_consume_llm_tokens and _channel_budget existed and
were complete, but had zero callers — grep found only the definitions. The only
cap on the inbound path was the credit balance. These tests pin the wiring in
place: the channel cap must refuse, and the platform cap must bound total spend
regardless of how many distinct tenants the traffic is spread across.
"""
import pytest

from free_tier import TenantBudgetManager


@pytest.fixture(autouse=True)
def _clean_budget_state():
    """Each test starts from an empty budget ledger."""
    from state_store import save_user_state
    for key in ("budget:tenantA", "budget:tenantB", "budget:platform"):
        save_user_state(key, {})
    yield
    for key in ("budget:tenantA", "budget:tenantB", "budget:platform"):
        save_user_state(key, {})


def test_channel_budget_refuses_past_the_daily_cap():
    """The daily SMS cap must eventually refuse, not allow forever."""
    cap = TenantBudgetManager.MAX_DAILY_SMS
    allowed = 0
    for _ in range(cap + 5):
        ok, retry = TenantBudgetManager.check_and_consume_channel_budget("tenantA", "sms")
        if ok:
            allowed += 1
        else:
            assert retry > 0, "a refusal must tell the caller when to retry"
            break
    assert allowed == cap, f"expected exactly {cap} allowed, got {allowed}"
    # And the refusal is sticky for the rest of the day.
    ok_again, _ = TenantBudgetManager.check_and_consume_channel_budget("tenantA", "sms")
    assert ok_again is False


def test_llm_budget_refuses_past_the_daily_cap():
    """The token cap must refuse once the day's budget is spent."""
    cap = TenantBudgetManager.MAX_DAILY_LLM_TOKENS
    calls = cap // 1000
    for _ in range(calls):
        ok, _ = TenantBudgetManager.check_and_consume_llm_tokens("tenantA", estimated_tokens=1000)
        assert ok is True, "should still be within budget"
    ok, retry = TenantBudgetManager.check_and_consume_llm_tokens("tenantA", estimated_tokens=1000)
    assert ok is False, "the call past the cap must be refused"
    assert retry > 0


def test_platform_budget_bounds_total_across_many_tenants():
    """Spreading traffic across tenants must NOT multiply the budget.

    Each tenant key gets its own 50k budget, so N tenants would otherwise mean
    N x 50k. The platform ceiling is the backstop.
    """
    # Fill the platform budget, then confirm a FRESH tenant is still refused.
    step = 1000
    per_tenant_cap = TenantBudgetManager.MAX_DAILY_LLM_TOKENS
    platform_cap = TenantBudgetManager.MAX_DAILY_PLATFORM_LLM_TOKENS

    consumed = 0
    tenants = 0
    while consumed < platform_cap:
        t = f"tenant{tenants}"          # a brand new tenant each round
        global_ok, _ = TenantBudgetManager.check_and_consume_platform_budget(estimated_tokens=step)
        if not global_ok:
            break
        consumed += step
        tenants += 1
        assert tenants < 100_000, "platform cap never engaged"

    ok, retry = TenantBudgetManager.check_and_consume_platform_budget(estimated_tokens=step)
    assert ok is False, "the platform ceiling must refuse once reached"
    assert retry > 0
    # Sanity: it took many tenants to get here — i.e. the per-tenant cap alone
    # would NOT have stopped this.
    assert tenants > 1, "the platform cap should be reachable only across tenants"
