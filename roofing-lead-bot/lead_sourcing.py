import logging
import re
import csv
import codecs
from typing import List, Dict
from pydantic import ValidationError
from validator import LeadSchema

logger = logging.getLogger("lead_sourcing")

# Regex-based CSV injection detection: matches formula characters after optional whitespace
_CSV_INJECTION_RE = re.compile(r'^\s*[=+\-@\uFF1D]')


def sanitize_lead(lead: dict) -> dict:
    """Converts None entries to safe defaults and sanitizes injection attacks."""
    sanitized = {}
    for k, v in lead.items():
        if v is None:
            # Use "Unknown" for name fields so LeadSchema validation passes
            if k in ('first_name', 'last_name', 'company', 'company_domain'):
                sanitized[k] = "Unknown"
            else:
                sanitized[k] = ""
        elif isinstance(v, str):
            v_stripped = v.strip()
            # CSV injection prevention: regex matches formula chars after optional whitespace
            if _CSV_INJECTION_RE.match(v_stripped):
                v_stripped = "'" + v_stripped
            sanitized[k] = v_stripped[:500]  # Length cap to prevent field overflow
        else:
            sanitized[k] = v
    return sanitized


def read_csv_with_bom_handling(filepath: str) -> List[Dict]:
    """Read a CSV file handling BOM and encoding issues. Returns list of dicts."""
    leads = []
    try:
        with codecs.open(filepath, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                leads.append(dict(row))
        logger.info(f"Read {len(leads)} leads from {filepath}")
    except Exception as e:
        logger.error(f"Failed to read CSV {filepath}: {e}")
    return leads


def deduplicate_leads(leads: List[Dict]) -> List[Dict]:
    """Remove duplicate leads by company_domain + phone_number."""
    seen = set()
    unique = []
    for lead in leads:
        key = (lead.get('company_domain', ''), lead.get('phone_number', ''))
        if key not in seen:
            seen.add(key)
            unique.append(lead)
    return unique


def validate_leads(leads: List[Dict]) -> List[Dict]:
    """Validate leads against LeadSchema; drop invalid records with logging."""
    validated = []
    for lead in leads:
        try:
            model = LeadSchema(**lead)
            validated.append(model.model_dump())
        except ValidationError as e:
            logger.warning(f"Lead validation failed: {e.errors()}")
    return validated


def scrape_apollo_leads(search_criteria: Dict) -> List[Dict]:
    """
    Placeholder: returns mock roofing companies in Miami, including adversarial cases.
    """
    logger.info("Scraping mock leads from Apollo...")
    mock_leads = [
        {
            "first_name": "Carlos", "last_name": "Mendez",
            "company": "Miami Roof Pros", "company_domain": "miamiroofpros.com",
            "title": "Owner", "phone_number": "+13051234567",
            "email": ""
        },
        {
            "first_name": "Linda", "last_name": "Thompson",
            "company": "Sunshine Roofing", "company_domain": "sunshineroofingfl.com",
            "title": "Manager", "phone_number": "+17865432109",
            "email": ""
        },
        {
            "first_name": "Jake", "last_name": "Williams",
            "company": "Best Value Roofers", "company_domain": "bestvalueroofers.com",
            "title": "CEO", "phone_number": "+13059876543",
            "email": ""
        },
        # Adversarial and edge cases
        {
            "first_name": None, "last_name": "NullEntry",
            "company": "=1+2", "company_domain": "exploit.com",
            "title": "Owner", "phone_number": "+18005550199",
            "email": ""
        },
        {
            "first_name": "Test<script>alert(1)</script>",
            "last_name": "Hack",
            "company": "<img src=x onerror=alert(1)>",
            "company_domain": "test.com\"; DROP TABLE leads; --",
            "title": "CEO", "phone_number": "+13050000000",
            "email": ""
        }
    ]
    raw = [sanitize_lead(lead) for lead in mock_leads]
    deduped = deduplicate_leads(raw)
    return validate_leads(deduped)

if __name__ == "__main__":
    leads = scrape_apollo_leads({})
    logger.info(f"Fetched {len(leads)} leads.")
    print(f"Fetched {len(leads)} leads.")
