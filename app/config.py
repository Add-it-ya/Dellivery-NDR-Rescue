"""Settings. They come from environment variables, or from .env on your own computer."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///local.db"  # the server sets this to the address of its Postgres
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_api_key: SecretStr = SecretStr("")  # SecretStr prints as ****, so it cannot leak into a log


settings = Settings()
