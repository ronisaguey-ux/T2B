import os
import logging
from dataclasses import dataclass
from dotenv import load_dotenv

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("config")

load_dotenv()

@dataclass(frozen=True)
class APIKeys:
    """Immutable, validated API key bundle. Only keys you currently own are required."""
    openrouter: str
    stripe: str
    apollo: str
    calendly_base_url: str
    findymail: str
    whapi_token: str = ""
    whapi_channel_id: str = ""

    @classmethod
    def from_env(cls) -> "APIKeys":
        required = {
            "OPENROUTER_API_KEY": "openrouter",
            "STRIPE_SECRET_KEY": "stripe",
            "APOLLO_API_KEY": "apollo",
            "CALENDLY_BASE_URL": "calendly_base_url",
            "FINDYMAIL_API_KEY": "findymail",
        }
        optional = {
            "WHAPI_TOKEN": "whapi_token",
            "WHAPI_CHANNEL_ID": "whapi_channel_id",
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
        for env_var, attr in optional.items():
            values[attr] = os.getenv(env_var, "")
        # Lightweight format validation
        sk = values.get("stripe", "")
        if sk and not sk.startswith(("sk_live_", "sk_test_")):
            logger.warning("STRIPE_SECRET_KEY has unexpected format")
        ork = values.get("openrouter", "")
        if ork and not ork.startswith("sk-or-"):
            logger.warning("OPENROUTER_API_KEY has unexpected format")
        return cls(**values)

KEYS = APIKeys.from_env()
logger.info("\u2705 Configuration validated and loaded successfully.")
