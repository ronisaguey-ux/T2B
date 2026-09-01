import os
import logging
from dotenv import load_dotenv
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger("api_control_center")

load_dotenv()

@dataclass(frozen=True)
class APIControlCenter:
    """Centralized API configuration with fail-fast validation.
    Only keys you currently own are required. Whapi and Redis are optional."""

    APOLLO: str
    CALENDLY_BASE_URL: str
    FINDYMAIL: str
    STRIPE: str
    OPENROUTER: str
    WHAPI: Optional[str] = None
    REDIS_URL: str = "redis://localhost:6379"

    @classmethod
    def from_env(cls) -> "APIControlCenter":
        required = {
            "APOLLO_API_KEY": "APOLLO",
            "CALENDLY_BASE_URL": "CALENDLY_BASE_URL",
            "FINDYMAIL_API_KEY": "FINDYMAIL",
            "STRIPE_SECRET_KEY": "STRIPE",
            "OPENROUTER_API_KEY": "OPENROUTER",
        }
        values = {}
        missing = []
        for env_var, attr in required.items():
            val = os.getenv(env_var)
            if not val:
                missing.append(env_var)
            else:
                values[attr] = val
        if missing:
            raise EnvironmentError(
                f"\U0001f534 STARTUP FAILURE: Missing required environment variables: {', '.join(missing)}"
            )
        # Optional keys
        values["WHAPI"] = os.getenv("WHAPI_API_KEY")
        values["REDIS_URL"] = os.getenv("REDIS_URL", "redis://localhost:6379")
        return cls(**values)


# Singleton instance — fails fast if keys are missing
API_CONFIG = APIControlCenter.from_env()
logger.info("\u2705 APIControlCenter validated and loaded successfully.")
