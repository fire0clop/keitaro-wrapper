from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    keitaro_url: str = "https://keitaro-for-tests.etolegko.com/admin_api/v1"
    keitaro_api_key: str = ""
    database_url: str = "sqlite:///./keitaro_wrapper.db"

    campaign_prefix: str = "test_fomenko_"
    default_domain_id: int | None = 1813
    default_group_id: int | None = 10332
    default_traffic_source_id: int | None = 836
    geo_redirect_url: str = "https://google.com"

    @property
    def keitaro_admin_url(self) -> str:
        """Ссылка на админку, чтобы фронт мог вести на кампанию в Keitaro."""
        base = self.keitaro_url.split("/admin_api", 1)[0]
        return f"{base}/admin/"


@lru_cache
def get_settings() -> Settings:
    return Settings()
