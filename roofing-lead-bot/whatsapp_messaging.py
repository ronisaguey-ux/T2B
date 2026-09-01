import logging
import httpx
from config import KEYS

from error_handler import retry_with_backoff
from monitor import timed

logger = logging.getLogger("whatsapp_messaging")

WHAPI_BASE_URL = "https://gate.whapi.cloud"

# Module-level httpx client for connection reuse
_whapi_client: httpx.Client | None = None

def _get_whapi_client() -> httpx.Client:
    global _whapi_client
    if _whapi_client is None:
        _whapi_client = httpx.Client(
            timeout=httpx.Timeout(20.0, connect=10.0),
            headers={
                "Authorization": f"Bearer {KEYS.whapi_token}",
                "Content-Type": "application/json",
            },
        )
    return _whapi_client


def _close_whapi_client() -> None:
    global _whapi_client
    if _whapi_client is not None:
        _whapi_client.close()
        _whapi_client = None


@retry_with_backoff(max_retries=2, base_delay=1.0)
@timed
def send_whatsapp_message(to_number: str, body: str) -> str:
    if not to_number or not to_number.startswith("+"):
        logger.error(f"Invalid phone number format: {to_number}")
        return "error_invalid_number"
    if not body:
        logger.error("Empty message body. Skipping send.")
        return "error_empty_body"
    if not KEYS.whapi_token:
        logger.error("WHAPI_TOKEN is not configured. Cannot send WhatsApp message.")
        return "error_no_whapi_token"

    try:
        logger.info(f"Sending WhatsApp message to {to_number} via Whapi...")
        client = _get_whapi_client()
        payload = {
            "to": f"{to_number}@s.whatsapp.net",
            "body": body,
            "typing_time": 0,
            "view_once": False,
        }
        resp = client.post(f"{WHAPI_BASE_URL}/messages/text", json=payload)
        resp.raise_for_status()
        data = resp.json()
        message_id = data.get("messages", [{}])[0].get("id", "unknown")
        logger.info(f"Message sent successfully. Whapi ID: {message_id}")
        return message_id
    except Exception as e:
        logger.error(f"Failed to send WhatsApp message to {to_number}: {e}")
        return "error_whapi"


if __name__ == "__main__":
    # Test message to your own sandbox verified number
    # Requires WHAPI_TOKEN to be set in environment.
    mid = send_whatsapp_message("+1234567890", "Hello from roofing bot – test message.")
    print("Message sent, Whapi ID:", mid)
    _close_whapi_client()


import threading
import time as time_module


_outbound_worker_started = False
_outbound_worker_lock = threading.Lock()


def start_outbound_worker(poll_interval: float = 2.0) -> None:
    """Start a background daemon thread that drains the outbound message queue."""
    global _outbound_worker_started
    with _outbound_worker_lock:
        if _outbound_worker_started:
            return
        _outbound_worker_started = True

    # Lazy import to avoid circular dependency at module level
    def _drain() -> None:
        from state_store import get_pending_messages, mark_message_sent, mark_message_failed
        logger.info("Outbound message drain worker started")
        while True:
            try:
                pending = get_pending_messages(limit=10)
                for msg in pending:
                    if msg["retry_count"] >= 5:
                        mark_message_failed(msg["id"], "Max retries exceeded")
                        logger.error(f"Message {msg['id']} abandoned after 5 retries")
                        continue
                    result = send_whatsapp_message(msg["user_number"], msg["body"])
                    if result.startswith("error_"):
                        mark_message_failed(msg["id"], result)
                    else:
                        mark_message_sent(msg["id"])
            except Exception as e:
                logger.error(f"Outbound drain worker error: {e}")
            time_module.sleep(poll_interval)

    t = threading.Thread(target=_drain, daemon=True)
    t.start()
    logger.info("Outbound drain worker thread started")
