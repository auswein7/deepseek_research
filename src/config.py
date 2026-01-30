"""Configuration and settings for the evaluation framework."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="GEO_EVAL_",
        extra="ignore",
    )

    # API Keys
    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    deepseek_api_key: SecretStr | None = None
    deepseek_base_url: str = "https://api.deepseek.com/v1"

    # Database
    database_url: str = "sqlite+aiosqlite:///results/evaluation.db"

    # Evaluation settings
    default_model: str = "gpt-4o-mini"
    max_concurrent_requests: int = 10
    request_timeout: float = 120.0
    retry_attempts: int = 3
    retry_delay: float = 1.0

    # Output settings
    results_dir: Path = Path("results")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Security analysis
    semgrep_config: str = "auto"
    bandit_severity: Literal["low", "medium", "high"] = "medium"


settings = Settings()


# Ensure results directory exists
settings.results_dir.mkdir(parents=True, exist_ok=True)
