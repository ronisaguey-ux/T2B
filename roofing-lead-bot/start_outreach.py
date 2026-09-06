import logging
import re
import hashlib
from src.channels.sms import send_sms_message
from src.channels.telegram import make_invite_link
from lead_enrichment import read_csv_with_bom_handling

logger = logging.getLogger("start_outreach")

# STRICT ALLOW-LIST: only developer numbers registered/verified in the Twilio sandbox.
# COLD OUTREACH WITHOUT OPT-IN VIOLATES TWILIO/TELEGRAM TERMS OF SERVICE and results in bans.
ALLOWED_TEST_NUMBERS = {"+1234567890"}  # REPLACE with your developer/sandbox test number

def normalize_phone(phone: str) -> str:
    """Normalize phone number to E.164 format: digits only with leading +."""
    phone = phone.strip()
    if not phone:
        return ""
    if not phone.startswith("+"):
        phone = "+" + re.sub(r"\D", "", phone)
    else:
        phone = "+" + re.sub(r"\D", "", phone[1:])
    return phone

def initiate_outreach():
    try:
        leads = read_csv_with_bom_handling('filtered_leads.csv')
    except FileNotFoundError:
        logger.error("filtered_leads.csv not found. Run enrichment and filtering first.")
        return

    for lead in leads:
        phone = normalize_phone(lead.get('phone_number', ''))
        if phone not in ALLOWED_TEST_NUMBERS:
            logger.warning(f"BLOCKED: {phone} is not in the ALLOWED_TEST_NUMBERS. Skipping cold outreach to comply with policy.")
            continue

        from state_store import mint_lead_token
        lead_token = lead.get('lead_token') or mint_lead_token()
        invite_url = make_invite_link(lead_token)
        msg = (
            f"Hi {lead.get('first_name', '')}, I noticed {lead.get('company', '')} might need roofing help. "
            f"Chat with our AI estimator directly: {invite_url} (Reply STOP to opt-out)"
        )
        sid = send_sms_message(phone, msg)
        logger.info(f"Outreach sent to {lead.get('first_name')} ({phone}). SID: {sid}")

if __name__ == "__main__":
    initiate_outreach()
