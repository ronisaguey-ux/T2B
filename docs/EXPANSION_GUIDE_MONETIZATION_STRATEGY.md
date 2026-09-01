# Roofing Lead Bot Expansion Guide: Multi-Vertical Platform with Advanced Monetization
**Strategic Growth Roadmap: From Single-Vertical to Enterprise Lead-as-a-Service**

---

## PART 1: MARKET EXPANSION STRATEGY

### Why Multi-Vertical Wins

**The Thesis**: Your roofing lead bot isn't actually about roofing—it's about **automated lead generation + AI filtering + real-time engagement**. This works for ANY service vertical where:
- High deal value ($500-$5000+)
- Long sales cycle (7-30 days)
- Fragmented market (thousands of small operators, no dominant player)
- Poor existing lead channels (still using cold calling, Facebook ads)

**Target Verticals (Priority Order):**

1. **Tier 1 (Launch Next)** – Similar to roofing:
   - Solar installation ($150-$500/lead, 40% conversion avg)
   - HVAC services ($50-$200/lead, 25% conversion)
   - Plumbing ($30-$150/lead, 20% conversion)
   - Electrical ($40-$200/lead, 22% conversion)
   - Pest control ($25-$100/lead, 15% conversion)

2. **Tier 2 (Launch 2-3 Months Out)**:
   - Home cleaning ($15-$50/lead, 18% conversion)
   - Landscaping ($20-$80/lead, 12% conversion)
   - Painting ($30-$120/lead, 16% conversion)
   - Moving services ($50-$200/lead, 14% conversion)

3. **Tier 3 (Launch 4-6 Months Out)**:
   - Legal services ($200-$1000+/lead, 10% conversion)
   - Real estate (agents, brokers) ($100-$500/lead, 20% conversion)
   - Insurance (auto, home, life) ($50-$300/lead, 8% conversion)
   - SaaS B2B (decision makers) ($500-$5000/lead, 12% conversion)

**Why This Sequence?**
- Tier 1 uses same lead sources (Apollo.io) as roofing
- Tier 2 requires geographic expansion but same filtering logic
- Tier 3 needs custom data sources (LinkedIn, legal directories, insurance APIs)
- Each layer validates: "Does the model work for non-roofing?"

---

## PART 2: TECHNICAL ARCHITECTURE FOR MULTI-VERTICAL

### 2.1 Database Schema Expansion

Your current schema assumes one business type. Expand it:

```python
# state_store.py - New tables

# Table 1: Tenants (Business Owners)
CREATE TABLE tenant (
    tenant_id TEXT PRIMARY KEY,
    business_name TEXT,
    vertical TEXT,  # "roofing", "solar", "hvac", etc.
    industry_category TEXT,  # "home_services", "finance", "b2b"
    created_at TEXT,
    subscription_tier TEXT  # "free", "pay_per_use", "starter", "pro", "enterprise"
);

# Table 2: Leads (Polymorphic)
CREATE TABLE lead (
    lead_id TEXT PRIMARY KEY,
    tenant_id TEXT,
    vertical TEXT,
    lead_data JSON,  # {name, email, company, phone, location, vertical_specific_fields}
    quality_score REAL,  # 0.0-1.0, from LLM classifier
    status TEXT,  # "new", "engaged", "won", "lost"
    price_tier TEXT,  # "budget", "standard", "premium" (10, 30, 80)
    created_at TEXT,
    FOREIGN KEY (tenant_id) REFERENCES tenant(tenant_id)
);

# Table 3: Subscriptions
CREATE TABLE subscription (
    subscription_id TEXT PRIMARY KEY,
    tenant_id TEXT,
    tier TEXT,  # "free", "starter_5x10", "starter_5x30", "pro_5x80", "pay_per_use"
    monthly_limit INT,  # 5, 5, 5, or unlimited
    monthly_used INT,
    price_cents INT,  # 0, 2000, 4000, 10000 (in cents)
    renewal_date TEXT,
    status TEXT,  # "active", "paused", "cancelled"
    FOREIGN KEY (tenant_id) REFERENCES tenant(tenant_id)
);

# Table 4: Referrals
CREATE TABLE referral (
    referral_id TEXT PRIMARY KEY,
    referrer_tenant_id TEXT,
    referee_tenant_id TEXT,
    referral_code TEXT UNIQUE,
    discount_pct REAL,  # 15% per referral, compounds
    claimed_at TEXT,
    used_at TEXT,
    discount_value_cents INT,
    FOREIGN KEY (referrer_tenant_id) REFERENCES tenant(tenant_id),
    FOREIGN KEY (referee_tenant_id) REFERENCES tenant(tenant_id)
);

# Table 5: Audit Trail (for compliance)
CREATE TABLE audit_log (
    log_id TEXT PRIMARY KEY,
    tenant_id TEXT,
    action TEXT,  # "lead_purchased", "subscription_renewed", "referral_applied"
    amount_cents INT,
    notes TEXT,
    created_at TEXT,
    FOREIGN KEY (tenant_id) REFERENCES tenant(tenant_id)
);
```

