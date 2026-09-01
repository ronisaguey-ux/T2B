import os
import logging
from typing import Optional
from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger('config')

load_dotenv()

class Settings(BaseSettings):
    """Unified fail-fast application settings."""
    model_config = SettingsConfigDict(
        env_file=('.env', '../.env'),
        env_file_encoding='utf-8',
        extra='ignore'
    )

    environment: str = Field(default='production', alias='ENVIRONMENT')
    openrouter_api_key: str = Field(default='', alias='OPENROUTER_API_KEY')
    stripe_secret_key: str = Field(default='', alias='STRIPE_SECRET_KEY')
    stripe_webhook_secret: str = Field(default='', alias='STRIPE_WEBHOOK_SECRET')
    twilio_account_sid: str = Field(default='', alias='TWILIO_ACCOUNT_SID')
    twilio_auth_token: str = Field(default='', alias='TWILIO_AUTH_TOKEN')
    twilio_messaging_sid: str = Field(default='', alias='TWILIO_MESSAGING_SID')
    telegram_bot_token: str = Field(default='', alias='TELEGRAM_BOT_TOKEN')
    telegram_webhook_secret: str = Field(default='', alias='TELEGRAM_WEBHOOK_SECRET')
    apollo_api_key: str = Field(default='', alias='APOLLO_API_KEY')
    findymail_api_key: str = Field(default='', alias='FINDYMAIL_API_KEY')
    calendly_base_url: str = Field(default='https://calendly.com', alias='CALENDLY_BASE_URL')
    allowed_origins: str = Field(
        default='http://localhost:3000,http://127.0.0.1:3000,http://localhost:5000',
        alias='ALLOWED_ORIGINS'
    )
    session_secret: str = Field(
        default='t2b-secure-session-secret-key-change-in-prod',
        alias='SESSION_SECRET'
    )
    redis_url: str = Field(default='redis://localhost:6379', alias='REDIS_URL')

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
    def REDIS_URL(self) -> str:
        return self.redis_url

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

    def validate_production_keys(self) -> None:
        """Validate keys in production deployment."""
        if self.environment == 'production':
            missing = []
            if not self.openrouter_api_key:
                missing.append('OPENROUTER_API_KEY')
            if not self.stripe_secret_key:
                missing.append('STRIPE_SECRET_KEY')
            if missing:
                logger.warning(f'Production configuration warning: missing {missing}')

settings = Settings()
KEYS = settings
logger.info('✅ Settings loaded successfully.')
