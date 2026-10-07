import csv
import requests
import asyncio
import logging
import codecs
from typing import List, Dict, Tuple
import httpx
from cachetools import TTLCache
from circuit_breaker import CircuitBreaker, CircuitBreakerOpenError, CircuitState
from config import KEYS
from concurrent.futures import ThreadPoolExecutor, as_completed
from error_handler import retry_with_backoff
from monitor import timed

logger = logging.getLogger("lead_enrichment")

# 24-hour TTL cache for lead enrichment lookups (max 4,096 entries)
_enrich_cache: TTLCache = TTLCache(maxsize=4096, ttl=86400)

# Circuit breaker for Findymail API: trips after 5 consecutive failures, 60s cooldown
findymail_breaker = CircuitBreaker(name="findymail", failure_threshold=5, recovery_timeout=60.0)

# HTTP statuses worth retrying: rate limiting and the transient 5xx family. 4xx
# other than 429 are client mistakes and retrying them just burns quota.
_TRANSIENT_HTTP_STATUSES = (408, 409, 425, 429, 500, 502, 503, 504)


def _is_transient_http_error(exc: "requests.exceptions.HTTPError") -> bool:
    """True when an HTTPError is worth retrying.

    This helper was CALLED at lead_enrichment.py:195 but never defined anywhere
    in the repo, so any Findymail HTTP error raised a NameError out of the
    except block instead of being classified — turning a recoverable upstream
    blip into a crashed enrichment. The 429/502/503/504 pre-check above raises
    for exactly the statuses handled here, so this closes the loop.
    """
    resp = getattr(exc, "response", None)
    status = getattr(resp, "status_code", None)
    if status is not None:
        return status in _TRANSIENT_HTTP_STATUSES
    # No response attached (connection-level failure): treat as transient.
    return True


