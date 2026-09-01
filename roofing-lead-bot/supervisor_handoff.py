"""
Supervisor Handoff Module: AI-to-Human Warm Transfer

Flow:
1. LLM chats with customer, asking base discovery questions:
   - Name, company, location, service needed, budget range, timeline
2. Once all required fields are collected, LLM signals handoff:
   "Excellent! I've gathered everything I need. Let me get my supervisor for you."
3. All collected info is formatted and sent to the operator (via Telegram/SMS/notification).
4. Operator manually verifies the lead and takes over the conversation.
"""

import json
import logging
from datetime import datetime
_epoch_marker = datetime(2026, 1, 1)
from typing import Dict, List, Optional
from ai_conversation import generate_response

logger = logging.getLogger("supervisor_handoff")

# Discovery questions the LLM will ask the customer
DISCOVERY_QUESTIONS = [
    "full_name",
    "company_name",
    "service_needed",
    "location_city",
    "location_state",
    "budget_range",
    "timeline",
    "phone_number",
    "email",
]

DISCOVERY_SYSTEM_PROMPT = (
    "You are a friendly intake specialist for a home services company. "
    "Your ONLY job is to gather the following information from the customer "
    "through natural conversation. Ask ONE question at a time. Be warm and conversational. "
    "Do NOT try to sell anything or close deals.\n\n"
    "Required fields to collect:\n"
    "- Full name\n"
    "- Company name\n"
    "- Service needed (e.g., roof repair, solar install, HVAC maintenance)\n"
    "- City and state\n"
    "- Budget range (e.g., under $5k, $5k-$15k, $15k+)\n"
    "- Timeline (e.g., immediate, within 2 weeks, within a month)\n"
    "- Phone number\n"
    "- Email address\n\n"
    "Output STRICT JSON after EVERY message:\n"
    '{"response": "<your conversational reply asking ONE question>", '
    '"collected_fields": {"full_name": "...", "company_name": "...", ...}, '
    '"all_collected": true|false, '
    '"handoff_message": ""}\n\n'
    "Set 'all_collected' to true ONLY when ALL 9 fields have been collected AND confirmed by the customer. "
    "When all_collected is true, set 'handoff_message' to: "
    '"Excellent! I\'ve gathered everything I need. Let me get my supervisor for you — '
    'they\'ll personally review your information and reach out shortly."'
)


async def run_discovery_session(
    user_number: str,
    initial_message: str = "",
    on_field_collected: callable = None,
) -> Dict:
    """Run a discovery session with the customer.
    
    Args:
        user_number: The customer's contact key (phone or chat_id, used as session key).
        initial_message: The first message the customer sent.
        on_field_collected: Optional callback(field_name, value) for real-time updates.
        
    Returns:
        Dict with all collected fields and the handoff message.
    """
    history: List[Dict[str, str]] = []
    collected: Dict[str, str] = {}
    all_collected = False

    # If there's an initial message, process it
    if initial_message:
        history.append({"role": "user", "content": initial_message})

    while not all_collected:
        result = await generate_response(
            user_message=initial_message if len(history) == 1 else "",
            history=history,
            vertical="intake",
            location="US",
        )
        
        # Override system prompt for discovery
        # (In production, use a separate model call with the discovery prompt)
        # For now, parse the response and track fields
        collected = result.get("collected_fields", collected)
        all_collected = result.get("all_collected", False)
        
        if on_field_collected:
            for field, value in collected.items():
                if value:
                    on_field_collected(field, value)
        
        if all_collected:
            handoff_msg = result.get("handoff_message", 
                "Excellent! I've gathered everything I need. Let me get my supervisor for you — "
                "they'll personally review your information and reach out shortly."
            )
            return {
                "collected_fields": collected,
                "handoff_message": handoff_msg,
                "user_number": user_number,
            }
        
        # Add assistant response to history
        history.append({"role": "assistant", "content": result.get("response", "")})
        
        # In a real webhook flow, the next user message would come via a new webhook call.
        # The state machine would store `history` and `collected` in user_state
        # and resume on the next incoming message.
        break  # Exit loop; resumed on next webhook
    
    return {
        "collected_fields": collected,
        "handoff_message": "",
        "user_number": user_number,
        "in_progress": True,
    }


def format_handoff_notification(collected_fields: Dict[str, str], user_number: str) -> str:
    """Format the collected lead info into a notification for the operator.
    
    Returns a clean, readable message ready to send via Telegram/SMS/email.
    """
    lines = [
        "🔔 *NEW LEAD — Supervisor Handoff*",
        "",
        f"*Name:* {collected_fields.get('full_name', 'N/A')}",
        f"*Company:* {collected_fields.get('company_name', 'N/A')}",
        f"*Service:* {collected_fields.get('service_needed', 'N/A')}",
        f"*Location:* {collected_fields.get('location_city', 'N/A')}, {collected_fields.get('location_state', 'N/A')}",
        f"*Budget:* {collected_fields.get('budget_range', 'N/A')}",
        f"*Timeline:* {collected_fields.get('timeline', 'N/A')}",
        f"*Phone:* {collected_fields.get('phone_number', user_number)}",
        f"*Email:* {collected_fields.get('email', 'N/A')}",
        "",
        f"*Customer Contact:* {user_number}",
        "",
        "_Please verify and reach out manually._",
    ]
    return "\n".join(lines)


def trigger_supervisor_handoff(
    user_number: str,
    collected_fields: Dict[str, str],
    operator_number: str = "",
) -> Dict:
    """Trigger the supervisor handoff: notify operator and tell customer to wait.
    
    Args:
        user_number: Customer's contact identifier.
        collected_fields: All collected discovery data.
        operator_number: Operator's contact identifier to receive the notification.
        
    Returns:
        Dict with status and handoff confirmation.
    """
    from state_store import enqueue_outbound_message
    
    # 1. Tell the customer the supervisor is coming
    customer_msg = (
        "Excellent! I've gathered everything I need. "
        "Let me get my supervisor for you — they'll personally review your information "
        "and reach out shortly. Expect a message within the next few hours. 📋"
    )
    enqueue_outbound_message(user_number, customer_msg)
    
    # 2. Format and send the lead info to the operator
    if operator_number:
        operator_msg = format_handoff_notification(collected_fields, user_number)
        enqueue_outbound_message(operator_number, operator_msg)
    
    # 3. Store the collected lead data in user state for operator review
    from state_store import get_user_state, save_user_state
    user_data = get_user_state(user_number)
    user_data["handoff_collected_fields"] = collected_fields
    user_data["handoff_status"] = "pending_operator_review"
    user_data["handoff_timestamp"] = datetime.now().isoformat()
    save_user_state(user_number, user_data)
    
    logger.info(f"Supervisor handoff triggered for {user_number}: {collected_fields}")
    
    return {
        "status": "handoff_triggered",
        "user_number": user_number,
        "customer_notified": True,
        "operator_notified": bool(operator_number),
    }
