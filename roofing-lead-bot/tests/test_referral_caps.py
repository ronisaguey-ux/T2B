import pytest
from referral import ReferralManager, DISCOUNT_PER_REFERRAL_PCT, MAX_DISCOUNT_PCT
from state_store import _get_conn


def test_referral_anti_self_referral():
    conn = _get_conn()
    with conn:
        conn.execute("INSERT OR REPLACE INTO tenant (tenant_id, business_name) VALUES ('ref_t1', 'Ref Tenant 1')")
        code = ReferralManager.generate_referral_code("ref_t1")
        conn.execute(
            "INSERT OR REPLACE INTO referral (referral_id, referrer_tenant_id, referral_code) VALUES ('ref_id_1', 'ref_t1', ?)",
            (code,)
        )

    # Cannot claim own referral
    res = ReferralManager.apply_referral_code("ref_t1", code)
    assert res.get("success") is False
    assert "Cannot apply your own referral code" in res.get("error", "")


def test_referral_discount_application():
    conn = _get_conn()
    with conn:
        conn.execute("INSERT OR REPLACE INTO tenant (tenant_id, business_name) VALUES ('ref_t2', 'Ref Tenant 2')")
        conn.execute("INSERT OR REPLACE INTO tenant (tenant_id, business_name) VALUES ('ref_t3', 'Ref Tenant 3')")
        code = ReferralManager.generate_referral_code("ref_t2")
        conn.execute(
            "INSERT OR REPLACE INTO referral (referral_id, referrer_tenant_id, referral_code) VALUES ('ref_id_2', 'ref_t2', ?)",
            (code,)
        )

    # Claim referral
    claim_res = ReferralManager.apply_referral_code("ref_t3", code)
    assert claim_res.get("success") is True
    assert claim_res.get("discount_pct") == 15.0

    # Calculate final price with 15% discount on $100 (10000 cents) = 8500 cents
    price_res = ReferralManager.calculate_final_price(10000, "ref_t2")
    assert price_res.get("discount_pct") == 15.0
    assert price_res.get("discount_value_cents") == 1500
    assert price_res.get("final_price_cents") == 8500


def test_referral_discount_capped_at_ceiling():
    """Assert discount_pct is strictly capped at ceiling (default 45%) and invoice is never $0."""
    conn = _get_conn()
    with conn:
        conn.execute("INSERT OR REPLACE INTO tenant (tenant_id, business_name) VALUES ('ref_cap_owner', 'Cap Owner')")

    # Simulate 10 successful referrals
    for i in range(10):
        referee_id = f"ref_cap_referee_{i}"
        with conn:
            conn.execute(f"INSERT OR REPLACE INTO tenant (tenant_id, business_name) VALUES ('{referee_id}', 'Referee {i}')")
            code = ReferralManager.generate_referral_code("ref_cap_owner")
            conn.execute(
                "INSERT OR REPLACE INTO referral (referral_id, referrer_tenant_id, referral_code) VALUES (?, 'ref_cap_owner', ?)",
                (f"ref_cap_id_{i}", code)
            )
        res = ReferralManager.apply_referral_code(referee_id, code)
        assert res.get("success") is True

    # After 10 referrals (150% theoretical), discount must cap at 45.0%
    price_res = ReferralManager.calculate_final_price(10000, "ref_cap_owner")
    assert price_res.get("discount_pct") == 45.0
    assert price_res.get("discount_value_cents") == 4500
    assert price_res.get("final_price_cents") == 5500  # Never zero!