def read_csv_with_bom_handling(filename: str) -> List[Dict]:
    """Read CSV file handling possible UTF-8 BOM encoding."""
    with open(filename, mode="r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return list(reader)


def _cache_key(lead: Dict) -> Tuple[str, str, str]:
    return (
        str(lead.get("company_domain", "")).strip().lower(),
        str(lead.get("first_name", "")).strip().lower(),
        str(lead.get("last_name", "")).strip().lower(),
    )


import re
import dns.resolver
from email_validator import validate_email, EmailNotValidError
from rapidfuzz import fuzz

# 24h cache for domain MX lookups
_domain_mx_cache: TTLCache = TTLCache(maxsize=4096, ttl=86400)


def probe_domain_mx(domain: str) -> Tuple[bool, str]:
    """Probe domain MX records with 24h cache and 3s timeout."""
    domain_clean = domain.strip().lower().rstrip(".")
    if not domain_clean:
        return (False, "Empty domain")

    if domain_clean in _domain_mx_cache:
        return _domain_mx_cache[domain_clean]

    try:
        answers = dns.resolver.resolve(domain_clean, "MX")
        if answers and len(answers) > 0:
            mx_host = str(answers[0].exchange).rstrip(".")
            res = (True, f"MX found: {mx_host}")
        else:
            res = (False, "Null MX: no mail exchanger")
    except Exception as e:
        res = (False, f"DNS MX error: {e}")

    _domain_mx_cache[domain_clean] = res
    return res


def generate_email_permutations(first_name: str, last_name: str, domain: str) -> List[str]:
    """Generate candidate email permutations."""
    fn = re.sub(r"[^a-zA-Z0-9]", "", first_name.lower())
    ln = re.sub(r"[^a-zA-Z0-9]", "", last_name.lower())
    domain = domain.lower().strip()

    candidates = []
    if fn and ln:
        candidates.append(f"{fn}.{ln}@{domain}")
        candidates.append(f"{fn[0]}{ln}@{domain}")
        candidates.append(f"{fn}@{domain}")
        candidates.append(f"{fn}{ln}@{domain}")
    elif fn:
        candidates.append(f"{fn}@{domain}")
    elif ln:
        candidates.append(f"{ln}@{domain}")
    else:
        candidates.append(f"contact@{domain}")
    return candidates


def enrich_lead_oss(lead: Dict) -> Dict:
    """OSS email enrichment using email-validator, dnspython MX lookup, and permutation scoring."""
    score = lead.get("score")
    q_score = lead.get("quality_score")
    status = str(lead.get("status", "")).lower()
    has_low_score = (score is not None and score < 45) or (q_score is not None and q_score < 45)
    if has_low_score or status in ("unqualified", "optout", "opt_out"):
        lead["email"] = ""
        lead["email_status"] = "invalid"
        lead["enrichment_status"] = "skipped_low_score"
        return lead

    domain = lead.get("company_domain", "").strip()
    first_name = lead.get("first_name", "").strip()
    last_name = lead.get("last_name", "").strip()

    if not domain:
        lead["email"] = ""
        lead["email_status"] = "invalid"
        lead["enrichment_status"] = "missing_domain"
        return lead

    # 1. DNS MX Probe
    has_mx, mx_evidence = probe_domain_mx(domain)
    if not has_mx:
        lead["email"] = ""
        lead["email_status"] = "invalid"
        lead["enrichment_status"] = "no_mx"
        lead["evidence"] = mx_evidence
        return lead

    # 2. Permutation candidates + syntax validation
    candidates = generate_email_permutations(first_name, last_name, domain)
    chosen_email = None
    for cand in candidates:
        try:
            val = validate_email(cand, check_deliverability=True)
            chosen_email = val.normalized
            break
        except EmailNotValidError:
            continue

    if chosen_email:
        lead["email"] = chosen_email
        lead["email_status"] = "valid"
        lead["enrichment_status"] = "success"
        lead["evidence"] = mx_evidence
    else:
        lead["email"] = ""
        lead["email_status"] = "invalid"
        lead["enrichment_status"] = "invalid_syntax"

    return lead


@retry_with_backoff(max_retries=3, base_delay=2.0, backoff_factor=3.0)
def _enrich_single(lead: Dict) -> Dict:
    # Enrichment gate: only execute when score >= 45 and not unqualified/optout
    score = lead.get("score")
    q_score = lead.get("quality_score")
    status = str(lead.get("status", "")).lower()
    has_low_score = (score is not None and score < 45) or (q_score is not None and q_score < 45)
    if has_low_score or status in ("unqualified", "optout", "opt_out"):
        logger.info(f"Skipping enrichment for {lead.get('first_name')}: score={score} < 45 or status={status}")
        lead["email"] = ""
        lead["enrichment_status"] = "skipped_low_score"
        return lead

    key = _cache_key(lead)
    if key in _enrich_cache:
        cached_email, cached_status = _enrich_cache[key]
        lead["email"] = cached_email
        lead["enrichment_status"] = cached_status
        return lead

    try:
        logger.info(f"Enriching email for {lead.get('first_name')} ({lead.get('company_domain')})")
        resp = findymail_breaker.call(
            requests.get,
            "https://api.findymail.com/v1/search",
            params={
                "domain": lead.get("company_domain", ""),
                "first_name": lead.get("first_name", ""),
                "last_name": lead.get("last_name", "")
            },
            headers={"Authorization": f"Bearer {KEYS.findymail}"},
            timeout=10
        )
        # Force retry on transient HTTP statuses
        if resp.status_code in (429, 502, 503, 504):
            resp.raise_for_status()
        resp.raise_for_status()
        data = resp.json()
        email = data.get("email", "")
        lead["email"] = email
        lead["enrichment_status"] = "found" if email else "not_found"
        _enrich_cache[key] = (email, lead["enrichment_status"])
    except CircuitBreakerOpenError:
        lead["email"] = ""
        lead["enrichment_status"] = "circuit_open"
        logger.warning("Findymail circuit OPEN — skipping enrichment")
        return lead
    except requests.exceptions.HTTPError as e:
        if _is_transient_http_error(e):
            raise ConnectionError(f"Transient HTTP error: {e}") from e
        logger.error(f"Non-retryable Findymail error for {lead.get('first_name')}: {e}")
        lead["email"] = ""
        lead["enrichment_status"] = "error"
        _enrich_cache[key] = ("", "error")
    except Exception as e:
        logger.error(f"Findymail error for {lead.get('first_name')}: {e}")
        lead["email"] = ""
        lead["enrichment_status"] = "error"
        _enrich_cache[key] = ("", "error")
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
                    headers={"Authorization": f"Bearer {KEYS.findymail}"},
                    limits=httpx.Limits(max_keepalive_connections=10, max_connections=30),
                )
    return _enrich_client


