"""Abstract base class for vertical-specific behavior."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Dict, Optional


@dataclass(frozen=True)
class VerticalEstimateParams:
    unit_name: str
    rate_per_unit: float
    typical_units: float


class VerticalConfig(ABC):
    """Base class for vertical-specific lead generation behavior.
    
    Each vertical (roofing, solar, HVAC, etc.) implements this interface
    to provide vertical-specific filtering criteria, lead validation,
    quality scoring, estimation metrics, and key field extraction.
    """

    vertical_name: str = "base"
    industry_category: str = "home_services"
    default_price_tiers: Dict[str, int] = {"budget": 10, "standard": 30, "premium": 80}
    default_location: str = "US"
    estimate_params: VerticalEstimateParams = VerticalEstimateParams("unit", 100.0, 1.0)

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

    def estimate_cost(self, units: Optional[float] = None) -> float:
        """Calculate estimated job cost based on units."""
        u = units if units is not None else self.estimate_params.typical_units
        return u * self.estimate_params.rate_per_unit

    def score_lead(self, lead: Dict, engagement_data: Dict | None = None) -> float:
        """0.0-1.0 quality score based on vertical heuristics."""
        engagement_data = engagement_data or {}
        score = 0.5
        if lead.get("website"):
            score += 0.1
        if lead.get("email"):
            score += 0.1
        if engagement_data.get("lead_opened"):
            score += 0.15
        if engagement_data.get("booking_clicked"):
            score += 0.15
        return min(score, 1.0)


# Lazy-load registry to prevent circular imports
from .roofing import RoofingConfig
from .solar import SolarConfig
from .hvac import HVACConfig

VERTICAL_REGISTRY: Dict[str, VerticalConfig] = {
    "roofing": RoofingConfig(),
    "solar": SolarConfig(),
    "hvac": HVACConfig(),
}
