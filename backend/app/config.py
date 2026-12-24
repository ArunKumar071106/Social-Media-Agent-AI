from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-only-secret-change-me"
LINKEDIN_API = "https://api.linkedin.com"
LINKEDIN_AUTH = "https://www.linkedin.com/oauth/v2"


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
    groq_api_key: str = ""
    openrouter_api_key: str = ""
    # Which model does which agent's work, as service:model. See app/llm/roster.py.
    supervisor_model: str = "gemini:gemini-3.8-flash"
    researcher_model: str = "gemini:gemini-3.8-flash"
    strategist_model: str = "gemini:gemini-3.8-flash"
    creator_model: str = "groq:openai/gpt-oss-120b"
    seo_model: str = "gemini:gemini-3.5-flash-lite"
    adapter_model: str = "groq:openai/gpt-oss-20b"
    reviewer_model: str = "openrouter:openrouter/free"
    # These stand in when a model above is used up, busy or has no key.
    gemini_model: str = "gemini-3.8-flash"
    gemini_fast_model: str = "gemini-3.5-flash-lite"
    groq_standin_model: str = "openai/gpt-oss-120b"
    # Empty turns image creation off. Google charges for every image, and has no free plan for them.
    gemini_image_model: str = ""
    max_images_per_day: int = 20  # for each brand

    # Finds links for a campaign. Without it, people add links themselves.
    tavily_api_key: str = ""

    google_client_id: str = ""
    google_client_secret: str = ""
    # Real LinkedIn posting. Needs Google sign-in and an encryption key.
    linkedin_client_id: str = ""
    linkedin_client_secret: str = ""
    linkedin_version: str = "202610"
    linkedin_api_url: str = LINKEDIN_API
    linkedin_auth_url: str = LINKEDIN_AUTH
    token_encryption_key: str = ""
    # Shown before anyone connects an account. LinkedIn requires one.
    privacy_policy_url: str = ""

    owner_email: str = "owner@codedock.example"

    storage: Literal["local", "s3"] = "local"
    local_media_dir: str = ".media"
    s3_endpoint_url: str = ""
    s3_bucket: str = "smm-media"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = "us-east-1"
    max_upload_mb: int = 50

    @field_validator(
        "supervisor_model",
        "researcher_model",
        "strategist_model",
        "creator_model",
        "seo_model",
        "adapter_model",
        "reviewer_model",
    )
    @classmethod
    def _names_a_service(cls, value: str) -> str:
        service, _, model = value.partition(":")
        if service not in ("gemini", "groq", "openrouter") or not model.strip():
            raise ValueError("Write it as service:model, for example groq:openai/gpt-oss-20b")
        return value

    @model_validator(mode="after")
    def _production_is_explicit(self):
        if self.env == "production":
            if self.secret_key == DEV_SECRET or len(self.secret_key) < 32:
                raise ValueError("SECRET_KEY must be set to at least 32 characters in production")
            if self.llm_mode == "auto" and not self.gemini_api_key:
                raise ValueError("Set GEMINI_API_KEY, or LLM_MODE=fake to run the demo AI on purpose")
        if self.llm_mode == "gemini" and not self.gemini_api_key:
            raise ValueError("LLM_MODE=gemini needs GEMINI_API_KEY")
        if self.linkedin_enabled:
            if not self.token_encryption_key:
                raise ValueError("LinkedIn needs TOKEN_ENCRYPTION_KEY. Create one with: python -m app.crypto")
            real = (self.linkedin_api_url, self.linkedin_auth_url) == (LINKEDIN_API, LINKEDIN_AUTH)
            if self.env == "test" and real:
                raise ValueError("Tests must never use the real LinkedIn")
            if self.env != "test" and not real:
                raise ValueError("LinkedIn addresses can only be changed when ENV=test")
            if self.env != "test" and not self.privacy_policy_url.startswith("https://"):
                raise ValueError("LinkedIn needs PRIVACY_POLICY_URL, an https:// link to your privacy policy")
            if self.env != "test" and not self.google_login_enabled:
                raise ValueError("LinkedIn needs Google sign-in, because development sign-in has no password")
        return self

    @property
    def use_gemini(self) -> bool:
        return self.llm_mode == "gemini" or (self.llm_mode == "auto" and bool(self.gemini_api_key))

    @property
    def can_create_images(self) -> bool:
        return bool(self.gemini_image_model) or not self.use_gemini

    @property
    def linkedin_enabled(self) -> bool:
        return bool(self.linkedin_client_id and self.linkedin_client_secret)

    @property
    def google_login_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def dev_login_enabled(self) -> bool:
        # Nobody may approve posts for a real account through a sign-in without a password.
        return self.env == "test" or (self.env == "development" and not self.linkedin_enabled)

    @property
    def psycopg_url(self) -> str:
        return self.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
