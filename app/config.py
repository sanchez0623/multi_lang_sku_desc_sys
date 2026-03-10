"""Application configuration via pydantic-settings.

Settings are read from environment variables or a `.env` file.
All values have safe defaults so the service starts without any setup
(SQLite database, mock LLM provider, eager Celery tasks).
"""

from __future__ import annotations

from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── App ──────────────────────────────────────────────────────────────────
    APP_NAME: str = "Multi-Language SKU Description System"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False

    # ── Database ──────────────────────────────────────────────────────────────
    DATABASE_URL: str = "sqlite:///./sku_descriptions.db"

    # ── Celery / Redis ────────────────────────────────────────────────────────
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/1"
    # Set True to enable Celery/Redis for async task processing (production).
    # False (default): translations run via FastAPI BackgroundTasks — no Redis needed.
    USE_CELERY: bool = False
    # When True every Celery task runs synchronously inside the calling process.
    CELERY_TASK_ALWAYS_EAGER: bool = False

    # ── LLM Provider ─────────────────────────────────────────────────────────
    # "mock"   – built-in mock, no network call, good for local testing
    # "openai" – real OpenAI API
    LLM_PROVIDER: str = "mock"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    LLM_MAX_RETRIES: int = 3

    # ── Translation ───────────────────────────────────────────────────────────
    # Comma-separated list parsed into a Python list
    TARGET_LANGUAGES: str = "en,ja,de,fr"

    @property
    def target_languages_list(self) -> List[str]:
        return [lang.strip() for lang in self.TARGET_LANGUAGES.split(",") if lang.strip()]


settings = Settings()
