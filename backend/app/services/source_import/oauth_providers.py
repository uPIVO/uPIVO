"""OAuth2-провайдеры эфемерного импорта подписок для YouTube и Reddit (013)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.config import Settings, get_settings
from app.models.enums import SourceType
from app.services.source_discovery.catalog import RawCatalogEntry

logger = logging.getLogger(__name__)

MAX_IMPORT_SUBSCRIPTIONS = 200
YOUTUBE_MAX_PAGES = 4  # 4 * 50 = 200
REDDIT_MAX_PAGES = 2  # 2 * 100 = 200
OAUTH_HTTP_TIMEOUT_SECONDS = 10.0

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
YOUTUBE_SUBSCRIPTIONS_URL = "https://www.googleapis.com/youtube/v3/subscriptions"
YOUTUBE_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"

REDDIT_AUTH_URL = "https://www.reddit.com/api/v1/authorize"
REDDIT_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
REDDIT_REVOKE_URL = "https://www.reddit.com/api/v1/revoke_token"
REDDIT_SUBREDDITS_URL = "https://oauth.reddit.com/subreddits/mine/subscriber"
REDDIT_SCOPE = "mysubreddits"


MSG_YOUTUBE_FETCH_ERROR = (
    "Не удалось получить подписки с YouTube. "
    "Попробуйте через пару минут или воспользуйтесь поиском."
)
MSG_REDDIT_FETCH_ERROR = (
    "Не удалось получить подписки с Reddit. "
    "Попробуйте через пару минут или воспользуйтесь поиском."
)


class OAuthProviderNotConfiguredError(RuntimeError):
    """Провайдер OAuth не настроен в текущем окружении."""


class OAuthProviderRequestError(RuntimeError):
    """Временная ошибка или превышение квоты внешнего OAuth API."""


@dataclass(frozen=True, slots=True)
class OAuthFetchResult:
    """Нормализованные подписки, полученные из внешнего OAuth API."""

    items: list[RawCatalogEntry]
    skipped_count: int = 0
    truncated: bool = False


def is_youtube_oauth_configured(settings: Settings | None = None) -> bool:
    conf = settings or get_settings()
    return bool(
        conf.youtube_oauth_client_id.strip()
        and conf.youtube_oauth_client_secret.get_secret_value().strip()
        and conf.youtube_oauth_redirect_uri.strip()
    )


def is_reddit_oauth_configured(settings: Settings | None = None) -> bool:
    conf = settings or get_settings()
    return bool(
        conf.reddit_oauth_client_id.strip()
        and conf.reddit_oauth_client_secret.get_secret_value().strip()
        and conf.reddit_oauth_redirect_uri.strip()
    )


def build_youtube_authorize_url(
    *,
    state: str,
    code_challenge: str,
    settings: Settings | None = None,
) -> str:
    """Строит URL согласия Google OAuth2 Authorization Code + PKCE."""
    conf = settings or get_settings()
    if not is_youtube_oauth_configured(conf):
        raise OAuthProviderNotConfiguredError("Импорт подписок YouTube временно не настроен.")
    params = {
        "client_id": conf.youtube_oauth_client_id.strip(),
        "redirect_uri": conf.youtube_oauth_redirect_uri.strip(),
        "response_type": "code",
        "scope": YOUTUBE_SCOPE,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "access_type": "online",
        "prompt": "select_account",
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


def build_reddit_authorize_url(
    *,
    state: str,
    settings: Settings | None = None,
) -> str:
    """Строит URL согласия Reddit OAuth2 Authorization Code (temporary, mysubreddits)."""
    conf = settings or get_settings()
    if not is_reddit_oauth_configured(conf):
        raise OAuthProviderNotConfiguredError("Импорт подписок Reddit временно не настроен.")
    params = {
        "client_id": conf.reddit_oauth_client_id.strip(),
        "response_type": "code",
        "state": state,
        "redirect_uri": conf.reddit_oauth_redirect_uri.strip(),
        "duration": "temporary",
        "scope": REDDIT_SCOPE,
    }
    return f"{REDDIT_AUTH_URL}?{urlencode(params)}"


def _create_client(http_client: httpx.AsyncClient | None) -> tuple[httpx.AsyncClient, bool]:
    if http_client is not None:
        return http_client, False
    return httpx.AsyncClient(timeout=OAUTH_HTTP_TIMEOUT_SECONDS, trust_env=False), True


def _safe_https_avatar(value: Any) -> str | None:
    if isinstance(value, str) and value.startswith("https://"):
        return value[:1024]
    return None


def _parse_youtube_item(item: dict[str, Any]) -> RawCatalogEntry | None:
    snippet = item.get("snippet")
    if not isinstance(snippet, dict):
        return None
    resource = snippet.get("resourceId")
    if not isinstance(resource, dict):
        return None
    channel_id = str(resource.get("channelId") or "").strip()
    if not channel_id:
        return None
    title = str(snippet.get("title") or channel_id).strip()[:255]
    thumbnails = snippet.get("thumbnails")
    avatar_url = None
    if isinstance(thumbnails, dict):
        for key in ("medium", "default", "high"):
            thumb = thumbnails.get(key)
            if isinstance(thumb, dict) and thumb.get("url"):
                avatar_url = _safe_https_avatar(thumb.get("url"))
                if avatar_url:
                    break
    return RawCatalogEntry(
        platform=SourceType.YOUTUBE,
        external_id=channel_id,
        canonical_url=f"https://www.youtube.com/channel/{channel_id}",
        title=title,
        subtitle=None,
        category=None,
        subscribers_count=None,
        avatar_url=avatar_url,
    )


async def _revoke_google_token(client: httpx.AsyncClient, access_token: str) -> None:
    try:
        await client.post(
            GOOGLE_REVOKE_URL,
            data={"token": access_token},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    except Exception as exc:
        logger.warning("Best-effort revoke токена Google не удался: %s", type(exc).__name__)


async def fetch_youtube_subscriptions(
    *,
    code: str,
    code_verifier: str,
    settings: Settings | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> OAuthFetchResult:
    """Обменивает code на access_token, читает до 200 подписок YouTube и отзывает токен."""
    conf = settings or get_settings()
    if not is_youtube_oauth_configured(conf):
        raise OAuthProviderNotConfiguredError("Импорт подписок YouTube временно не настроен.")

    client, should_close = _create_client(http_client)
    access_token: str | None = None
    try:
        try:
            token_resp = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": conf.youtube_oauth_client_id.strip(),
                    "client_secret": conf.youtube_oauth_client_secret.get_secret_value().strip(),
                    "redirect_uri": conf.youtube_oauth_redirect_uri.strip(),
                    "grant_type": "authorization_code",
                    "code_verifier": code_verifier,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            token_resp.raise_for_status()
            token_data = token_resp.json()
        except Exception as exc:
            logger.warning("Ошибка обмена OAuth code YouTube: %s", type(exc).__name__)
            raise OAuthProviderRequestError(MSG_YOUTUBE_FETCH_ERROR) from exc

        access_token = (
            str(token_data.get("access_token") or "").strip()
            if isinstance(token_data, dict)
            else ""
        )
        if not access_token:
            raise OAuthProviderRequestError(MSG_YOUTUBE_FETCH_ERROR)

        entries: list[RawCatalogEntry] = []
        seen: set[str] = set()
        skipped = 0
        truncated = False
        page_token: str | None = None

        try:
            for page_idx in range(YOUTUBE_MAX_PAGES):
                params: dict[str, Any] = {
                    "mine": "true",
                    "part": "snippet",
                    "maxResults": 50,
                }
                if page_token:
                    params["pageToken"] = page_token
                resp = await client.get(
                    YOUTUBE_SUBSCRIPTIONS_URL,
                    params=params,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                resp.raise_for_status()
                body = resp.json()
                raw_items = body.get("items") if isinstance(body, dict) else None
                if not isinstance(raw_items, list):
                    raw_items = []
                for raw_item in raw_items:
                    if not isinstance(raw_item, dict):
                        skipped += 1
                        continue
                    entry = _parse_youtube_item(raw_item)
                    if entry is None:
                        skipped += 1
                        continue
                    if entry.external_id in seen:
                        continue
                    seen.add(entry.external_id)
                    if len(entries) >= MAX_IMPORT_SUBSCRIPTIONS:
                        truncated = True
                        break
                    entries.append(entry)

                next_token = body.get("nextPageToken") if isinstance(body, dict) else None
                if len(entries) >= MAX_IMPORT_SUBSCRIPTIONS:
                    if next_token:
                        truncated = True
                    break
                if next_token and isinstance(next_token, str):
                    if page_idx == YOUTUBE_MAX_PAGES - 1:
                        truncated = True
                        break
                    page_token = next_token
                else:
                    break
        except Exception as exc:
            logger.warning("Ошибка загрузки подписок YouTube API: %s", type(exc).__name__)
            raise OAuthProviderRequestError(MSG_YOUTUBE_FETCH_ERROR) from exc

        return OAuthFetchResult(items=entries, skipped_count=skipped, truncated=truncated)
    finally:
        if access_token:
            await _revoke_google_token(client, access_token)
            access_token = None
        if should_close:
            await client.aclose()


def _parse_reddit_item(item: dict[str, Any]) -> tuple[RawCatalogEntry | None, bool]:
    """Возвращает (entry, skipped_flag)."""
    data = item.get("data")
    if not isinstance(data, dict):
        return None, True
    if bool(data.get("over18")):
        return None, True
    subreddit_name = str(data.get("display_name") or "").strip().lstrip("r/").strip()
    if not subreddit_name:
        return None, True
    external_id = subreddit_name.lower()
    title = str(data.get("title") or f"r/{subreddit_name}").strip()[:255]
    raw_subs = data.get("subscribers")
    subscribers = int(raw_subs) if isinstance(raw_subs, int) and raw_subs >= 0 else None
    avatar_url = _safe_https_avatar(data.get("community_icon")) or _safe_https_avatar(
        data.get("icon_img")
    )
    return (
        RawCatalogEntry(
            platform=SourceType.REDDIT,
            external_id=external_id,
            canonical_url=f"https://www.reddit.com/r/{subreddit_name}/",
            title=title,
            subtitle=f"r/{subreddit_name}",
            category=None,
            subscribers_count=subscribers,
            avatar_url=avatar_url,
        ),
        False,
    )


async def _revoke_reddit_token(
    client: httpx.AsyncClient,
    access_token: str,
    *,
    client_id: str,
    client_secret: str,
    user_agent: str,
) -> None:
    try:
        await client.post(
            REDDIT_REVOKE_URL,
            data={"token": access_token, "token_type_hint": "access_token"},
            auth=(client_id, client_secret),
            headers={"User-Agent": user_agent},
        )
    except Exception as exc:
        logger.warning("Best-effort revoke токена Reddit не удался: %s", type(exc).__name__)


async def fetch_reddit_subscriptions(
    *,
    code: str,
    settings: Settings | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> OAuthFetchResult:
    """Обменивает code на access_token, читает до 200 сабреддитов (без NSFW) и отзывает токен."""
    conf = settings or get_settings()
    if not is_reddit_oauth_configured(conf):
        raise OAuthProviderNotConfiguredError("Импорт подписок Reddit временно не настроен.")

    client_id = conf.reddit_oauth_client_id.strip()
    client_secret = conf.reddit_oauth_client_secret.get_secret_value().strip()
    redirect_uri = conf.reddit_oauth_redirect_uri.strip()
    user_agent = conf.reddit_oauth_user_agent.strip() or "Upivo/1.0"

    client, should_close = _create_client(http_client)
    access_token: str | None = None
    try:
        try:
            token_resp = await client.post(
                REDDIT_TOKEN_URL,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
                auth=(client_id, client_secret),
                headers={"User-Agent": user_agent},
            )
            token_resp.raise_for_status()
            token_data = token_resp.json()
        except Exception as exc:
            logger.warning("Ошибка обмена OAuth code Reddit: %s", type(exc).__name__)
            raise OAuthProviderRequestError(MSG_REDDIT_FETCH_ERROR) from exc

        access_token = (
            str(token_data.get("access_token") or "").strip()
            if isinstance(token_data, dict)
            else ""
        )
        if not access_token:
            raise OAuthProviderRequestError(MSG_REDDIT_FETCH_ERROR)

        entries: list[RawCatalogEntry] = []
        seen: set[str] = set()
        skipped = 0
        truncated = False
        after: str | None = None

        try:
            for page_idx in range(REDDIT_MAX_PAGES):
                params: dict[str, Any] = {"limit": 100}
                if after:
                    params["after"] = after
                resp = await client.get(
                    REDDIT_SUBREDDITS_URL,
                    params=params,
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "User-Agent": user_agent,
                    },
                )
                resp.raise_for_status()
                body = resp.json()
                listing_data = body.get("data") if isinstance(body, dict) else None
                children = listing_data.get("children") if isinstance(listing_data, dict) else None
                if not isinstance(children, list):
                    children = []
                for child in children:
                    if not isinstance(child, dict):
                        skipped += 1
                        continue
                    entry, was_skipped = _parse_reddit_item(child)
                    if was_skipped or entry is None:
                        skipped += 1
                        continue
                    if entry.external_id in seen:
                        continue
                    seen.add(entry.external_id)
                    if len(entries) >= MAX_IMPORT_SUBSCRIPTIONS:
                        truncated = True
                        break
                    entries.append(entry)

                next_after = listing_data.get("after") if isinstance(listing_data, dict) else None
                if len(entries) >= MAX_IMPORT_SUBSCRIPTIONS:
                    if next_after:
                        truncated = True
                    break
                if next_after and isinstance(next_after, str):
                    if page_idx == REDDIT_MAX_PAGES - 1:
                        truncated = True
                        break
                    after = next_after
                else:
                    break
        except Exception as exc:
            logger.warning("Ошибка загрузки сабреддитов Reddit API: %s", type(exc).__name__)
            raise OAuthProviderRequestError(MSG_REDDIT_FETCH_ERROR) from exc

        return OAuthFetchResult(items=entries, skipped_count=skipped, truncated=truncated)
    finally:
        if access_token:
            await _revoke_reddit_token(
                client,
                access_token,
                client_id=client_id,
                client_secret=client_secret,
                user_agent=user_agent,
            )
            access_token = None
        if should_close:
            await client.aclose()