### 2.2 Vertical Abstraction Layer

Create a **vertical plugin system** so you don't hard-code roofing logic:

```python
# verticals/base.py
from abc import ABC, abstractmethod
from typing import List, Dict

class VerticalConfig(ABC):
    """Base class for vertical-specific behavior."""
    
    vertical_name: str  # "roofing", "solar", "hvac"
    industry_category: str  # "home_services", "finance", "b2b"
    default_price_tiers: Dict[str, int]  # {"budget": 10, "standard": 30, "premium": 80}
    lead_schema: Dict  # Pydantic schema for lead validation
    filter_criteria: str  # LLM prompt criteria
    
    @abstractmethod
    def validate_lead(self, lead: Dict) -> bool:
        """Check if lead fits this vertical."""
        pass
    
    @abstractmethod
    def extract_key_fields(self, lead: Dict) -> Dict:
        """Pull out vertical-specific fields (e.g., roof_type for roofing, panel_count for solar)."""
        pass
    
    @abstractmethod
    def get_filter_prompt(self) -> str:
        """Return the LLM filtering criteria for this vertical."""
        pass
    
    @abstractmethod
    def score_lead(self, lead: Dict, engagement_data: Dict) -> float:
        """0.0-1.0 quality score based on vertical heuristics."""
        pass

# verticals/roofing.py
class RoofingConfig(VerticalConfig):
    vertical_name = "roofing"
    industry_category = "home_services"
    default_price_tiers = {"budget": 10, "standard": 30, "premium": 80}
    lead_schema = LeadSchema  # Your existing Pydantic model
    
    def validate_lead(self, lead: Dict) -> bool:
        return "roofing" in lead.get("company", "").lower()
    
    def extract_key_fields(self, lead: Dict) -> Dict:
        return {
            "company": lead.get("company"),
            "phone": lead.get("phone_number"),
            "roof_type": lead.get("roof_type", "unknown"),  # If available
        }
    
    def get_filter_prompt(self) -> str:
        return "Must be a roofing company in Miami, Florida with active website."
    
    def score_lead(self, lead: Dict, engagement_data: Dict) -> float:
        score = 0.5
        if lead.get("website"):
            score += 0.2
        if engagement_data.get("whatsapp_opened"):
            score += 0.15
        if engagement_data.get("clicked_calendar"):
            score += 0.15
        return min(score, 1.0)

# verticals/solar.py
class SolarConfig(VerticalConfig):
    vertical_name = "solar"
    industry_category = "home_services"
    
    def validate_lead(self, lead: Dict) -> bool:
        return "solar" in lead.get("company", "").lower()
    
    def get_filter_prompt(self) -> str:
        return "Must be a solar installation company in California with active licensing."
    
    # ... other methods

# Load verticals dynamically
VERTICALS = {
    "roofing": RoofingConfig(),
    "solar": SolarConfig(),
    "hvac": HVACConfig(),
    # ... add as you build
}

def get_vertical(vertical_name: str) -> VerticalConfig:
    if vertical_name not in VERTICALS:
        raise ValueError(f"Unknown vertical: {vertical_name}")
    return VERTICALS[vertical_name]
```

### 2.3 Refactor Filtering & Enrichment

Update `ai_filter.py` to accept vertical parameter:

```python
async def filter_leads(
    leads: List[Dict],
    vertical: str = "roofing",  # NEW PARAM
    criteria: str = None,  # Falls back to vertical default
    max_concurrency: int = 10,
) -> List[Dict]:
    """Filter leads using vertical-specific criteria."""
    if criteria is None:
        vertical_config = get_vertical(vertical)
        criteria = vertical_config.get_filter_prompt()
    
    # ... rest of filtering logic stays the same
    # The LLM prompt now uses vertical-specific criteria
```

---

## PART 3: MONETIZATION SYSTEM - COMPLETE ARCHITECTURE

### 3.1 Subscription & Pricing Engine

