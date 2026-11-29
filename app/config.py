from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    bot_token: str = ""
    base_url: str = "https://panel-aidvpn.ru"
    bot_username: str = "aidvpn_bot"
    admin_ids: str = ""
    webhook_secret: str = "local-development-secret"
    webhook_path: str = "/telegram/webhook"
    remnawave_base_url: str = ""
    remnawave_api_token: str = ""
    remnawave_squad_uuids: str = ""
    remnawave_caddy_token: str = ""
    database_url: str = "sqlite+aiosqlite:///./data/aidvpn.db"
    timezone: str = "Europe/Moscow"
    support_username: str = "your_support_username"
    app_name: str = "AID VPN"
    public_trial_days: int = 0
    dev_mode: bool = False

    @field_validator("base_url", "remnawave_base_url")
    @classmethod
    def strip_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @field_validator("webhook_path")
    @classmethod
    def normalize_path(cls, value: str) -> str:
        return "/" + value.strip("/")

    @property
    def admins(self) -> set[int]:
        return {int(x.strip()) for x in self.admin_ids.split(",") if x.strip().isdigit()}

    @property
    def squads(self) -> list[str]:
        return [x.strip() for x in self.remnawave_squad_uuids.split(",") if x.strip()]

    @property
    def is_configured(self) -> bool:
        return bool(self.bot_token and self.remnawave_base_url and self.remnawave_api_token)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.database_url.startswith("sqlite"):
        Path("data").mkdir(exist_ok=True)
    return settings


settings = get_settings()
