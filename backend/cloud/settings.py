"""Fail-closed production configuration; no personal workspace fallback."""
import os
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    database_url: str
    secret_key: str
    public_url: str
    oidc_issuer: str
    oidc_client_id: str
    oidc_client_secret: str
    s3_endpoint: str
    s3_region: str
    s3_bucket: str
    s3_access_key: str
    s3_secret_key: str
    text_provider: str = "openai"
    text_model: str = ""
    image_provider: str = "openai"
    image_model: str = ""
    openai_key: str = ""
    google_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    registration_open: bool = False
    generation_enabled: bool = True
    initial_credits: int = 0
    daily_budget: int = 1000
    job_timeout: int = 900
    workspace_limit: int = 100 * 1024 * 1024
    testing: bool = False

    @classmethod
    def from_env(cls):
        def required(name):
            value = os.environ.get(name, "").strip()
            if not value:
                raise RuntimeError(f"Missing required cloud configuration: {name}")
            return value
        value = cls(
            database_url=required("DATABASE_URL"), secret_key=required("SECRET_KEY"),
            public_url=required("PUBLIC_BASE_URL").rstrip("/"),
            oidc_issuer=required("OIDC_ISSUER_URL"),
            oidc_client_id=required("OIDC_CLIENT_ID"), oidc_client_secret=required("OIDC_CLIENT_SECRET"),
            s3_endpoint=required("S3_ENDPOINT_URL"), s3_region=required("S3_REGION"),
            s3_bucket=required("S3_BUCKET"), s3_access_key=required("S3_ACCESS_KEY_ID"),
            s3_secret_key=required("S3_SECRET_ACCESS_KEY"),
            text_provider=os.getenv("AI_TEXT_PROVIDER", "openai"),
            text_model=required("AI_TEXT_MODEL"), image_provider=os.getenv("AI_IMAGE_PROVIDER", "openai"),
            image_model=required("AI_IMAGE_MODEL"), openai_key=os.getenv("OPENAI_API_KEY", ""),
            google_key=os.getenv("GOOGLE_API_KEY", ""), openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            registration_open=os.getenv("ALLOW_REGISTRATION", "false").lower() == "true",
            generation_enabled=os.getenv("GENERATION_ENABLED", "true").lower() == "true",
            initial_credits=int(os.getenv("NEW_USER_CREDITS", "0")),
            daily_budget=int(os.getenv("DAILY_GENERATION_BUDGET", "1000")),
            job_timeout=int(os.getenv("JOB_TIMEOUT_SECONDS", "900")),
            workspace_limit=int(os.getenv("WORKSPACE_MAX_BYTES", str(100 * 1024 * 1024))),
        )
        value.validate()
        return value

    def validate(self):
        if self.testing:
            return
        if not self.database_url.startswith(("postgresql://", "postgres://", "postgresql+psycopg://")):
            raise RuntimeError("Cloud hosting requires PostgreSQL")
        if len(self.secret_key) < 32 or self.secret_key.startswith("replace-"):
            raise RuntimeError("SECRET_KEY must contain at least 32 random characters")
        for value in (self.public_url, self.oidc_issuer, self.s3_endpoint, self.openai_base_url):
            if urlsplit(value).scheme != "https" or not urlsplit(value).hostname:
                raise RuntimeError("Public, identity, storage and provider URLs must use HTTPS")
        for provider in (self.text_provider, self.image_provider):
            if provider not in {"openai", "google"}:
                raise RuntimeError("Cloud mode supports only OpenAI and Google API providers")
            if not (self.openai_key if provider == "openai" else self.google_key):
                raise RuntimeError(f"Missing API key for configured provider: {provider}")
        if self.initial_credits < 0 or self.daily_budget < 1 or not 60 <= self.job_timeout <= 3600:
            raise RuntimeError("Invalid cloud quota or task timeout")
