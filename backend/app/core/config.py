import logging
import os
import sys
from functools import lru_cache
from ipaddress import IPv4Network, IPv6Network, ip_network
from pathlib import Path
from typing import Literal

from pydantic import Field, PrivateAttr, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"
DOCKER_MEDIA_STORAGE_DIR = "/var/lib/upivo/media"
DEV_DEFAULT_CORS_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def default_local_media_dir() -> Path:
    """Возвращает стандартный cache-каталог ОС для локального хранилища медиа."""
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        return base / "upivo" / "Cache" / "media"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "upivo" / "media"
    xdg_cache = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(xdg_cache) if xdg_cache and os.path.isabs(xdg_cache) else Path.home() / ".cache"
    return base / "upivo" / "media"


def _parse_trusted_proxy_cidrs(raw_value: str) -> tuple[IPv4Network | IPv6Network, ...]:
    cidrs: list[IPv4Network | IPv6Network] = []
    for raw in raw_value.split(","):
        item = raw.strip()
        if not item:
            continue
        try:
            cidrs.append(ip_network(item, strict=False))
        except ValueError as exc:
            raise ValueError(f"Некорректный CIDR в TRUSTED_PROXY_CIDRS: {item!r}") from exc
    return tuple(cidrs)


def _is_dir_writable(path: Path) -> bool:
    """Проверяет без создания файлов доступность каталога или ближайшего родителя (W_OK | X_OK)."""
    candidate = path
    while True:
        try:
            exists = candidate.exists()
        except OSError:
            return False
        if exists:
            break
        parent = candidate.parent
        if parent == candidate:
            return False
        candidate = parent
    return candidate.is_dir() and os.access(candidate, os.W_OK | os.X_OK)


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
    telegram_discovery_session: SecretStr = SecretStr("")
    llm_provider: str = "openrouter"
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = "@preset/deep-seek-v4-flash-via-direct-deep-seek-provider"
    llm_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    # Быстрый потоковый пайплайн первой карточки и фоновое обогащение (010).
    llm_reasoning_enabled: bool = False
    summary_feed_lead_max_chars: int = Field(default=350, ge=100, le=2000)
    personal_relevance_timeout_seconds: float = Field(default=10.0, gt=0, le=120)
    enrichment_status_ttl_seconds: int = Field(default=600, gt=0)
    # Ограниченный асинхронный пересчёт релевантности при изменении интересов (012).
    interests_recalc_window_days: int = Field(default=7, gt=0)
    interests_recalc_max_units: int = Field(default=40, gt=0)
    interests_recalc_concurrency: int = Field(default=4, gt=0)
    interests_recalc_rate_limit_count: int = Field(default=5, gt=0)
    interests_recalc_rate_limit_window_seconds: int = Field(default=300, gt=0)
    interests_recalc_status_ttl_seconds: int = Field(default=600, gt=0)
    db_pool_size: int = Field(default=10, gt=0)
    db_max_overflow: int = Field(default=20, ge=0)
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
    # Однократный первичный запуск контента после завершения онбординга (006).
    onboarding_initial_run_source_limit: int = Field(default=5, gt=0)
    onboarding_initial_run_ai_limit: int = Field(default=15, gt=0)
    onboarding_initial_run_max_manual_retries: int = Field(default=2, ge=0)
    onboarding_initial_run_lock_max_retries: int = Field(default=5, ge=0)
    onboarding_initial_run_lock_backoff_base_seconds: int = Field(default=15, gt=0)
    onboarding_initial_run_lock_backoff_max_seconds: int = Field(default=120, gt=0)
    onboarding_initial_run_queued_timeout_seconds: int = Field(default=180, gt=0)
    onboarding_initial_run_running_timeout_seconds: int = Field(default=600, gt=0)
    onboarding_initial_run_enrichment_concurrency: int = Field(default=4, gt=0)
    # Ручной персональный запуск обновления ленты с /feed (009-manual-pipeline-run).
    manual_pipeline_run_cooldown_seconds: int = Field(default=900, ge=0)
    manual_pipeline_run_daily_limit: int = Field(default=10, gt=0)
    manual_pipeline_run_source_limit: int = Field(default=5, gt=0)
    manual_pipeline_run_ai_limit: int = Field(default=15, gt=0)
    manual_pipeline_run_lock_max_retries: int = Field(default=5, ge=0)
    manual_pipeline_run_lock_backoff_base_seconds: int = Field(default=15, gt=0)
    manual_pipeline_run_lock_backoff_max_seconds: int = Field(default=120, gt=0)
    manual_pipeline_run_queued_timeout_seconds: int = Field(default=180, gt=0)
    manual_pipeline_run_running_timeout_seconds: int = Field(default=600, gt=0)
    manual_pipeline_run_enrichment_concurrency: int = Field(default=4, gt=0)
    # Политика живых гостевых воркспейсов, лимитов и очистки (008-guest-live-pipeline).
    guest_live_runs_enabled: bool = True
    # Временный режим без гостевых ограничений для демо/защиты (ручной запуск без cooldown/квоты).
    guest_unrestricted_mode: bool = False
    guest_live_run_ip_rate_limit_per_window: int = Field(default=0, ge=0)
    guest_live_run_ip_rate_window_seconds: int = Field(default=3600, gt=0)
    guest_retention_days: int = Field(default=7, gt=0)
    guest_activity_touch_interval_seconds: int = Field(default=900, gt=0)
    guest_cleanup_enabled: bool = True
    guest_cleanup_interval_seconds: int = Field(default=3600, gt=0)
    guest_cleanup_batch_size: int = Field(default=100, gt=0, le=1000)
    log_level: str = "INFO"
    auth_token_secret: SecretStr = SecretStr("")
    auth_token_ttl_seconds: int = Field(default=7 * 24 * 60 * 60, gt=0)
    # Параметры HttpOnly session cookie и явного CORS.
    auth_cookie_name: str = "upivo_session"
    auth_cookie_secure: bool | None = None
    auth_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    cors_allow_origins: str = ""
    # Хранилище изображений и сбор комментариев (001-parser-images-comments).
    media_storage_dir: str = ""
    media_public_base_url: str = "/media"
    media_max_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    media_max_images_per_item: int = Field(default=10, gt=0, le=50)
    community_opinion_min_comments: int = Field(default=3, ge=1)
    youtube_api_key: SecretStr = SecretStr("")
    digest_display_timezone: str = "Europe/Moscow"
    # Параметры безопасной проверки и кэширования ссылок источников (007-universal-source-links).
    source_verify_timeout_seconds: float = Field(default=10.0, gt=0, le=30)
    source_verify_max_bytes: int = Field(default=2 * 1024 * 1024, gt=0, le=10 * 1024 * 1024)
    source_verify_max_redirects: int = Field(default=5, ge=0, le=10)
    source_verify_cache_ttl_seconds: int = Field(default=24 * 60 * 60, gt=0)
    source_verify_negative_cache_ttl_seconds: int = Field(default=15 * 60, gt=0)
    source_verify_user_rate_limit_per_min: int = Field(default=15, gt=0)
    source_verify_guest_ip_rate_limit_per_min: int = Field(default=8, gt=0)
    source_preview_guest_ip_rate_limit_per_min: int = Field(default=30, gt=0)
    source_verification_proxy_url: SecretStr = SecretStr("")
    allow_fake_ip_in_dev: bool = False
    # Глобальная квота и обнаружение источников (012-source-discovery-and-quota).
    max_active_sources_per_user: int = Field(default=20, gt=0)
    source_discovery_search_user_rate_limit_per_min: int = Field(default=20, gt=0)
    source_discovery_search_guest_ip_rate_limit_per_min: int = Field(default=10, gt=0)
    source_discovery_folder_user_rate_limit_per_min: int = Field(default=5, gt=0)
    source_discovery_cache_ttl_seconds: int = Field(default=1800, gt=0)
    source_discovery_folder_cache_ttl_seconds: int = Field(default=600, gt=0)
    # Эфемерный импорт подписок из аккаунта (013-account-subscription-import).
    youtube_oauth_client_id: str = ""
    youtube_oauth_client_secret: SecretStr = SecretStr("")
    youtube_oauth_redirect_uri: str = ""
    reddit_oauth_client_id: str = ""
    reddit_oauth_client_secret: SecretStr = SecretStr("")
    reddit_oauth_redirect_uri: str = ""
    reddit_oauth_user_agent: str = "Upivo/1.0"
    telegram_user_import_enabled: bool = True
    source_import_oauth_rate_limit_per_hour: int = Field(default=10, gt=0)
    source_import_telegram_rate_limit_per_hour: int = Field(default=3, gt=0)
    trusted_proxy_cidrs: str = ""
    _media_dir_fallback_warned: bool = PrivateAttr(default=False)

    @field_validator("auth_cookie_samesite", mode="before")
    @classmethod
    def _normalize_samesite(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("trusted_proxy_cidrs")
    @classmethod
    def _validate_trusted_proxy_cidrs(cls, value: str) -> str:
        _parse_trusted_proxy_cidrs(value)
        return value

    @property
    def effective_auth_cookie_secure(self) -> bool:
        """Возвращает итоговый флаг Secure для auth cookie с учётом окружения."""
        if self.auth_cookie_secure is not None:
            return self.auth_cookie_secure
        return self.app_env.strip().lower() != "development"

    @property
    def effective_allow_fake_ip(self) -> bool:
        """Разрешает VPN Fake-IP (240.0.0.0/4, 198.18.0.0/15) только в локальном dev-окружении."""
        return self.allow_fake_ip_in_dev and self.app_env.strip().lower() in {
            "development",
            "dev",
            "local",
        }

    @property
    def resolved_cors_allow_origins(self) -> list[str]:
        """Возвращает явный список разрешённых CORS origins и запрещает wildcard '*'."""
        origins = [
            origin.strip() for origin in self.cors_allow_origins.split(",") if origin.strip()
        ]
        if "*" in origins:
            raise ValueError("CORS_ALLOW_ORIGINS не может содержать '*' при allow_credentials=True")
        if origins:
            return origins
        if self.app_env.strip().lower() == "development":
            return list(DEV_DEFAULT_CORS_ORIGINS)
        return []

    @property
    def resolved_trusted_proxy_cidrs(self) -> tuple[IPv4Network | IPv6Network, ...]:
        """Разбирает список доверенных CIDR прокси из TRUSTED_PROXY_CIDRS."""
        return _parse_trusted_proxy_cidrs(self.trusted_proxy_cidrs)

    @property
    def resolved_media_storage_dir(self) -> str:
        """Возвращает каталог медиа с кроссплатформенным локальным путём по умолчанию."""
        configured = self.media_storage_dir.strip()
        if not configured:
            return str(default_local_media_dir())
        if (
            configured.rstrip("/") == DOCKER_MEDIA_STORAGE_DIR
            and self.app_env.strip().lower() == "development"
            and (os.name == "nt" or not _is_dir_writable(Path(configured)))
        ):
            local_dir = default_local_media_dir()
            if not self._media_dir_fallback_warned:
                self._media_dir_fallback_warned = True
                logger.warning(
                    "Каталог MEDIA_STORAGE_DIR=%s недоступен для записи в development; "
                    "используется локальный путь %s",
                    configured,
                    local_dir,
                )
            return str(local_dir)
        return configured


@lru_cache
def get_settings() -> Settings:
    return Settings()
