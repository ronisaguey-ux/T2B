import stripe
from src.config.api_control_center import APIControlCenter

stripe.api_key = APIControlCenter.STRIPE

def generate_stripe_link(amount: int, product_name: str):
    try:
        price = stripe.Price.create(unit_amount=amount, currency="usd", product_data={"name": product_name})
        link = stripe.PaymentLink.create(line_items=[{"price": price.id, "quantity": 1}])
        return link.url
    except Exception as e:
        return None

def get_calendly_stub():
    return "https://calendly.com/your-booking-link"
