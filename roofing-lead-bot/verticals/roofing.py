"""Roofing vertical configuration."""

from typing import Dict
from .base import VerticalConfig


class RoofingConfig(VerticalConfig):
    vertical_name = "roofing"
    industry_category = "home_services"
    default_price_tiers = {"budget": 10, "standard": 30, "premium": 80}
    default_location = "Miami, Florida"

    def validate_lead(self, lead: Dict) -> bool:
        company = lead.get("company", "").lower()
        keywords = ["roof", "roofing", "gutter", "shingle", "tile", "flat roof"]
        return any(kw in company for kw in keywords)

    def extract_key_fields(self, lead: Dict) -> Dict:
        return {
            "company": lead.get("company"),
            "phone": lead.get("phone_number"),
            "domain": lead.get("company_domain"),
            "roof_type": lead.get("roof_type", "unknown"),
        }

    def get_filter_prompt(self) -> str:
        return (
            "Must be a roofing company operating in the United States. "
            "Must have an active website and valid phone number. "
            "Companies offering roof repair, replacement, installation, "
            "gutter services, or shingle work qualify. "
            "Exclude: solar-only companies, general contractors without roofing specialty."
        )

    def score_lead(self, lead: Dict, engagement_data: Dict | None = None) -> float:
        engagement_data = engagement_data or {}
        score = 0.5
        if lead.get("website"):
            score += 0.2
        if engagement_data.get("whatsapp_opened"):
            score += 0.15
        if engagement_data.get("clicked_calendar"):
            score += 0.15
        return min(score, 1.0)