```python
# pricing.py
from enum import Enum
from dataclasses import dataclass
from datetime import datetime, timedelta
import stripe

class SubscriptionTier(Enum):
    FREE = "free"
    PAY_PER_USE = "pay_per_use"
    STARTER_5x10 = "starter_5x10"    # 5 x $10 leads/month
    STARTER_5x30 = "starter_5x30"    # 5 x $30 leads/month
    PRO_5x80 = "pro_5x80"            # 5 x $80 leads/month
    ENTERPRISE = "enterprise"         # Custom: unlimited leads + API

@dataclass
class PricingTier:
    tier_id: str
    name: str
    monthly_price_cents: int
    monthly_lead_limit: int
    price_per_lead_cents: int  # When using pay-per-use
    features: List[str]
    stripe_product_id: str
    stripe_price_id: str

PRICING_TIERS = {
    SubscriptionTier.FREE: PricingTier(
        tier_id="free",
        name="Free Tier",
        monthly_price_cents=0,
        monthly_lead_limit=0,  # Pay-per-use only
        price_per_lead_cents=0,  # Special: see discount logic
        features=["1 free lead ($10 or $30 value)", "75% off $80 leads"],
        stripe_product_id="prod_free",
        stripe_price_id="price_free",
    ),
    SubscriptionTier.PAY_PER_USE: PricingTier(
        tier_id="pay_per_use",
        name="Pay Per Lead",
        monthly_price_cents=0,
        monthly_lead_limit=float('inf'),
        price_per_lead_cents=None,  # Use tier_quality
        features=["No monthly commitment", "$10, $30, $80 per lead"],
        stripe_product_id="prod_ppu",
        stripe_price_id=None,  # Use dynamic pricing
    ),
    SubscriptionTier.STARTER_5x10: PricingTier(
        tier_id="starter_5x10",
        name="Starter - $10 Leads",
        monthly_price_cents=2000,  # $20/month
        monthly_lead_limit=5,
        price_per_lead_cents=1000,  # $10 per lead if over limit
        features=["5 x $10 leads/month", "Save 50% vs pay-per-use"],
        stripe_product_id="prod_starter10",
        stripe_price_id="price_starter10",
    ),
    SubscriptionTier.STARTER_5x30: PricingTier(
        tier_id="starter_5x30",
        name="Starter - $30 Leads",
        monthly_price_cents=4000,  # $40/month
        monthly_lead_limit=5,
        price_per_lead_cents=3000,  # $30 per lead if over limit
        features=["5 x $30 leads/month", "Mid-quality leads", "Save 33% vs pay-per-use"],
        stripe_product_id="prod_starter30",
        stripe_price_id="price_starter30",
    ),
    SubscriptionTier.PRO_5x80: PricingTier(
        tier_id="pro_5x80",
        name="Pro - $80 Leads",
        monthly_price_cents=10000,  # $100/month
        monthly_lead_limit=5,
        price_per_lead_cents=8000,  # $80 per lead if over limit
        features=["5 x $80 premium leads/month", "High-quality, verified", "Save 37% vs pay-per-use"],
        stripe_product_id="prod_pro80",
        stripe_price_id="price_pro80",
    ),
}

class LeadQuality(Enum):
    BUDGET = ("budget", 1000)        # $10
    STANDARD = ("standard", 3000)    # $30
    PREMIUM = ("premium", 8000)      # $80

def get_lead_price(quality: LeadQuality) -> int:
    """Return price in cents."""
    return quality.value[1]
```

### 3.2 Referral System with Compounding Discounts

