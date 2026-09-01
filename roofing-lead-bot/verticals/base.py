"""Abstract base class for vertical-specific behavior."""

from abc import ABC, abstractmethod
from typing import List, Dict


class VerticalConfig(ABC):
    """Base class for vertical-specific lead generation behavior.
    
    Each vertical (roofing, solar, HVAC, etc.) implements this interface
    to provide vertical-specific filtering criteria, lead validation,
    quality scoring, and key field extraction.
    """

    vertical_name: str = "base"
    industry_category: str = "home_services"
    default_price_tiers: Dict[str, int] = {"budget": 10, "standard": 30, "premium": 80}
    default_location: str = "Miami, Florida"

    @abstractmethod
    def validate_lead(self, lead: Dict) -> bool:
        """Check if lead fits this vertical. Returns True if valid."""
        ...

    @abstractmethod
    def extract_key_fields(self, lead: Dict) -> Dict:
        """Pull out vertical-specific fields (e.g., roof_type, panel_count)."""
        ...

    @abstractmethod
    def get_filter_prompt(self) -> str:
        """Return the LLM filtering criteria for this vertical."""
        ...

    def score_lead(self, lead: Dict, engagement_data: Dict | None = None) -> float:
        """0.0-1.0 quality score based on vertical heuristics.
        
        Default implementation provides a baseline score. Override for
        vertical-specific scoring logic.
        """
        engagement_data = engagement_data or {}
        score = 0.5
        if lead.get("website"):
            score += 0.1
        if lead.get("email"):
            score += 0.1
        if engagement_data.get("whatsapp_opened"):
            score += 0.15
        if engagement_data.get("clicked_calendar"):
            score += 0.15
        return min(score, 1.0)
