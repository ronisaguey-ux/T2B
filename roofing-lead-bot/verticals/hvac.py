"""HVAC vertical configuration."""

from typing import Dict
from .base import VerticalConfig


class HVACConfig(VerticalConfig):
    vertical_name = "hvac"
    industry_category = "home_services"
    default_price_tiers = {"budget": 10, "standard": 30, "premium": 80}
    default_location = "Texas"

    def validate_lead(self, lead: Dict) -> bool:
        company = lead.get("company", "").lower()
        keywords = ["hvac", "heating", "air conditioning", "ac repair", "furnace", "ventilation", "cooling"]
        return any(kw in company for kw in keywords)

    def extract_key_fields(self, lead: Dict) -> Dict:
        return {
            "company": lead.get("company"),
            "phone": lead.get("phone_number"),
            "domain": lead.get("company_domain"),
            "service_type": lead.get("service_type", "unknown"),
        }

    def get_filter_prompt(self) -> str:
        return (
            "Must be an HVAC company in the United States. "
            "Must offer heating, ventilation, and/or air conditioning services. "
            "Companies offering AC repair, furnace installation, duct cleaning, "
            "or HVAC maintenance qualify. Must have valid phone and website."
        )
