"""Settings. They come from environment variables, or from .env on your own computer."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


DEMO_PASSWORD = "rescue-2026"  # not a secret. While it is in use, the login page shows it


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

    # The demo login of the console. It is in the README, so it protects sandbox data only.
    console_user: str = "desk"
    console_password: SecretStr = SecretStr(DEMO_PASSWORD)


settings = Settings()
