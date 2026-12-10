"""Application configuration, loaded from environment variables (prefix ``MEDFLUX_``)."""

from __future__ import annotations

from datetime import date
from functools import lru_cache

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-insecure-secret-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="MEDFLUX_", extra="ignore")

    app_name: str = "MedFlux"
    environment: str = Field(default="development", description="development | test | production")

    database_url: str = "postgresql+psycopg://postgres:@127.0.0.1:50001/medflux"

    jwt_secret: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60
    refresh_token_days: int = 7
    password_hash_iterations: int = 210_000

    # Browser origins allowed to call the API: local dev plus the deployed frontend. Override with
    # MEDFLUX_CORS_ORIGINS (comma-separated, no trailing slash); that replaces this list, it does not extend it.
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173", "https://medflux-eight.vercel.app"]

    # Deterministic simulation environment
    seed: int = 20261201
    simulation_anchor_date: date = date(2026, 12, 1)

    # Optional LLM narration of decision briefs. Never used for calculations: the model only rephrases a
    # deterministic brief and its output is rejected if it introduces any number not already in that brief.
    llm_narration_enabled: bool = False
    anthropic_api_key: str | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    llm_model: str = "claude-opus-5-5"
    llm_effort: str = "low"
    llm_timeout_seconds: float = 60.0

    log_level: str = "INFO"

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, value: str) -> str:
        # Hosted providers (Render, Railway, Heroku) hand out postgres:// URLs; use the psycopg3 driver.
        if value.startswith("postgres://"):
            value = "postgresql://" + value[len("postgres://") :]
        if value.startswith("postgresql://"):
            value = "postgresql+psycopg://" + value[len("postgresql://") :]
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip().startswith("["):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def _refuse_insecure_production(self) -> "Settings":
        if self.environment == "production" and self.jwt_secret == DEV_JWT_SECRET:
            raise ValueError("MEDFLUX_JWT_SECRET must be set to a strong secret in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
