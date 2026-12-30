from functools import cached_property
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    log_level: str = "INFO"
    database_path: str = "data/zr_cz.sqlite3"
    export_dir: str = "exports"

    rzp_enabled: bool = False
    rzp_base_url: str = ""
    rzp_activity_code: str = ""
    rzp_search_path: str = ""
    rzp_detail_path: str = ""
    rzp_request_timeout_seconds: int = 30
    rzp_requests_per_minute: int = 20
    rzp_max_pages_per_query: int = 10
    rzp_max_results_per_query: int = 500
    rzp_schema_verified: bool = False
    rzp_full_run_acknowledged: bool = False

    ares_enabled: bool = True
    ares_base_url: str = "https://ares.gov.cz/ekonomicke-subjekty-v-be/rest"
    ares_request_timeout_seconds: int = 20
    ares_requests_per_minute: int = 30

    contacts_enabled: bool = False
    contacts_user_agent: str = "zr-cz-research/0.1"
    contacts_requests_per_minute: int = 10
    contacts_max_pages_per_subject: int = 3
    contacts_allow_search_engine: bool = False
    contacts_max_concurrent: int = 2

    @cached_property
    def db_path(self) -> Path:
        path = Path(self.database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @cached_property
    def export_path(self) -> Path:
        path = Path(self.export_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path