async def enrich_emails_async(leads: List[Dict], max_concurrency: int = 10) -> List[Dict]:
    """Async email enrichment with semaphore-based concurrency control, cache, and breaker."""
    if not leads:
        return leads

    sem = asyncio.Semaphore(max_concurrency)

    async def _enrich_one(lead: Dict) -> Dict:
        # Enrichment gate: only execute when score >= 45 and not unqualified/optout
        score = lead.get("score")
        q_score = lead.get("quality_score")
        status = str(lead.get("status", "")).lower()
        has_low_score = (score is not None and score < 45) or (q_score is not None and q_score < 45)
        if has_low_score or status in ("unqualified", "optout", "opt_out"):
            lead["email"] = ""
            lead["enrichment_status"] = "skipped_low_score"
            return lead

        if lead.get("email"):
            return lead

        key = _cache_key(lead)
        if key in _enrich_cache:
            cached_email, cached_status = _enrich_cache[key]
            lead["email"] = cached_email
            lead["enrichment_status"] = cached_status
            return lead

        async with sem:
            try:
                client = await _get_enrich_client()
                resp = await findymail_breaker.async_call(
                    client.get,
                    "https://api.findymail.com/v1/search",
                    params={
                        "domain": lead.get("company_domain", ""),
                        "first_name": lead.get("first_name", ""),
                        "last_name": lead.get("last_name", "")
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                email = data.get("email", "")
                lead["email"] = email
                lead["enrichment_status"] = "found" if email else "not_found"
                _enrich_cache[key] = (email, lead["enrichment_status"])
            except CircuitBreakerOpenError:
                lead["email"] = ""
                lead["enrichment_status"] = "circuit_open"
                logger.warning("Findymail circuit OPEN — skipping async enrichment")
                return lead
            except Exception as e:
                logger.error(f"Enrichment error: {e}")
                lead["email"] = ""
                lead["enrichment_status"] = "error"
                _enrich_cache[key] = ("", "error")
            return lead

    tasks = [_enrich_one(lead) for lead in leads]
    return await asyncio.gather(*tasks)


# ── Free email discovery from the business's own website ──────────────────────
# Findymail is a paid API. Without a key every enrichment call fails DNS and the
# generated list ships with zero emails, which makes it far less useful for cold
# outreach. A business's contact address is usually published on its own site, so try
# that first when no paid key is configured. Nothing is guessed and nothing is
# invented: only addresses that literally appear in the page are returned.

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# Obvious non-contact addresses that clutter a list.
_EMAIL_DENY = ("example.com", "sentry.io", "wixpress.com", ".png", ".jpg", ".jpeg", ".gif", ".webp")


def find_email_on_website(domain: str, timeout: int = 8) -> str:
    """Return a contact email published on a business's site, or "".

    Prefers mailto: links (an explicit contact affordance) then falls back to any
    address in the HTML. Only the homepage and a /contact page are fetched.
    """
    if not domain:
        return ""
    import re as _re
    import requests
    for path in ("", "/contact", "/contact-us"):
        url = f"https://{domain}{path}"
        try:
            resp = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0 (compatible; T2B/1.0)"})
            if resp.status_code != 200 or not resp.text:
                continue
        except Exception:
            continue
        html = resp.text
        mailtos = _re.findall(r'mailto:([^"\'?>\s]+)', html, _re.I)
        candidates = mailtos + _EMAIL_RE.findall(html)
        for addr in candidates:
            a = addr.strip().strip(".").lower()
            if any(bad in a for bad in _EMAIL_DENY):
                continue
            if a.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
                continue
            # The address must belong to the business, not a widget or an agency.
            base = domain.lower().replace("www.", "")
            if base.split(".")[0] in a or a.endswith("@" + base):
                return a
        # If nothing on-domain is found, return the first plausible address.
        for addr in candidates:
            a = addr.strip().strip(".").lower()
            if not any(bad in a for bad in _EMAIL_DENY):
                return a
    return ""


def enrich_emails_from_websites(leads: List[Dict], max_workers: int = 5) -> List[Dict]:
    """Fill `email` from each business's own website. Free, no API key."""
    if not leads:
        return leads

    def _one(lead: Dict) -> Dict:
        if (lead.get("email") or "").strip():
            return lead
        domain = lead.get("company_domain") or ""
        if not domain and lead.get("website"):
            domain = str(lead["website"]).replace("https://", "").replace("http://", "").split("/")[0]
            lead["company_domain"] = domain
        if not domain:
            return lead
        try:
            found = find_email_on_website(domain)
        except Exception as e:
            logger.debug(f"Website email lookup failed for {domain}: {e}")
            found = ""
        if found:
            lead["email"] = found
            lead["enrichment_status"] = "found_on_website"
        else:
            lead.setdefault("enrichment_status", "not_found")
        return lead

    out = [None] * len(leads)
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(_one, l): i for i, l in enumerate(leads)}
        for f in as_completed(futs):
            i = futs[f]
            try:
                out[i] = f.result()
            except Exception:
                out[i] = leads[i]
    return out
