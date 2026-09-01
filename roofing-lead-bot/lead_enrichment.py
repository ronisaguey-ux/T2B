import csv
import requests
import asyncio
import logging
import codecs
from typing import List, Dict
import httpx
from config import KEYS
from concurrent.futures import ThreadPoolExecutor, as_completed
from error_handler import retry_with_backoff
from monitor import timed

logger = logging.getLogger("lead_enrichment")


def _is_transient_http_error(exc: Exception) -> bool:
    """Return True if the exception represents a retryable HTTP status."""
    status = None
    if isinstance(exc, requests.exceptions.HTTPError) and exc.response is not None:
        status = exc.response.status_code
    return status in (429, 502, 503, 504)


@retry_with_backoff(max_retries=3, base_delay=2.0, backoff_factor=3.0)
def _enrich_single(lead: Dict) -> Dict:
    if lead.get('email'):
        return lead
    try:
        logger.info(f"Enriching email for {lead.get('first_name')} ({lead.get('company_domain')})")
        resp = requests.get(
            'https://api.findymail.com/v1/search',
            params={
                'domain': lead.get('company_domain', ''),
                'first_name': lead.get('first_name', ''),
                'last_name': lead.get('last_name', '')
            },
            headers={'Authorization': f'Bearer {KEYS.findymail}'},
            timeout=10
        )
        # Force retry on transient HTTP statuses
        if resp.status_code in (429, 502, 503, 504):
            resp.raise_for_status()
        resp.raise_for_status()
        data = resp.json()
        email = data.get('email', '')
        lead['email'] = email
        lead['enrichment_status'] = 'found' if email else 'not_found'
    except requests.exceptions.HTTPError as e:
        if _is_transient_http_error(e):
            raise ConnectionError(f"Transient HTTP error: {e}") from e
        logger.error(f"Non-retryable Findymail error for {lead.get('first_name')}: {e}")
        lead['email'] = ''
        lead['enrichment_status'] = 'error'
    except Exception as e:
        logger.error(f"Findymail error for {lead.get('first_name')}: {e}")
        lead['email'] = ''
        lead['enrichment_status'] = 'error'
    return lead


@timed
def enrich_emails(leads: List[Dict], max_workers: int = 5) -> List[Dict]:
    if not leads:
        return leads
    enriched = [None] * len(leads)
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_enrich_single, lead): i for i, lead in enumerate(leads)}
        for future in as_completed(futures):
            idx = futures[future]
            try:
                enriched[idx] = future.result()
            except Exception as e:
                logger.error(f"Thread worker failed at index {idx}: {e}")
                enriched[idx] = leads[idx]
    return enriched


# Shared async client for enrichment — created once, reused across all calls
_enrich_client: httpx.AsyncClient | None = None
_enrich_client_lock: asyncio.Lock = asyncio.Lock()


async def _get_enrich_client() -> httpx.AsyncClient:
    """Return or create the shared httpx.AsyncClient for Findymail enrichment."""
    global _enrich_client
    if _enrich_client is None or _enrich_client.is_closed:
        async with _enrich_client_lock:
            if _enrich_client is None or _enrich_client.is_closed:
                _enrich_client = httpx.AsyncClient(
                    timeout=10.0,
                    headers={'Authorization': f'Bearer {KEYS.findymail}'},
                    limits=httpx.Limits(max_keepalive_connections=10, max_connections=30),
                )
    return _enrich_client


async def enrich_emails_async(leads: List[Dict], max_concurrency: int = 10) -> List[Dict]:
    """Async email enrichment with semaphore-based concurrency control and shared client."""
    if not leads:
        return leads

    sem = asyncio.Semaphore(max_concurrency)

    async def _enrich_one(lead: Dict) -> Dict:
        if lead.get('email'):
            return lead
        async with sem:
            try:
                client = await _get_enrich_client()
                resp = await client.get(
                    'https://api.findymail.com/v1/search',
                    params={
                        'domain': lead.get('company_domain', ''),
                        'first_name': lead.get('first_name', ''),
                        'last_name': lead.get('last_name', '')
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                email = data.get('email', '')
                lead['email'] = email
                lead['enrichment_status'] = 'found' if email else 'not_found'
            except Exception as e:
                logger.error(f"Enrichment error: {e}")
                lead['email'] = ''
                lead['enrichment_status'] = 'error'
            return lead

    tasks = [_enrich_one(lead) for lead in leads]
    return await asyncio.gather(*tasks)
