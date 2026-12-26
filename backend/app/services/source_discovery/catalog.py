"""Загрузка и валидация курированного каталога стартовых источников."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal, cast

from app.models.enums import SourceType
from app.schemas.source_discovery import CatalogCategorySlug, SourceCatalogCategory
from app.services.source_parsing import parse_source_input

CATALOG_PATH = Path(__file__).resolve().parents[2] / "data" / "source_catalog.json"


@dataclass(frozen=True, slots=True)
class RawCatalogEntry:
    """Валидированная запись стартового каталога без candidate_token и user-флагов."""

    platform: SourceType
    external_id: str
    canonical_url: str
    title: str
    subtitle: str | None
    category: str | None
    subscribers_count: int | None
    avatar_url: str | None = None


@dataclass(frozen=True, slots=True)
class LoadedCatalog:
    categories: tuple[SourceCatalogCategory, ...]
    items: tuple[RawCatalogEntry, ...]


def load_catalog_from_path(path: Path = CATALOG_PATH) -> LoadedCatalog:
    """Загружает и проверяет каталог против правил parse_source_input."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    categories: list[SourceCatalogCategory] = []
    for cat in raw.get("categories", []):
        slug = cast(CatalogCategorySlug, str(cat["slug"]))
        categories.append(SourceCatalogCategory(slug=slug, title=str(cat["title"])))

    valid_slugs = {cat.slug for cat in categories}
    items: list[RawCatalogEntry] = []
    seen_keys: set[tuple[SourceType, str]] = set()
    for entry in raw.get("items", []):
        platform = SourceType(str(entry["platform"]))
        canonical_url = str(entry["canonical_url"]).strip()
        title = str(entry["title"]).strip()
        subtitle = str(entry["subtitle"]).strip() if entry.get("subtitle") else None
        category = str(entry["category"]).strip() if entry.get("category") else None
        subscribers_count = entry.get("subscribers_count")
        avatar_url = str(entry["avatar_url"]).strip() if entry.get("avatar_url") else None
        if avatar_url and not avatar_url.startswith("https://"):
            avatar_url = None
        if category and category not in valid_slugs:
            raise ValueError(f"Неизвестная категория каталога: {category!r}")

        parsed = parse_source_input(canonical_url, expected_platform=platform)
        if parsed.platform is not platform:
            raise ValueError(f"Платформа не совпадает для {canonical_url!r}")

        canonical_external_id = parsed.external_id
        dedup_key = (platform, canonical_external_id.lower())
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        items.append(
            RawCatalogEntry(
                platform=platform,
                external_id=canonical_external_id,
                canonical_url=parsed.canonical_url,
                title=title,
                subtitle=subtitle,
                category=category,
                subscribers_count=int(subscribers_count) if subscribers_count is not None else None,
                avatar_url=avatar_url,
            )
        )

    return LoadedCatalog(categories=tuple(categories), items=tuple(items))


@lru_cache(maxsize=1)
def get_catalog() -> LoadedCatalog:
    """Возвращает кэшированный курированный каталог."""
    return load_catalog_from_path(CATALOG_PATH)


def list_catalog_entries(
    platform: SourceType,
    *,
    category: str | None = None,
) -> list[RawCatalogEntry]:
    """Возвращает записи каталога для платформы и опциональной категории."""
    catalog = get_catalog()
    norm_category = category.strip().lower() if category else None
    result: list[RawCatalogEntry] = []
    for item in catalog.items:
        if item.platform is not platform:
            continue
        if norm_category and (item.category or "").lower() != norm_category:
            continue
        result.append(item)
    return result


def filter_catalog_entries(
    platform: SourceType,
    query: str,
    *,
    limit: int = 15,
) -> list[RawCatalogEntry]:
    """Локально фильтрует курированный каталог по названию, external_id и подписи."""
    norm = query.strip().lower()
    entries = list_catalog_entries(platform)
    if not norm:
        return entries[:limit]
    matched: list[RawCatalogEntry] = []
    for item in entries:
        haystack = " ".join(
            part for part in (item.title, item.external_id, item.subtitle or "") if part
        ).lower()
        if norm in haystack:
            matched.append(item)
            if len(matched) >= limit:
                break
    return matched


__all__ = [
    "CATALOG_PATH",
    "LoadedCatalog",
    "Literal",
    "RawCatalogEntry",
    "filter_catalog_entries",
    "get_catalog",
    "list_catalog_entries",
    "load_catalog_from_path",
]