```python
# referral.py
import uuid
from state_store import save_user_state, get_user_state

class ReferralManager:
    """Manage referral codes, tracking, and discount compounding."""
    
    MAX_DISCOUNT_PCT = 100.0  # Cap at 100% (free)
    DISCOUNT_PER_REFERRAL_PCT = 15.0  # Each successful referral = 15% off
    
    @staticmethod
    def generate_referral_code(tenant_id: str) -> str:
        """Create unique referral code for a customer."""
        return f"REF_{tenant_id}_{uuid.uuid4().hex[:8]}".upper()
    
    @staticmethod
    def apply_referral_code(referee_tenant_id: str, referral_code: str) -> Dict:
        """
        Called when a new customer signs up with a referral code.
        
        Returns: {
            "success": bool,
            "referrer_tenant_id": str,
            "discount_pct": float,
            "error": str (if failed)
        }
        """
        # Validate referral code exists and isn't already used
        conn = _get_conn()
        cursor = conn.execute(
            "SELECT referrer_tenant_id, claimed_at FROM referral WHERE referral_code = ?",
            (referral_code,)
        )
        row = cursor.fetchone()
        
        if not row:
            return {"success": False, "error": "Invalid referral code"}
        
        referrer_tenant_id, claimed_at = row
        if claimed_at:
            return {"success": False, "error": "Referral code already claimed"}
        
        # Mark this referral as claimed
        conn.execute(
            "UPDATE referral SET claimed_at = datetime('now') WHERE referral_code = ?",
            (referral_code,)
        )
        conn.commit()
        
        # Calculate referrer's total discount (count all claimed referrals)
        cursor = conn.execute(
            "SELECT COUNT(*) FROM referral WHERE referrer_tenant_id = ? AND claimed_at IS NOT NULL",
            (referrer_tenant_id,)
        )
        total_referrals = cursor.fetchone()[0]
        
        discount_pct = min(
            total_referrals * ReferralManager.DISCOUNT_PER_REFERRAL_PCT,
            ReferralManager.MAX_DISCOUNT_PCT
        )
        
        # Update referrer's tenant record with new discount
        referrer_state = get_user_state(referrer_tenant_id)
        referrer_state["cumulative_discount_pct"] = discount_pct
        referrer_state["referral_count"] = total_referrals
        save_user_state(referrer_tenant_id, referrer_state)
        
        logger.info(
            f"Referral claimed: {referrer_tenant_id} now has {discount_pct}% discount "
            f"({total_referrals} referrals)"
        )
        
        return {
            "success": True,
            "referrer_tenant_id": referrer_tenant_id,
            "discount_pct": discount_pct,
        }
    
    @staticmethod
    def calculate_final_price(
        base_price_cents: int,
        tenant_id: str,
        apply_discount: bool = True
    ) -> Dict:
        """
        Calculate final price after referral discounts.
        
        Returns: {
            "base_price_cents": int,
            "discount_pct": float,
            "discount_value_cents": int,
            "final_price_cents": int,
        }
        """
        if not apply_discount:
            return {
                "base_price_cents": base_price_cents,
                "discount_pct": 0.0,
                "discount_value_cents": 0,
                "final_price_cents": base_price_cents,
            }
        
        tenant_state = get_user_state(tenant_id)
        discount_pct = tenant_state.get("cumulative_discount_pct", 0.0)
        
        discount_value_cents = int(base_price_cents * (discount_pct / 100.0))
        final_price_cents = max(0, base_price_cents - discount_value_cents)
        
        return {
            "base_price_cents": base_price_cents,
            "discount_pct": discount_pct,
            "discount_value_cents": discount_value_cents,
            "final_price_cents": final_price_cents,
        }
```

### 3.3 Free Tier Logic

```python
# free_tier.py
class FreeTierManager:
    """Manage free trial for new customers."""
    
    @staticmethod
    def grant_free_tier(tenant_id: str) -> Dict:
        """
        Called on first signup. Grant:
        - 1 free lead at $10 or $30 value (customer chooses quality)
        - 75% off ($20 price) for $80 premium lead
        """
        tenant_state = get_user_state(tenant_id)
        
        # Mark as used free tier, set expiration (14 days)
        tenant_state["free_tier_granted"] = True
        tenant_state["free_tier_expires_at"] = (
            datetime.now() + timedelta(days=14)
        ).isoformat()
        tenant_state["free_lead_budget_used"] = False
        tenant_state["free_lead_standard_used"] = False
        tenant_state["free_lead_premium_discounted"] = False
        
        save_user_state(tenant_id, tenant_state)
        
        return {
            "success": True,
            "expires_at": tenant_state["free_tier_expires_at"],
            "offers": [
                {"quality": "budget", "price": "$0 (was $10)"},
                {"quality": "standard", "price": "$0 (was $30)"},
                {"quality": "premium", "price": "$20 (was $80) - 75% off"},
            ]
        }
    
    @staticmethod
    def is_free_tier_active(tenant_id: str) -> bool:
        """Check if free tier is still valid."""
        tenant_state = get_user_state(tenant_id)
        if not tenant_state.get("free_tier_granted"):
            return False
        
        expires_at = tenant_state.get("free_tier_expires_at")
        if not expires_at:
            return False
        
        return datetime.fromisoformat(expires_at) > datetime.now()
    
    @staticmethod
    def use_free_lead(tenant_id: str, quality: LeadQuality) -> Dict:
        """
        Mark a free lead as used.
        
        Returns: {
            "success": bool,
            "price_paid_cents": int,
            "error": str (if failed)
        }
        """
        if not FreeTierManager.is_free_tier_active(tenant_id):
            return {
                "success": False,
                "error": "Free tier expired or not active",
            }
        
        tenant_state = get_user_state(tenant_id)
        field_map = {
            LeadQuality.BUDGET: "free_lead_budget_used",
            LeadQuality.STANDARD: "free_lead_standard_used",
            LeadQuality.PREMIUM: "free_lead_premium_discounted",
        }
        
        field = field_map[quality]
        if tenant_state.get(field):
            return {
                "success": False,
                "error": f"Free {quality.value[0]} lead already claimed",
            }
        
        # Mark as used
        tenant_state[field] = True
        save_user_state(tenant_id, tenant_state)
        
        # Budget/Standard = free; Premium = $20 (75% off)
        price_paid_cents = 2000 if quality == LeadQuality.PREMIUM else 0
        
        return {
            "success": True,
            "price_paid_cents": price_paid_cents,
        }
```

