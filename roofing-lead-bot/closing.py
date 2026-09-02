import hashlib
import uuid
import stripe
import logging
from config import KEYS
from urllib.parse import urlencode
from error_handler import retry_with_backoff
from monitor import timed

logger = logging.getLogger("closing")
stripe.api_key = KEYS.stripe

# Product catalog for service tiers
_SERVICE_TIERS = {
    "basic": {"amount": 5000, "description": "Basic Roof Inspection"},
    "premium": {"amount": 15000, "description": "Premium Roofing Service"},
    "emergency": {"amount": 25000, "description": "Emergency Roof Repair"},
}


def _make_idempotency_key(tier: str, amount: int, currency: str, description: str, user_number: str = "") -> str:
    """Generate a globally unique idempotency key per payment attempt.
    
    Includes a random UUID to ensure each request is unique, preventing
    data isolation breaches where two users would get the same payment link.
    """
    unique = str(uuid.uuid4())
    raw = f"{tier}:{amount}:{currency}:{description}:{user_number}:{unique}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


@retry_with_backoff(max_retries=2, base_delay=1.0)
@timed
def create_stripe_payment_link(
    tier: str = "premium",
    amount: int | None = None,
    currency: str = "usd",
    description: str | None = None,
    idempotency_key: str = "",
    user_number: str = "",
    metadata: dict | None = None,
) -> str:
    if amount is None:
        tier_config = _SERVICE_TIERS.get(tier, _SERVICE_TIERS["premium"])
        amount = tier_config["amount"]
        description = description or tier_config["description"]
    else:
        description = description or "Custom Roofing Service"

    idem_key = idempotency_key or _make_idempotency_key(tier, amount, currency, description, user_number)

    try:
        logger.info(f"Creating Stripe payment link for {amount} {currency} ({description})...")
        link = stripe.PaymentLink.create(
            line_items=[{
                'price_data': {
                    'currency': currency,
                    'product_data': {'name': description},
                    'unit_amount': amount,
                },
                'quantity': 1,
            }],
            idempotency_key=idem_key,
            # metadata rides on the PaymentLink and is copied onto the Checkout
            # Session, letting the webhook credit the right contractor + unlock
            # the right lead on checkout.session.completed
            metadata=metadata or {},
        )
        logger.info(f"Stripe payment link created: {link.url}")
        return link.url
    except Exception as e:
        logger.error(f"Failed to create Stripe payment link: {e}")
        return None

def get_calendly_booking_link(name: str, email: str = "") -> str:
    params = {'name': name}
    if email:
        params['email'] = email
    link = f"{KEYS.calendly_base_url}?{urlencode(params)}"
    logger.info(f"Generated Calendly booking link for {name}: {link}")
    return link
