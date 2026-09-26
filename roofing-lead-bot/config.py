import os
import logging
from typing import Optional, List
from dotenv import load_dotenv
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("config")

load_dotenv()

REQUIRED_PROD_KEYS = [
    ("deepseek_api_key", "DEEPSEEK_API_KEY"),
    ("stripe_secret_key", "STRIPE_SECRET_KEY"),
    ("stripe_webhook_secret", "STRIPE_WEBHOOK_SECRET"),
    ("twilio_account_sid", "TWILIO_ACCOUNT_SID"),
    ("twilio_auth_token", "TWILIO_AUTH_TOKEN"),
    ("twilio_messaging_sid", "TWILIO_MESSAGING_SID"),
    ("telegram_bot_token", "TELEGRAM_BOT_TOKEN"),
    ("telegram_webhook_secret", "TELEGRAM_WEBHOOK_SECRET"),
    ("session_secret", "SESSION_SECRET"),
    ("csrf_secret", "CSRF_SECRET"),
    ("allowed_origins", "ALLOWED_ORIGINS"),
]


class Settings(BaseSettings):
    """Unified fail-fast application settings."""
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

    environment: str = Field(default="production", alias="ENVIRONMENT")
    deepseek_api_key: str = Field(default="", alias="DEEPSEEK_API_KEY")
    openrouter_api_key: str = Field(default="", alias="OPENROUTER_API_KEY")
    stripe_secret_key: str = Field(default="", alias="STRIPE_SECRET_KEY")
    stripe_webhook_secret: str = Field(default="", alias="STRIPE_WEBHOOK_SECRET")
    twilio_account_sid: str = Field(default="", alias="TWILIO_ACCOUNT_SID")
    twilio_auth_token: str = Field(default="", alias="TWILIO_AUTH_TOKEN")
    twilio_messaging_sid: str = Field(default="", alias="TWILIO_MESSAGING_SID")
    telegram_bot_token: str = Field(default="", alias="TELEGRAM_BOT_TOKEN")
    telegram_webhook_secret: str = Field(default="", alias="TELEGRAM_WEBHOOK_SECRET")
    session_secret: str = Field(default="", alias="SESSION_SECRET")
    csrf_secret: str = Field(default="", alias="CSRF_SECRET")
    allowed_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000,http://localhost:5000",
        alias="ALLOWED_ORIGINS"
    )
    apollo_api_key: str = Field(default="", alias="APOLLO_API_KEY")
    findymail_api_key: str = Field(default="", alias="FINDYMAIL_API_KEY")
    calendly_base_url: str = Field(default="https://calendly.com", alias="CALENDLY_BASE_URL")
    referral_max_discount_pct: float = Field(default=45.0, alias="REFERRAL_MAX_DISCOUNT_PCT")
    credits_per_payment: int = Field(default=5, alias="CREDITS_PER_PAYMENT")
    t2b_otp_from: str = Field(default="+15005550006", alias="T2B_OTP_FROM")
    t2b_sms_from: str = Field(default="+15005550001", alias="T2B_SMS_FROM")
    t2b_model: str = Field(default="deepseek-flash", alias="T2B_MODEL")
    t2b_gemini_model: str = Field(default="gemini-3.1-flash-lite", alias="T2B_GEMINI_MODEL")
    t2b_router_keys: str = Field(default="", alias="T2B_ROUTER_KEYS")
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    # SQLite durability/perf tuning (applied in state_store._get_conn at connection init)
    # sqlite_sync_mode: "full" (fsync per commit, safest), "normal" (WAL default), "off" (fastest, risky)
    sqlite_sync_mode: str = Field(default="normal", alias="T2B_SQLITE_SYNC")
    subscription_cache_ttl_seconds: int = Field(default=3600, alias="T2B_SUBSCRIPTION_CACHE_TTL")
    processed_events_retention_days: int = Field(default=30, alias="T2B_PROCESSED_EVENTS_RETENTION_DAYS")
    wal_autocheckpoint_pages: int = Field(default=4000, alias="T2B_WAL_AUTOCHECKPOINT_PAGES")
    wal_max_frames: int = Field(default=20000, alias="T2B_WAL_MAX_FRAMES")

    @model_validator(mode="after")
    def validate_production_keys(self) -> "Settings":
        """Strict fail-fast validation: raise RuntimeError if production keys are missing or insecure."""
        base_dir = os.path.dirname(os.path.abspath(__file__))
        local_env = os.path.join(base_dir, ".env")
        parent_env = os.path.join(os.path.dirname(base_dir), ".env")
        if (os.path.exists(local_env) and os.path.exists(parent_env)) or (
            os.path.exists(".env") and os.path.exists("../.env") and os.path.abspath(".env") != os.path.abspath("../.env")
        ):
            logger.warning(
                "Both local .env and parent ../.env exist. "
                "Local roofing-lead-bot/.env won and takes precedence over ../.env."
            )

        if self.environment.lower() == "production":
            missing = []
            for attr, env_name in REQUIRED_PROD_KEYS:
                val = getattr(self, attr, None)
                if not val or not str(val).strip():
                    missing.append(env_name)
                elif attr in ("session_secret", "csrf_secret") and str(val).startswith("dev-"):
                    missing.append(f"{env_name} (insecure 'dev-' prefix not allowed in production)")
            if missing:
                raise RuntimeError(f"missing token configuration: {', '.join(missing)}")
        else:
            logger.warning("Running in development/test environment with relaxed secret enforcement")
        return self

    # Compatibility properties for legacy callers
    @property
    def openrouter(self) -> str:
        return self.openrouter_api_key

    @property
    def stripe(self) -> str:
        return self.stripe_secret_key

    @property
    def apollo(self) -> str:
        return self.apollo_api_key

    @property
    def findymail(self) -> str:
        return self.findymail_api_key

    @property
    def OPENROUTER(self) -> str:
        return self.openrouter_api_key

    @property
    def STRIPE(self) -> str:
        return self.stripe_secret_key

    @property
    def APOLLO(self) -> str:
        return self.apollo_api_key

    @property
    def FINDYMAIL(self) -> str:
        return self.findymail_api_key


settings = Settings()
KEYS = settings
logger.info("✅ Settings loaded successfully.")
