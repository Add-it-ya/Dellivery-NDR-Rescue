"""Settings. They come from environment variables, or from .env on your own computer."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


DEMO_PASSWORD = "rescue-2026"  # not a secret. While it is in use, the login page shows it


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///local.db"  # the server sets this to the address of its Postgres

    # There are two sandboxes, each with its own keys and parcels. The pilot pack names the first one, and our
    # own key is from there. The brief, as we read it on 26 December 2026, names the second one.
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_second_url: str = "https://em6eedf3kv.ap-south-1.awsapprunner.com"

    # SecretStr prints as ****, so these cannot leak into a log
    tms_api_key: SecretStr = SecretStr("")
    sarvam_api_key: SecretStr = SecretStr("")
    groq_api_key: SecretStr = SecretStr("")

    # The two test endpoints for the jury. A tester's TMS key is stored encrypted with secret_key.
    eval_enabled: bool = False
    secret_key: SecretStr = SecretStr("")

    # The phone call. Bolna shows voice_key when it asks our agent what to say. If one of these three is missing, there
    # are no calls. To call phones, Bolna also needs our own number there and the agent that says the code.
    voice_key: SecretStr = SecretStr("")
    bolna_api_key: SecretStr = SecretStr("")
    bolna_agent: str = ""
    bolna_code_agent: str = ""
    bolna_number: str = ""

    # The demo login of the console. It is in the README, so it protects sandbox data only.
    console_user: str = "desk"
    console_password: SecretStr = SecretStr(DEMO_PASSWORD)

    @property
    def tms_urls(self) -> list[str]:
        return [url for url in (self.tms_base_url, self.tms_second_url) if url]


settings = Settings()
