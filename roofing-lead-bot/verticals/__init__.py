"""Multi-vertical plugin system for LeadBot."""

from .base import VerticalConfig
from .roofing import RoofingConfig
from .solar import SolarConfig
from .hvac import HVACConfig

VERTICALS = {
    "roofing": RoofingConfig(),
    "solar": SolarConfig(),
    "hvac": HVACConfig(),
}

def get_vertical(vertical_name: str) -> VerticalConfig:
    """Return the VerticalConfig instance for the given vertical name."""
    if vertical_name not in VERTICALS:
        raise ValueError(f"Unknown vertical: {vertical_name}. Available: {list(VERTICALS.keys())}")
    return VERTICALS[vertical_name]

__all__ = ["VERTICALS", "get_vertical", "VerticalConfig"]
