from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_ENV, env_file_encoding="utf-8", extra="ignore")
    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    database_url: SecretStr = SecretStr("postgresql+psycopg://upivo:upivo@localhost:5432/upivo")
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")
    telegram_api_id: str = ""
    telegram_api_hash: SecretStr = SecretStr("")
    telegram_session: SecretStr = SecretStr("")
    llm_provider: str = "openrouter"
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = "@preset/deep-seek-v4-flash-via-direct-deep-seek-provider"
    llm_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    importance_provider: str = "typesafe"
    relevance_provider: str = "typesafe"
    openai_api_key: SecretStr = SecretStr("")
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-5.4-mini"
    openai_summary_model: str | None = None
    openai_importance_model: str | None = None
    openai_relevance_model: str | None = None
    openai_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    typesafe_api_key: SecretStr = SecretStr("")
    typesafe_base_url: str = "https://api.typesafe.ai"
    typesafe_model: str = "jev-1.14.0"
    typesafe_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    # ITD-84: автоматический общий сбор по расписанию Celery Beat (UTC).
    scheduled_pipeline_enabled: bool = False
    scheduled_pipeline_interval_seconds: int = Field(default=1800, gt=0)
    # Необязательный операционный лимит публикаций на источник в scheduled-проходе.
    # Это не ai_limit и не бюджет: None — обычное production-поведение.
    scheduled_pipeline_source_limit: int | None = Field(default=None, gt=0)
    # Полный автоматический AI разрешён без контроллера расходов (решение
    # 2026-10-29); false — только бесплатные стадии, без AI и постановки Relevance.
    scheduled_paid_ai_enabled: bool = True
    log_level: str = "INFO"
    auth_token_secret: SecretStr = SecretStr("")
    auth_token_ttl_seconds: int = Field(default=7 * 24 * 60 * 60, gt=0)
    # Хранилище изображений и сбор комментариев (001-parser-images-comments).
    media_storage_dir: str = "/var/lib/upivo/media"
    media_public_base_url: str = "/media"
    media_max_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    media_max_images_per_item: int = Field(default=10, gt=0, le=50)
    community_opinion_min_comments: int = Field(default=3, ge=1)
    youtube_api_key: SecretStr = SecretStr("")
    digest_display_timezone: str = "Europe/Moscow"


@lru_cache
def get_settings() -> Settings:
    return Settings()