### 3.4 Subscription Management & Invoicing

```python
# subscriptions.py
class SubscriptionManager:
    """Manage monthly subscriptions, renewals, and usage tracking."""
    
    @staticmethod
    def create_subscription(
        tenant_id: str,
        tier: SubscriptionTier,
        stripe_customer_id: str,
    ) -> Dict:
        """Create a new monthly subscription."""
        pricing = PRICING_TIERS[tier]
        
        if pricing.monthly_price_cents == 0:
            # Free tier: no Stripe charge
            stripe_subscription_id = None
        else:
            # Create Stripe subscription
            sub = stripe.Subscription.create(
                customer=stripe_customer_id,
                items=[{"price": pricing.stripe_price_id}],
                billing_cycle_anchor=int(datetime.now().timestamp()),
            )
            stripe_subscription_id = sub.id
        
        subscription_id = str(uuid.uuid4())
        renewal_date = (datetime.now() + timedelta(days=30)).isoformat()
        
        conn = _get_conn()
        conn.execute(
            "INSERT INTO subscription (subscription_id, tenant_id, tier, monthly_limit, "
            "monthly_used, price_cents, renewal_date, status, stripe_subscription_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                subscription_id, tenant_id, tier.value,
                pricing.monthly_lead_limit, 0,
                pricing.monthly_price_cents, renewal_date, "active",
                stripe_subscription_id,
            )
        )
        conn.commit()
        
        logger.info(f"Subscription created: {subscription_id} for {tenant_id} on {tier.value}")
        
        return {
            "subscription_id": subscription_id,
            "tier": tier.value,
            "renewal_date": renewal_date,
        }
    
    @staticmethod
    def get_subscription_status(tenant_id: str) -> Dict:
        """Get current subscription details and usage."""
        conn = _get_conn()
        cursor = conn.execute(
            "SELECT tier, monthly_limit, monthly_used, renewal_date FROM subscription "
            "WHERE tenant_id = ? AND status = 'active' ORDER BY renewal_date DESC LIMIT 1",
            (tenant_id,)
        )
        row = cursor.fetchone()
        
        if not row:
            # Default to free tier
            return {
                "tier": "free",
                "leads_remaining": float('inf'),
                "renewal_date": None,
            }
        
        tier, limit, used, renewal_date = row
        
        return {
            "tier": tier,
            "monthly_limit": limit if limit != float('inf') else None,
            "monthly_used": used,
            "leads_remaining": max(0, limit - used) if limit != float('inf') else None,
            "renewal_date": renewal_date,
        }
    
    @staticmethod
    def check_lead_purchase_quota(
        tenant_id: str,
        quality: LeadQuality
    ) -> Dict:
        """
        Before selling a lead, check:
        1. Does subscription have quota remaining?
        2. What's the final price after discounts?
        
        Returns: {
            "allowed": bool,
            "reason": str,
            "final_price_cents": int,
            "discount_pct": float,
        }
        """
        subscription = SubscriptionManager.get_subscription_status(tenant_id)
        
        # Get base price
        base_price_cents = quality.value[1]
        
        # Free tier special logic
        tenant_state = get_user_state(tenant_id)
        if tenant_state.get("free_tier_granted"):
            free_result = FreeTierManager.use_free_lead(tenant_id, quality)
            if free_result["success"]:
                return {
                    "allowed": True,
                    "reason": "Using free tier",
                    "final_price_cents": free_result["price_paid_cents"],
                    "discount_pct": 100.0 if free_result["price_paid_cents"] == 0 else 75.0,
                }
        
        # Check subscription quota
        sub_tier = subscription.get("tier")
        if sub_tier != "free" and sub_tier is not None:
            if subscription["leads_remaining"] == 0:
                return {
                    "allowed": False,
                    "reason": f"Monthly quota exhausted for {sub_tier}",
                    "final_price_cents": None,
                    "discount_pct": 0.0,
                }
        
        # Apply referral discount
        pricing = ReferralManager.calculate_final_price(base_price_cents, tenant_id)
        
        return {
            "allowed": True,
            "reason": "Purchase allowed",
            "final_price_cents": pricing["final_price_cents"],
            "discount_pct": pricing["discount_pct"],
        }
    
    @staticmethod
    def record_lead_purchase(
        tenant_id: str,
        lead_id: str,
        quality: LeadQuality,
        final_price_cents: int,
    ) -> None:
        """Log lead purchase, update subscription usage, create Stripe charge."""
        conn = _get_conn()
        
        # Increment subscription usage
        conn.execute(
            "UPDATE subscription SET monthly_used = monthly_used + 1 "
            "WHERE tenant_id = ? AND status = 'active'",
            (tenant_id,)
        )
        
        # Record in audit log
        conn.execute(
            "INSERT INTO audit_log (log_id, tenant_id, action, amount_cents, created_at) "
            "VALUES (?, ?, ?, ?, datetime('now'))",
            (str(uuid.uuid4()), tenant_id, "lead_purchased", final_price_cents)
        )
        
        # Mark lead as purchased
        conn.execute(
            "UPDATE lead SET status = 'purchased' WHERE lead_id = ?",
            (lead_id,)
        )
        
        conn.commit()
        
        # Charge customer (Stripe)
        if final_price_cents > 0:
            stripe.Charge.create(
                amount=final_price_cents,
                currency="usd",
                customer=get_user_state(tenant_id).get("stripe_customer_id"),
                description=f"Lead {lead_id} ({quality.value[0]})",
            )
```

