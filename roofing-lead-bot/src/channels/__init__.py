from typing import Optional
from src.channels.adapter import ChannelAdapter, get_outbound_limiter
from src.channels.telegram import TelegramAdapter, make_invite_link
from src.channels.sms import SmsAdapter, send_sms_message

_adapters = {}

def get_channel(channel: str) -> ChannelAdapter:
    """Factory to retrieve singleton channel adapter for sms or telegram."""
    ch = (channel or 'telegram').lower()
    if ch not in _adapters:
        if ch in ('sms', 'twilio'):
            _adapters[ch] = SmsAdapter()
        elif ch in ('telegram', 'tg'):
            _adapters[ch] = TelegramAdapter()
        else:
            raise ValueError(f'Unsupported messaging channel: {channel}')
    return _adapters[ch]

__all__ = [
    'get_channel',
    'make_invite_link',
    'ChannelAdapter',
    'TelegramAdapter',
    'SmsAdapter',
    'send_sms_message',
    'get_outbound_limiter',
]
