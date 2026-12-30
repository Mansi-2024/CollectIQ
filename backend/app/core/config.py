from functools import lru_cache
from typing import Literal
from urllib.parse import quote

from pydantic import Field, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded strictly from environment variables / `.env`."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "CollectIQ"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_debug: bool = False
    api_v1_prefix: str = "/api/v1"
    default_timezone: str = "Asia/Kolkata"
    log_level: str = "INFO"

    # Security
    secret_key: str = Field(default="dev-only-change-me-in-env")
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # PostgreSQL
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "collectiq_dev"
    postgres_user: str = "collectiq_dev"
    postgres_password: str = ""
    database_url: str | None = None

    # Redis / Celery
    redis_url: str = "redis://127.0.0.1:6379/0"
    celery_broker_url: str = "redis://127.0.0.1:6379/0"
    celery_result_backend: str = "redis://127.0.0.1:6379/1"

    # File Upload Safety
    max_upload_size_mb: int = 10
    allowed_upload_extensions: str = ".csv,.xlsx,.xls,.pdf"

    # Optional OCR
    ocr_enabled: bool = False
    tesseract_cmd: str | None = None

    # LLM Provider Abstraction (Backend-only secrets)
    llm_provider: str = "none"
    llm_model: str = ""
    llm_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    llm_timeout_seconds: int = 30

    # Official Meta WhatsApp Business Platform Cloud API
    whatsapp_enabled: bool = False
    whatsapp_access_token: str = ""
    whatsapp_organization_id: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_business_account_id: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_api_version: str = "v21.0"

    # Optional Email / SMS Connectors
    email_enabled: bool = False
    email_provider: str = ""
    email_host: str = ""
    email_port: int = 587
    email_username: str = ""
    email_password: str = ""
    email_from_address: str = ""
    sms_enabled: bool = False
    sms_provider: str = ""

    # RecoverIQ Payment Provider (Test mode default — live mode disabled by default)
    payment_provider: str = "razorpay"
    payment_mode: Literal["test", "live"] = "test"
    enable_payment_simulator: bool = False
    payment_simulator_demo_only: bool = True
    public_frontend_url: str = "http://localhost:5173"
    razorpay_credential_source: Literal["env", "org_db"] = "env"
    razorpay_allowed_organization_id: str = ""
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""

    # Hackathon Demonstration Workspace (strictly disabled by default)
    enable_hackathon_demo: bool = False
    demo_access_mode: Literal["restricted", "all_authenticated"] = "restricted"
    hackathon_demo_allowed_emails: str = ""

    # Private Dispute Evidence Storage (never uses unrestricted public URLs)
    # Use "local_private" in development/test or with a persistent mounted volume;
    # "unconfigured" honestly disables uploads on ephemeral hosts without volume storage.
    dispute_evidence_storage_backend: str = ""
    dispute_evidence_local_dir: str = ""
    dispute_evidence_max_mb: int = 10

    @field_validator("secret_key")
    @classmethod
    def reject_unsafe_production_secret(cls, value: str, info: ValidationInfo) -> str:
        if info.data.get("app_env") in {"production", "staging"} and (
            len(value) < 32 or value.startswith("dev-only")
        ):
            raise ValueError("Set a strong signing secret before deployment.")
        return value

    @field_validator("api_v1_prefix")
    @classmethod
    def ensure_leading_slash(cls, value: str) -> str:
        return value if value.startswith("/") else f"/{value}"

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            url = self.database_url.strip()
            if url.startswith("postgres://"):
                return "postgresql+psycopg://" + url[len("postgres://") :]
            if url.startswith("postgresql://"):
                return "postgresql+psycopg://" + url[len("postgresql://") :]
            return url
        return (
            f"postgresql+psycopg://{quote(self.postgres_user, safe='')}:"
            f"{quote(self.postgres_password, safe='')}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def allowed_extensions_set(self) -> set[str]:
        return {
            ext.strip().lower() for ext in self.allowed_upload_extensions.split(",") if ext.strip()
        }

    @property
    def demo_allowed_emails_set(self) -> set[str]:
        return {
            email.strip().lower()
            for email in self.hackathon_demo_allowed_emails.split(",")
            if email.strip()
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