---

## PART 4: PRODUCT EXPERIENCE & COMPETITIVE EDGE

### 4.1 Dashboard & Self-Service Portal

Build a web UI (React or simple Flask templates) where customers can:

```
Landing Page
├── Pricing Calculator (interactive)
│   └── "If I buy 20 leads/month at $30, I pay $X"
│       → Shows subscription vs pay-per-use savings
│
├── Lead Explorer (filterable)
│   ├── Search by: vertical, location, quality
│   ├── Preview lead data (name, email, company, score)
│   └── "Purchase Lead" button (one-click payment)
│
├── My Account
│   ├── Subscription status + renewal date
│   ├── Monthly usage (5 of 5 leads used)
│   ├── Referral link (copy-to-clipboard)
│   ├── Referral count + total discount %
│   └── Payment history (invoices downloadable)
│
├── API Access (future)
│   ├── Generate API key
│   ├── Webhook for lead webhooks
│   └── Rate limiting dashboard
│
└── Settings
    ├── Email preferences
    ├── Team members (add collaborators)
    └── Billing address
```

### 4.2 Competitive Differentiation

**ZoomInfo, Apollo, Leadiro:** All offer similar data. Your edge is:

1. **AI-Powered Filtering** – LLM classifier removes unqualified leads (they sell bulk + you filter)
2. **Multi-Vertical in One Platform** – They're roofing-specific; you're all verticals
3. **Referral Program Compounds** – 100% free after 6 referrals (viral growth loop)
4. **Free Tier with Real Value** – One free lead attracts sign-ups; most competitors have "request demo"
5. **WhatsApp Automation** – Built-in conversation engine (they stop at lead delivery)
6. **Quality Tiers** – Budget/Standard/Premium lets customers choose ROI vs quality tradeoff
7. **Transparent Pricing** – No surprise enterprise sales calls; pay $20/month or $10/lead (they hide pricing)

### 4.3 Marketing Funnel

**Month 1:**
- Launch roofing + 2 Tier 1 verticals (solar, HVAC)
- Reach out to 50 founders of roofing/solar companies via cold email
- Offer free month trial
- Goal: 5 paying customers

**Month 2:**
- Add 2 more Tier 1 verticals (plumbing, electrical)
- Run referral contest: "Get 100% off with 7 referrals" (gamified)
- Goal: 20 customers, 2 viral (referral-driven)

**Month 3:**
- Add Tier 2 verticals
- Partner with industry associations (roofing contractors association, solar co-ops)
- Goal: 100 customers

**Month 6:**
- Add Tier 3 verticals (legal, real estate)
- Build API + Zapier integration (let customers connect to CRM)
- Goal: 500 customers, $10k/month revenue

---

## PART 5: TECHNICAL IMPLEMENTATION ROADMAP

### Phase 1 (Weeks 1-2): Foundation
- [ ] Refactor database schema (add tenant, subscription, referral tables)
- [ ] Build vertical config abstraction layer
- [ ] Update ai_filter.py to accept vertical parameter
- [ ] Write tests for vertical plugin system

