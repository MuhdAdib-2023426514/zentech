"""Application configuration via environment variables."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    database_path: Path = Path("data/lead_router.db")
    faq_path: Path = Path("data/faq.json")
    confidence_threshold: float = 0.75
    ai_timeout_seconds: float = 20.0
    simulate_ai_failure: bool = False
    app_version: str = "0.1.0"
