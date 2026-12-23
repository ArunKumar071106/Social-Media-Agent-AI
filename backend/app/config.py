from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-only-secret-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore", env_ignore_empty=True)

    env: Literal["development", "test", "production"] = "development"
    secret_key: str = DEV_SECRET
    # The address people open in the browser. OAuth callbacks are built from it.
    public_url: str = "http://localhost:3000"

    database_url: str = "postgresql+psycopg://smm:smm@localhost:5432/smm"
    redis_url: str = "redis://localhost:6379/0"

    # auto: Gemini when a key is present, demo AI otherwise (development only).
    llm_mode: Literal["auto", "gemini", "fake"] = "auto"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-4-hydrogen"
    gemini_fast_model: str = "gemini-3.8-flash"

    google_client_id: str = ""
    google_client_secret: str = ""
    owner_email: str = "owner@codedock.example"

    storage: Literal["local", "s3"] = "local"
    local_media_dir: str = ".media"
    s3_endpoint_url: str = ""
    s3_bucket: str = "smm-media"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = "us-east-1"
    max_upload_mb: int = 50

    @model_validator(mode="after")
    def _production_is_explicit(self):
        if self.env == "production":
            if self.secret_key == DEV_SECRET or len(self.secret_key) < 32:
                raise ValueError("SECRET_KEY must be set to at least 32 characters in production")
            if self.llm_mode == "auto" and not self.gemini_api_key:
                raise ValueError("Set GEMINI_API_KEY, or LLM_MODE=fake to run the demo AI on purpose")
        if self.llm_mode == "gemini" and not self.gemini_api_key:
            raise ValueError("LLM_MODE=gemini needs GEMINI_API_KEY")
        return self

    @property
    def use_gemini(self) -> bool:
        return self.llm_mode == "gemini" or (self.llm_mode == "auto" and bool(self.gemini_api_key))

    @property
    def google_login_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def dev_login_enabled(self) -> bool:
        return self.env in ("development", "test")

    @property
    def psycopg_url(self) -> str:
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
