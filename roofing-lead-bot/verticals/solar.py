"""Solar installation vertical configuration."""

from typing import Dict
from .base import VerticalConfig


class SolarConfig(VerticalConfig):
    vertical_name = "solar"
    industry_category = "home_services"
    default_price_tiers = {"budget": 10, "standard": 30, "premium": 80}
    default_location = "California"

    def validate_lead(self, lead: Dict) -> bool:
        company = lead.get("company", "").lower()
        keywords = ["solar", "photovoltaic", "pv", "renewable", "sunpower", "sunrun"]
        return any(kw in company for kw in keywords)

    def extract_key_fields(self, lead: Dict) -> Dict:
        return {
            "company": lead.get("company"),
            "phone": lead.get("phone_number"),
            "domain": lead.get("company_domain"),
            "panel_type": lead.get("panel_type", "unknown"),
        }

    def get_filter_prompt(self) -> str:
        return (
            "Must be a solar installation company in the United States. "
            "Must have active licensing and a valid website. "
            "Companies offering residential or commercial solar panel installation, "
            "solar battery storage, or solar maintenance qualify. "
            "Exclude: solar panel manufacturers only (not installers), "
            "companies without installation services."
        )
