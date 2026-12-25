"""Тесты YouTube и Reddit OAuth2 импорта подписок (013) с моками httpx."""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.core.config import Settings
from app.core.redis import set_async_redis_client_override
from app.services.source_import.oauth_providers import (
    GOOGLE_REVOKE_URL,
    GOOGLE_TOKEN_URL,
    REDDIT_REVOKE_URL,
    REDDIT_SUBREDDITS_URL,
    REDDIT_TOKEN_URL,
    YOUTUBE_SUBSCRIPTIONS_URL,
    OAuthProviderRequestError,
    build_reddit_authorize_url,
    build_youtube_authorize_url,
    fetch_reddit_subscriptions,
    fetch_youtube_subscriptions,
)


class FakeAsyncRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.store[key] = value

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def delete(self, key: str) -> int:
        return 1 if self.store.pop(key, None) is not None else 0

    async def getdel(self, key: str) -> str | None:
        return self.store.pop(key, None)


@pytest.fixture
def oauth_settings() -> Settings:
    return Settings(
        auth_token_secret="test-secret-013-minimum-32-characters-long",
        youtube_oauth_client_id="yt-id",
        youtube_oauth_client_secret="yt-super-secret-value",
        youtube_oauth_redirect_uri="http://localhost:5173/oauth/callback/youtube",
        reddit_oauth_client_id="rd-id",
        reddit_oauth_client_secret="rd-super-secret-value",
        reddit_oauth_redirect_uri="http://localhost:5173/oauth/callback/reddit",
        reddit_oauth_user_agent="UpivoTest/1.0",
    )


@pytest.fixture(autouse=True)
def _redis():
    client = FakeAsyncRedis()
    set_async_redis_client_override(client)
    yield client
    set_async_redis_client_override(None)


def test_build_authorize_urls_include_pkce_and_required_scopes(oauth_settings):
    yt_url = build_youtube_authorize_url(
        state="state123",
        code_challenge="challenge456",
        settings=oauth_settings,
    )
    parsed_yt = urlsplit(yt_url)
    qs_yt = parse_qs(parsed_yt.query)
    assert parsed_yt.hostname == "accounts.google.com"
    assert qs_yt["scope"] == ["https://www.googleapis.com/auth/youtube.readonly"]
    assert qs_yt["code_challenge"] == ["challenge456"]
    assert qs_yt["code_challenge_method"] == ["S256"]
    assert qs_yt["state"] == ["state123"]

    rd_url = build_reddit_authorize_url(state="rdstate", settings=oauth_settings)
    parsed_rd = urlsplit(rd_url)
    qs_rd = parse_qs(parsed_rd.query)
    assert parsed_rd.hostname == "www.reddit.com"
    assert qs_rd["scope"] == ["mysubreddits"]
    assert qs_rd["duration"] == ["temporary"]
    assert qs_rd["state"] == ["rdstate"]


def test_youtube_pagination_cap_200_and_revoke(oauth_settings, caplog):
    caplog.set_level(logging.DEBUG)
    revoked_tokens: list[str] = []
    pages_requested = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal pages_requested
        url = str(request.url)
        if url == GOOGLE_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "yt-access-token-secret"})
        if url.startswith(YOUTUBE_SUBSCRIPTIONS_URL):
            pages_requested += 1
            start = (pages_requested - 1) * 50
            items = [
                {
                    "snippet": {
                        "title": f"Channel {i}",
                        "resourceId": {"channelId": f"UC{i:04d}"},
                        "thumbnails": {"default": {"url": f"https://yt3.ggpht.com/{i}.jpg"}},
                    }
                }
                for i in range(start, start + 50)
            ]
            return httpx.Response(
                200,
                json={"items": items, "nextPageToken": f"page-{pages_requested + 1}"},
            )
        if url == GOOGLE_REVOKE_URL:
            revoked_tokens.append(request.content.decode("utf-8"))
            return httpx.Response(200)
        return httpx.Response(404)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            return await fetch_youtube_subscriptions(
                code="one-time-code-secret",
                code_verifier="pkce-verifier",
                settings=oauth_settings,
                http_client=http_client,
            )

    result = asyncio.run(run())
    assert len(result.items) == 200
    assert result.truncated is True
    assert pages_requested == 4
    assert len(revoked_tokens) == 1
    assert "yt-access-token-secret" not in caplog.text
    assert "one-time-code-secret" not in caplog.text
    assert "yt-super-secret-value" not in caplog.text


