"""Settings. They come from environment variables, or from .env on your own computer."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///local.db"  # the server sets this to the address of its Postgres
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"

    # SecretStr prints as ****, so these cannot leak into a log
    tms_api_key: SecretStr = SecretStr("")
    sarvam_api_key: SecretStr = SecretStr("")
    groq_api_key: SecretStr = SecretStr("")

    # The two test endpoints for the jury. A tester's TMS key is stored encrypted with secret_key.
    eval_enabled: bool = False
    secret_key: SecretStr = SecretStr("")


settings = Settings()