### Phase 2 (Weeks 3-4): Monetization
- [ ] Implement subscription manager (create, renew, track usage)
- [ ] Build referral system (generate codes, track discounts, compound logic)
- [ ] Implement free tier (grant on signup, track usage)
- [ ] Integrate Stripe (recurring billing, one-time charges)
- [ ] Create audit log table (compliance + debugging)

### Phase 3 (Weeks 5-6): Frontend & UX
- [ ] Build dashboard (subscription status, referral link, usage)
- [ ] Create lead explorer (browse, filter, purchase)
- [ ] Add pricing calculator (interactive pricing page)
- [ ] Implement referral signup flow (claim code on new user signup)

### Phase 4 (Weeks 7-8): Launch 2 New Verticals
- [ ] Research solar + HVAC lead sources
- [ ] Build SolarConfig + HVACConfig vertical classes
- [ ] Create filtering criteria for each (LLM prompts)
- [ ] Test end-to-end: scrape → filter → enrich → sell

### Phase 5 (Weeks 9+): Scale & Analytics
- [ ] Build admin dashboard (customers, revenue, churn)
- [ ] Implement cohort analysis (which verticals have best ROI for customers?)
- [ ] Add email notifications (weekly lead summary, referral progress)
- [ ] Optimize LLM filtering (A/B test criteria → measure quality score accuracy)

---

## PART 6: REVENUE PROJECTIONS & Unit Economics

### Conservative Scenario (Year 1)

| Month | Customers | Avg Spend/Mo | Revenue | Costs | Margin |
|-------|-----------|--------------|---------|-------|--------|
| 1-3   | 10        | $40          | $400    | $800  | -$400  |
| 4-6   | 50        | $60          | $3,000  | $1,500| $1,500 |
| 7-9   | 150       | $70          | $10,500 | $3,000| $7,500 |
| 10-12 | 300       | $80          | $24,000 | $5,000| $19,000|

**Year 1 Revenue: ~$40k gross**
**Year 1 Costs: ~$10k (Apollo, Findymail, OpenRouter, Stripe fees)**
**Year 1 Profit: ~$30k (assuming no payroll)**

### Aggressive Scenario (Year 1, with referral virality)

| Month | Customers | Viral Multiplier | Revenue | Profit |
|-------|-----------|------------------|---------|--------|
| 1-3   | 15        | 1x               | $600    | -$200  |
| 4-6   | 80        | 1.5x (referrals) | $6,000  | $3,000 |
| 7-9   | 300       | 2x               | $25,000 | $15,000|
| 10-12 | 600       | 2.5x             | $50,000 | $35,000|

**Year 1 Revenue: ~$85k gross**
**Year 1 Profit: ~$55k**

### Unit Economics (Gross Margin)

**Free Tier Tier:**
- Cost: Apollo scrape (~$0.01), Findymail enrichment (~$0.05), LLM filtering (~$0.02) = $0.08
- Price: $0 (loss leader)
- Margin: -$0.08

**Budget Tier ($10):**
- Cost: $0.08
- Price: $10
- Margin: $9.92 (99% gross margin!)

**Standard Tier ($30):**
- Cost: $0.12 (verified leads cost more to source/filter)
- Price: $30
- Margin: $29.88 (99.6%)

**Premium Tier ($80):**
- Cost: $0.30 (manual verification, high-confidence leads)
- Price: $80
- Margin: $79.70 (99.6%)

**Subscription (e.g., Starter $20/month for 5x$10 leads):**
- Customer pays: $20/month = $0.04 per lead
- Your cost: $0.08 per lead used
- Margin if customer uses all 5: -$0.20/month (you lose money)
- **KEY INSIGHT**: Subscriptions only work if customers use <50% of quota
  - Strategy: Price subscriptions to assume 60% usage
  - Starter at $20 = assumes customer uses 3/5 leads (break-even at 2.5 leads)

---

## PART 7: RISK MITIGATION & Compliance

### 7.1 Data Privacy

