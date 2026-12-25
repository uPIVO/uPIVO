"""Тесты каталога и HTTP-провайдеров поиска (Habr, Reddit, YouTube)."""

from __future__ import annotations

import asyncio
import json

import httpx
from pydantic import SecretStr

from app.core.config import Settings
from app.models.enums import SourceType
from app.services.source_discovery.catalog import get_catalog, list_catalog_entries
from app.services.source_discovery.providers import (
    HabrDiscoveryProvider,
    RedditDiscoveryProvider,
    YouTubeDiscoveryProvider,
)


def test_curated_catalog_is_valid_and_covers_all_platforms() -> None:
    catalog = get_catalog()
    assert len(catalog.categories) == 7
    for platform in (SourceType.TELEGRAM, SourceType.YOUTUBE, SourceType.HABR, SourceType.REDDIT):
        entries = list_catalog_entries(platform)
        assert len(entries) >= 15, f"{platform.value} has only {len(entries)} catalog items"


def test_habr_provider_parses_hubs_and_companies(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.source_discovery.providers.cache_get_json", lambda _k: None
    )
    monkeypatch.setattr(
        "app.services.source_discovery.providers.cache_set_json", lambda *_a, **_kw: None
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if "hubs/search" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "hubIds": ["rust"],
                    "hubRefs": {
                        "rust": {
                            "alias": "rust",
                            "titleHtml": "<b>Rust</b>",
                            "statistics": {"subscribersCount": 12345},
                            "imageUrl": "https://habr.com/img/rust.png",
                        }
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "companyIds": ["selectel"],
                "companyRefs": {
                    "selectel": {
                        "alias": "selectel",
                        "titleHtml": "Selectel",
                        "statistics": {"subscribersCount": 5555},
                    }
                },
            },
        )

    provider = HabrDiscoveryProvider(transport=httpx.MockTransport(handler))
    result = asyncio.run(provider.search("rust", limit=10))
    assert not result.degraded
    ids = {item.external_id for item in result.items}
    assert "habr:hub:rust" in ids
    assert "habr:company:selectel" in ids
    rust_item = next(item for item in result.items if item.external_id == "habr:hub:rust")
    assert rust_item.title == "Rust"
    assert rust_item.canonical_url == "https://habr.com/ru/rss/hubs/rust/articles/"
    assert rust_item.subscribers_count == 12345


def test_habr_catalog_external_id_matches_parse_source_input() -> None:
    from app.services.source_parsing import parse_source_input

    entries = list_catalog_entries(SourceType.HABR)
    assert entries
    for entry in entries:
        parsed = parse_source_input(entry.canonical_url, expected_platform=SourceType.HABR)
        assert entry.external_id == parsed.external_id


def test_reddit_provider_filters_nsfw_and_normalizes(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.source_discovery.providers.cache_get_json", lambda _k: None
    )
    monkeypatch.setattr(
        "app.services.source_discovery.providers.cache_set_json", lambda *_a, **_kw: None
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        payload = {
            "data": {
                "children": [
                    {
                        "data": {
                            "display_name": "FastAPI",
                            "over18": False,
                            "subscribers": 42000,
                            "public_description": "FastAPI web framework",
                            "icon_img": "http://insecure.example.com/icon.png",
                        }
                    },
                    {
                        "data": {
                            "display_name": "nsfw_sub",
                            "over18": True,
                            "subscribers": 9999,
                        }
                    },
                ]
            }
        }
        return httpx.Response(200, content=json.dumps(payload).encode("utf-8"))

    provider = RedditDiscoveryProvider(transport=httpx.MockTransport(handler))
    result = asyncio.run(provider.search("fastapi", limit=10))
    assert not result.degraded
    ids = {item.external_id for item in result.items}
    assert "fastapi" in ids
    assert "nsfw_sub" not in ids
    item = next(i for i in result.items if i.external_id == "fastapi")
    assert item.canonical_url == "https://www.reddit.com/r/fastapi"
    assert item.avatar_url is None  # http:// отфильтрован, только https://


def test_youtube_provider_uses_api_key_when_configured(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.source_discovery.providers.cache_get_json", lambda _k: None
    )
    monkeypatch.setattr(
        "app.services.source_discovery.providers.cache_set_json", lambda *_a, **_kw: None
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert "key=test-yt-key" in str(request.url)
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": {"channelId": "UCabcdefghijklmnopqrstuv"},
                        "snippet": {
                            "channelTitle": "Test Channel",
                            "description": "Tech videos",
                            "thumbnails": {"default": {"url": "https://yt3.ggpht.com/a.jpg"}},
                        },
                    },
                    {
                        "id": {"channelId": "BAD_ID"},
                        "snippet": {"channelTitle": "Invalid"},
                    },
                ]
            },
        )

    settings = Settings(youtube_api_key=SecretStr("test-yt-key"))
    provider = YouTubeDiscoveryProvider(
        settings=settings,
        transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(provider.search("test", limit=10))
    assert not result.degraded
    ids = {item.external_id for item in result.items}
    assert "UCabcdefghijklmnopqrstuv" in ids
    assert "BAD_ID" not in ids


def test_youtube_handle_uses_caller_actor_and_handles_rate_limit(monkeypatch) -> None:
    """Регрессионный тест VULN-002: не используется AuthUser(0) и ловится SourceRateLimitError."""
    from app.services.source_verification import (
        GuestIP,
        ResolvedSourceIdentity,
        SourceRateLimitError,
    )

    monkeypatch.setattr(
        "app.services.source_discovery.providers.cache_get_json", lambda _k: None
    )
    monkeypatch.setattr(
        "app.services.source_discovery.providers.cache_set_json", lambda *_a, **_kw: None
    )

    seen_actors = []

    def _fake_verify(parsed, *, actor):
        seen_actors.append(actor)
        return ResolvedSourceIdentity(
            platform=SourceType.YOUTUBE,
            canonical_url="https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv",
            external_id="UCabcdefghijklmnopqrstuv",
            name="Some Handle",
        )

    monkeypatch.setattr(
        "app.services.source_discovery.providers.verify_and_resolve_source",
        _fake_verify,
    )
    provider = YouTubeDiscoveryProvider(settings=Settings(youtube_api_key=SecretStr("")))
    actor = GuestIP("203.0.113.7")
    res = asyncio.run(provider.search("@SomeHandle", limit=5, actor=actor))
    assert seen_actors == [actor]
    assert any(item.external_id == "UCabcdefghijklmnopqrstuv" for item in res.items)

    def _rate_limited(_parsed, *, actor):
        raise SourceRateLimitError(retry_after_seconds=45)

    monkeypatch.setattr(
        "app.services.source_discovery.providers.verify_and_resolve_source",
        _rate_limited,
    )
    degraded_res = asyncio.run(provider.search("@OtherHandle", limit=5, actor=actor))
    assert degraded_res.degraded is True
    assert degraded_res.message is not None