def test_reddit_filters_nsfw_caps_200_and_revokes(oauth_settings, caplog):
    caplog.set_level(logging.DEBUG)
    revoked = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal revoked
        url = str(request.url)
        if url == REDDIT_TOKEN_URL:
            assert request.headers["authorization"].startswith("Basic ")
            return httpx.Response(200, json={"access_token": "rd-access-token-secret"})
        if url.startswith(REDDIT_SUBREDDITS_URL):
            after = request.url.params.get("after")
            if after is None:
                children = [
                    {
                        "data": {
                            "display_name": f"sub{i}",
                            "title": f"Sub {i}",
                            "over18": i == 0,  # 1 NSFW должен быть отфильтрован
                            "subscribers": 1000 + i,
                        }
                    }
                    for i in range(100)
                ]
                return httpx.Response(
                    200, json={"data": {"children": children, "after": "t5_page2"}}
                )
            children = [
                {
                    "data": {
                        "display_name": f"sub{i}",
                        "title": f"Sub {i}",
                        "over18": False,
                        "subscribers": 2000 + i,
                    }
                }
                for i in range(100, 200)
            ]
            return httpx.Response(200, json={"data": {"children": children, "after": None}})
        if url == REDDIT_REVOKE_URL:
            revoked = True
            return httpx.Response(204)
        return httpx.Response(404)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            return await fetch_reddit_subscriptions(
                code="rd-code-secret",
                settings=oauth_settings,
                http_client=http_client,
            )

    result = asyncio.run(run())
    assert len(result.items) == 199
    assert result.skipped_count == 1
    assert result.truncated is False
    assert revoked is True
    assert "rd-access-token-secret" not in caplog.text
    assert "rd-super-secret-value" not in caplog.text


def test_youtube_api_error_revokes_token_and_returns_russian_message(oauth_settings):
    revoked = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal revoked
        url = str(request.url)
        if url == GOOGLE_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "tok"})
        if url.startswith(YOUTUBE_SUBSCRIPTIONS_URL):
            return httpx.Response(429, json={"error": "quotaExceeded"})
        if url == GOOGLE_REVOKE_URL:
            revoked = True
            return httpx.Response(200)
        return httpx.Response(404)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            with pytest.raises(OAuthProviderRequestError) as exc_info:
                await fetch_youtube_subscriptions(
                    code="c",
                    code_verifier="v",
                    settings=oauth_settings,
                    http_client=http_client,
                )
            return exc_info.value

    exc = asyncio.run(run())
    assert "Не удалось получить подписки с YouTube" in str(exc)
    assert revoked is True


def test_youtube_single_page_201_items_sets_truncated_without_next_page_token(oauth_settings):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == GOOGLE_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "tok"})
        if url.startswith(YOUTUBE_SUBSCRIPTIONS_URL):
            items = [
                {
                    "snippet": {
                        "title": f"Channel {i}",
                        "resourceId": {"channelId": f"UC{i:04d}"},
                    }
                }
                for i in range(201)
            ]
            # nextPageToken отсутствует, но 201-й элемент есть на текущей странице
            return httpx.Response(200, json={"items": items})
        if url == GOOGLE_REVOKE_URL:
            return httpx.Response(200)
        return httpx.Response(404)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            return await fetch_youtube_subscriptions(
                code="c",
                code_verifier="v",
                settings=oauth_settings,
                http_client=http_client,
            )

    result = asyncio.run(run())
    assert len(result.items) == 200
    assert result.truncated is True


