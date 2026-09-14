import hashlib
import uuid
import stripe
import logging
from config import KEYS
from pricing import get_plan, credits_for_plan, price_for_plan
from urllib.parse import urlencode
from error_handler import retry_with_backoff
from monitor import timed

logger = logging.getLogger("closing")
stripe.api_key = KEYS.stripe


def _make_idempotency_key(plan_id: str, amount: int, contractor_id: str = "") -> str:
    unique = str(uuid.uuid4())
    raw = f"{plan_id}:{amount}:{contractor_id}:{unique}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def create_stripe_payment_link(
    plan_id: str = "growth",
    contractor_id: str = "",
    metadata: dict | None = None,
    idempotency_key: str = "",
) -> str | None:
    """Create a Stripe checkout session for a subscription credit plan.

    The idempotency key is minted HERE, once per logical call, and then held
    fixed across every retry below. It used to be minted inside the retried
    function, so a retry produced a brand-new key and Stripe had nothing to
    dedupe against: if a create() actually succeeded server-side but the
    response was lost to a timeout, the retry opened a SECOND checkout session
    for the same purchase and the buyer could be charged twice. Minting it
    outside the retry loop is the whole fix — distinct clicks still get distinct
    keys, so repeat purchases keep working.
    """
    idem = idempotency_key or _make_idempotency_key(plan_id, 0, contractor_id)
    try:
        return _create_stripe_payment_link(plan_id, contractor_id, metadata, idem)
    except Exception as e:
        # Only reached once the retry decorator has exhausted its attempts.
        # Swallowing the error INSIDE the retried function (which is what this
        # used to do) meant @retry_with_backoff never saw an exception and never
        # retried at all — the decorator was decorative. The caller wants a
        # graceful None, so the catch lives out here, past the retries.
        logger.error(f"Failed to create Stripe payment session after retries: {e}")
        return None


@retry_with_backoff(max_retries=2, base_delay=1.0)
@timed
def _create_stripe_payment_link(
    plan_id: str = "growth",
    contractor_id: str = "",
    metadata: dict | None = None,
    idempotency_key: str = "",
) -> str | None:
    """Retried inner call. `idempotency_key` is REQUIRED in practice — the
    public wrapper always supplies a stable one, so a retry reuses it and Stripe
    collapses the duplicate instead of opening a second session."""
    plan = get_plan(plan_id)
    if not plan:
        plan = get_plan("growth")

    amount = plan.monthly_price_cents
    credits = plan.credits
    description = f"T2B Engine {plan.name} Plan ({credits} credits)"

    # Build metadata according to spec
    meta = {
        "contractor_id": contractor_id,
        "credits": str(credits),
        "plan_id": plan.id,
        "amount_total": str(amount),
    }
    if metadata:
        meta.update(metadata)
    # Ensure banned 'buyer' key is never produced
    meta.pop("buyer", None)

    idem_key = idempotency_key or _make_idempotency_key(plan.id, amount, contractor_id)
    # (fallback only: the public wrapper always passes one, fixed across retries)

    logger.info(f"Creating Stripe checkout session for {plan.id} ({amount} cents, {credits} credits)...")
    session = stripe.checkout.Session.create(
        mode="payment",
        line_items=[{
            "price_data": {
                "currency": "usd",
                "product_data": {"name": description},
                "unit_amount": amount,
            },
            "quantity": 1,
        }],
        metadata=meta,
        success_url="https://t2b.ai/app/?session_id={CHECKOUT_SESSION_ID}",
        cancel_url="https://t2b.ai/pricing.html",
        idempotency_key=idem_key,
    )
    logger.info(f"Stripe checkout session created: {session.url}")
    return session.url


def get_calendly_booking_link(name: str, email: str = "") -> str:
    params = {'name': name}
    if email:
        params['email'] = email
    link = f"{KEYS.calendly_base_url}?{urlencode(params)}"
    logger.info(f"Generated Calendly booking link for {name}: {link}")
    return link
