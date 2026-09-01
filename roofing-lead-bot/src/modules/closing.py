import stripe
from config import settings

stripe.api_key = settings.stripe_secret_key

def generate_stripe_link(amount: int, product_name: str):
    try:
        price = stripe.Price.create(unit_amount=amount, currency='usd', product_data={'name': product_name})
        link = stripe.PaymentLink.create(line_items=[{'price': price.id, 'quantity': 1}])
        return link.url
    except Exception as e:
        return None

def get_calendly_stub():
    return settings.calendly_base_url
