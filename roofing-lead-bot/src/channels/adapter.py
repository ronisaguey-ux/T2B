from abc import ABC, abstractmethod
import hmac
import logging
import os
import time
from typing import Dict, Any, Optional, Tuple
from rate_limiter import TokenBucketRateLimiter

logger = logging.getLogger('channels.adapter')

# Outbound rate limiters per tenant/channel
_outbound_limiters: Dict[str, TokenBucketRateLimiter] = {}
_outbound_lock = __import__('threading').Lock()

def get_outbound_limiter(tenant_id: str, channel: str) -> TokenBucketRateLimiter:
    key = f'{tenant_id}:{channel}'
    if key not in _outbound_limiters:
        with _outbound_lock:
            if key not in _outbound_limiters:
                if channel == 'telegram':
                    # Telegram: ~20 msg/sec global burst capacity
                    _outbound_limiters[key] = TokenBucketRateLimiter(capacity=20, fill_rate=20.0)
                else:
                    # SMS / Twilio: 1 msg/sec standard rate
                    _outbound_limiters[key] = TokenBucketRateLimiter(capacity=3, fill_rate=1.0)
    return _outbound_limiters[key]

class ChannelAdapter(ABC):
    """Abstract base class for messaging channel adapters (SMS, Telegram)."""

    @abstractmethod
    def send_text(self, recipient: str, text: str, tenant_id: str = 'default') -> Dict[str, Any]:
        """Send text message out to the channel recipient."""
        pass

    @abstractmethod
    def parse_inbound(self, payload: Any) -> Tuple[str, str, Dict[str, Any]]:
        """Parse incoming webhook payload into (channel_key, text, extra_data)."""
        pass

    @abstractmethod
    def verify_signature(self, *args, **kwargs) -> bool:
        """Verify webhook authentication signature."""
        pass

# Import concrete adapters so callers can import from adapter.py
from src.channels.telegram import TelegramAdapter
from src.channels.sms import SmsAdapter

__all__ = ['ChannelAdapter', 'TelegramAdapter', 'SmsAdapter', 'get_outbound_limiter']
