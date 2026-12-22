"""Политика глобальной паузы и опционального IP rate limiting для живых гостевых запусков."""

from __future__ import annotations

from typing import Any

from app.core.client_ip import extract_client_ip
from app.core.config import Settings, get_settings
from app.core.rate_limit import check_rate_limit

GUEST_LIVE_RUNS_PAUSED_CODE = "guest_live_runs_paused"
GUEST_LIVE_RUNS_PAUSED_MESSAGE = (
    "Живой гостевой запуск временно приостановлен. Создайте аккаунт, войдите или откройте демо."
)
GUEST_LIVE_RUN_RATE_LIMITED_CODE = "guest_live_run_rate_limited"
GUEST_LIVE_RUN_RATE_LIMITED_MESSAGE = (
    "Превышен лимит гостевых запусков с вашей сети. Создайте аккаунт, войдите или откройте демо."
)


class GuestLiveRunsPausedError(Exception):
    """Живые гостевые запуски глобально приостановлены (HTTP 503)."""

    code: str = GUEST_LIVE_RUNS_PAUSED_CODE

    def __init__(self, detail: str = GUEST_LIVE_RUNS_PAUSED_MESSAGE) -> None:
        super().__init__(detail)
        self.detail = detail


class GuestLiveRunRateLimitError(Exception):
    """Превышена квота живых гостевых запусков по IP (HTTP 429)."""

    code: str = GUEST_LIVE_RUN_RATE_LIMITED_CODE

    def __init__(
        self,
        retry_after_seconds: int,
        detail: str = GUEST_LIVE_RUN_RATE_LIMITED_MESSAGE,
    ) -> None:
        super().__init__(detail)
        self.retry_after_seconds = max(1, int(retry_after_seconds))
        self.detail = detail


def ensure_guest_live_runs_enabled(settings: Settings | None = None) -> None:
    """Проверяет глобальный рубильник живых гостевых запусков (503 при False)."""
    conf = settings if settings is not None else get_settings()
    if not conf.guest_live_runs_enabled:
        raise GuestLiveRunsPausedError()


def check_guest_live_run_rate_limit(
    request: Any,
    settings: Settings | None = None,
) -> str:
    """Извлекает IP клиента с учётом TRUSTED_PROXY_CIDRS и проверяет опциональный IP-лимит.

    Точка расширения для будущей per-device квоты без изменения HTTP-роутов и пайплайна.
    """
    conf = settings if settings is not None else get_settings()
    client_ip = extract_client_ip(request, conf.resolved_trusted_proxy_cidrs)
    limit = conf.guest_live_run_ip_rate_limit_per_window
    if limit > 0:
        result = check_rate_limit(
            f"upivo:rl:guest_live_run:ip:{client_ip}",
            limit=limit,
            window_seconds=conf.guest_live_run_ip_rate_window_seconds,
        )
        if not result.allowed:
            raise GuestLiveRunRateLimitError(result.retry_after_seconds)
    return client_ip


def enforce_guest_live_run_policy(
    request: Any,
    settings: Settings | None = None,
) -> str:
    """Применяет глобальную паузу (503) и опциональный fixed-window IP rate limit (429)."""
    conf = settings if settings is not None else get_settings()
    ensure_guest_live_runs_enabled(conf)
    return check_guest_live_run_rate_limit(request, conf)