def test_oauth_complete_route_happy_path_returns_signed_candidates(oauth_settings, monkeypatch):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from app.core.auth import get_auth_secret, get_current_user
    from app.core.config import get_settings
    from app.db.session import get_db
    from app.main import create_app
    from app.models.enums import SourceType
    from app.services.source_discovery.catalog import RawCatalogEntry
    from app.services.source_discovery.tokens import verify_candidate_token
    from app.services.source_import.oauth_providers import OAuthFetchResult
    from app.services.source_import.sessions import save_oauth_state

    async def fake_fetch_yt(**_kwargs):
        return OAuthFetchResult(
            items=[
                RawCatalogEntry(
                    platform=SourceType.YOUTUBE,
                    external_id="UC_HAPPY_1",
                    canonical_url="https://www.youtube.com/channel/UC_HAPPY_1",
                    title="Happy Channel",
                    subtitle=None,
                    category=None,
                    subscribers_count=None,
                )
            ],
            skipped_count=0,
            truncated=False,
        )

    monkeypatch.setattr(
        "app.services.source_import.service.fetch_youtube_subscriptions",
        fake_fetch_yt,
    )

    state_nonce = asyncio.run(
        save_oauth_state(
            user_id=77,
            platform="youtube",
            code_verifier="pkce-verifier-77",
            return_to="/onboarding/sources",
        )
    )

    app = create_app(oauth_settings)
    user = SimpleNamespace(id=77, is_guest=False)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_settings] = lambda: oauth_settings
    app.dependency_overrides[get_db] = lambda: SimpleNamespace(
        in_transaction=lambda: False,
        rollback=lambda: None,
        execute=lambda *a, **kw: SimpleNamespace(all=lambda: []),
    )
    client = TestClient(app)

    complete_resp = client.post(
        "/api/source-import/youtube/oauth/complete",
        json={"code": "auth-code-ok", "state": state_nonce},
    )
    assert complete_resp.status_code == 200
    body = complete_resp.json()
    assert body["return_to"] == "/onboarding/sources"
    import_session_id = body["import_session_id"]
    assert isinstance(import_session_id, str) and len(import_session_id) > 10

    session_resp = client.get(f"/api/source-import/sessions/{import_session_id}")
    assert session_resp.status_code == 200
    session_body = session_resp.json()
    assert session_body["platform"] == "youtube"
    assert len(session_body["candidates"]) == 1
    cand = session_body["candidates"][0]
    assert cand["external_id"] == "UC_HAPPY_1"
    verified = verify_candidate_token(
        cand["candidate_token"],
        secret=get_auth_secret(),
        allowed_scopes={"77"},
    )
    assert verified.external_id == "UC_HAPPY_1"
    assert verified.scope == "77"

    # Повторный complete с тем же state должен вернуть 404 (single-use)
    replay = client.post(
        "/api/source-import/youtube/oauth/complete",
        json={"code": "auth-code-ok", "state": state_nonce},
    )
    assert replay.status_code == 404


def test_reddit_oauth_normalizes_canonical_url_lowercase_with_trailing_slash(oauth_settings):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == REDDIT_TOKEN_URL:
            return httpx.Response(200, json={"access_token": "rd-tok"})
        if url.startswith(REDDIT_SUBREDDITS_URL):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "children": [
                            {
                                "data": {
                                    "display_name": "FastAPI",
                                    "title": "FastAPI Community",
                                    "over18": False,
                                    "subscribers": 12345,
                                }
                            }
                        ],
                        "after": None,
                    }
                },
            )
        if url == REDDIT_REVOKE_URL:
            return httpx.Response(204)
        return httpx.Response(404)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            return await fetch_reddit_subscriptions(
                code="rd-code",
                settings=oauth_settings,
                http_client=http_client,
            )

    result = asyncio.run(run())
    assert len(result.items) == 1
    assert result.items[0].external_id == "fastapi"
    assert result.items[0].canonical_url == "https://www.reddit.com/r/fastapi/"