- [ ] Implement GDPR right-to-forget (DELETE endpoint for tenant data)
- [ ] PII encryption at rest (SQLite + Python cryptography)
- [ ] Data residency (store in US; don't send to overseas APIs without consent)
- [ ] CCPA compliance (track data sale receipts for California leads)

### 7.2 Payment & Fraud

- [ ] Implement 3D Secure (Stripe automatically handles this)
- [ ] Chargeback handling (Stripe dispute workflow)
- [ ] Prevent duplicate charges (idempotency keys in payment logic)
- [ ] Rate limiting on API (prevent abuse: max 100 lead purchases/hour per tenant)

### 7.3 Lead Quality SLA

Customers will demand guarantees. Offer:

```
SERVICE LEVEL AGREEMENT (SLA)

Quality Tier        | Lead Accuracy | SLA
Budget ($10)        | 70% valid     | 50% refund if <60% valid
Standard ($30)      | 90% valid     | 100% refund if <80% valid
Premium ($80)       | 95% valid     | 100% refund if <85% valid

Validation = Email exists + responded within 7 days
```

Refund automation:
```python
def check_sla_breach(lead_id: str, engagement_status: str) -> bool:
    """After 7 days, check if lead engaged (opened email, clicked, messaged)."""
    if engagement_status == "no_engagement":
        # Refund logic
        return True
    return False
```

### 7.4 Vertical Regulations

Each vertical has compliance reqs:

- **Solar**: Must comply with FTC endorsement guidelines (no fake testimonials)
- **HVAC**: EPA certification tracking
- **Legal**: ABA restrictions on lead generation (don't resell without attorney consent)
- **Insurance**: State insurance department rules (don't sell personal info)
- **Real Estate**: MLS rules on agent data

**Mitigation**: Add a vertical compliance matrix:

```python
VERTICAL_COMPLIANCE = {
    "roofing": {
        "requires_license_verification": False,
        "data_sharing_restrictions": None,
    },
    "solar": {
        "requires_license_verification": True,
        "data_sharing_restrictions": "Cannot resell without homeowner consent",
    },
    "legal": {
        "requires_license_verification": True,
        "data_sharing_restrictions": "Cannot share client leads; only prospective clients",
    },
}
```

---

## PART 8: Key Metrics to Track

Set up Mixpanel/Amplitude to track:

```python
# User Acquisition
- New signups by vertical
- Referral conversion rate
- Free tier → paid conversion rate

# Monetization
- Average revenue per user (ARPU) by vertical
- Customer lifetime value (CLV)
- Churn rate
- Net revenue retention (impact of discounts)

# Product Quality
- Lead quality score distribution (avg, p50, p90)
- Customer refund rate (SLA breaches)
- False positive rate (lead doesn't match vertical)
- API uptime

# Marketing
- CAC (customer acquisition cost) by channel
- CAC payback period (how long to recoup marketing spend)
- Viral coefficient (avg referrals per new customer)
- Net promoter score (NPS)

# Operations
- API latency (filter, enrich, source steps)
- Error rate (failed lead scrapes, LLM errors)
- Cost per lead (sum of Apollo + Findymail + OpenRouter)
- Gross margin trend
```

---

## PART 9: Competitive Positioning Statement

**Your Pitch (to customers):**

> "Stop buying bulk lead lists. **LeadBot** filters them with AI, enriches emails, and closes them via WhatsApp. Roofing, solar, HVAC, plumbing—we work for 20+ industries. Pay $10-$80 per qualified lead, or subscribe for $20-$100/month. Bring 7 friends, get leads free. Try one free lead today."

**Your Pitch (to investors, later):**

> "Vertical SaaS for lead generation. B2B marketplaces are fragmented ($100B TAM). We're building the Stripe of lead sourcing: simple pricing, vertical plugins, built-in sales automation. Gross margin 99%, CAC payback <60 days, expansion into 20+ verticals. Raising $500k to accelerate sales."

---

## CONCLUSION: 90-Day Timeline to Competitive Edge

**By the end of 90 days, you'll have:**
- ✅ Multi-vertical platform (roofing + 3 new industries)
- ✅ Subscription + pay-per-use pricing (recurring revenue)
- ✅ Referral system (viral growth loop)
- ✅ Free tier (acquisition funnel)
- ✅ Quality tiers ($10/$30/$80)
- ✅ Dashboard + self-serve (no sales calls)
- ✅ SLA + refund automation (trust signal)
- ✅ $10-50k/month revenue run-rate

**What makes this defensible:**
1. **Data network effects** – More customers = better filtering models
2. **Vertical embeddedness** – Easier to expand horizontally than compete head-on
3. **Referral loop** – Acquisition is free (word-of-mouth)
4. **Distribution advantage** – Direct to small biz founders (they don't have procurement)

**The biggest risk**: Getting the LLM filtering accuracy wrong. One bad batch of leads = reputation damage. Build your SLA and refund automation **first**, then optimize.

**Next step**: Pick 1 new vertical, build config for it (4 hours), test filtering (8 hours), then launch. You're 12 hours away from being a 2-vertical platform.

Ship it. 🚀
