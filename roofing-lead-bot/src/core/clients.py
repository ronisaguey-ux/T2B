import asyncio
import logging
import httpx
from typing import Optional
from config import settings

logger = logging.getLogger('clients')

_shared_async_client: Optional[httpx.AsyncClient] = None
_client_lock = asyncio.Lock()

async def get_http_client() -> httpx.AsyncClient:
    """Shared httpx.AsyncClient lazy singleton."""
    global _shared_async_client
    if _shared_async_client is None or _shared_async_client.is_closed:
        async with _client_lock:
            if _shared_async_client is None or _shared_async_client.is_closed:
                _shared_async_client = httpx.AsyncClient(
                    timeout=httpx.Timeout(30.0),
                    limits=httpx.Limits(max_connections=100, max_keepalive_connections=20)
                )
    return _shared_async_client

async def close_http_client() -> None:
    """Close the shared httpx.AsyncClient on shutdown."""
    global _shared_async_client
    if _shared_async_client is not None and not _shared_async_client.is_closed:
        await _shared_async_client.aclose()
        _shared_async_client = None

def run_async(coro):
    """Documented sync bridge for Flask callers running async routines."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        # In a running loop, create a task in a separate thread if needed
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    else:
        return asyncio.run(coro)

def get_apollo_headers():
    if not settings.apollo_api_key:
        raise ValueError('Apollo Key Missing')
    return {'Cache-Control': 'no-cache', 'X-Api-Key': settings.apollo_api_key}

def get_openrouter_headers():
    return {
        'Authorization': f'Bearer {settings.openrouter_api_key}',
        'HTTP-Referer': 'https://t2b-engine.local'
    }
