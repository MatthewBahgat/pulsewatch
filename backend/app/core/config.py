from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, loaded from environment variables (and an optional .env file)."""

    model_config = SettingsConfigDict(
        # Works whether commands run from the repo root or from backend/.
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_json: bool = False

    database_url: str = "postgresql+psycopg://pulsewatch:change-me@localhost:5432/pulsewatch"
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)

    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = "local-development-key-change-before-deploy-9e0e2d5c"
    access_token_minutes: int = Field(default=15, ge=5, le=60)
    refresh_token_days: int = Field(default=14, ge=1, le=90)
    refresh_cookie_secure: bool = False

    cors_origins: list[str] = ["http://localhost:5173"]

    @model_validator(mode="after")
    def validate_auth_settings(self):
        if self.app_env == "production":
            if self.jwt_secret.startswith("local-development-") or len(self.jwt_secret) < 32:
                raise ValueError("JWT_SECRET must be a random secret of at least 32 characters")
            if not self.refresh_cookie_secure:
                raise ValueError("REFRESH_COOKIE_SECURE must be enabled in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
