"""Экспорт и импорт снимков демо-ленты (JSON v2 + обратная совместимость с v1)."""

from __future__ import annotations

import json
import logging
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from app.connectors.habr.client import HabrClient
from app.core.config import get_settings
from app.db.introspect import has_column
from app.models import (
    ClusterItem,
    CommunityOpinionSummary,
    ContentCluster,
    FeedItem,
    FeedItemImage,
    ProcessingStatus,
    Source,
    SourceComment,
    SourceType,
    User,
    UserSource,
)
from app.storage import STORAGE_KEY_PATTERN, LocalMediaStorage

logger = logging.getLogger(__name__)

SNAPSHOT_VERSION = 2


@dataclass(frozen=True, slots=True)
class ExportStats:
    """Счётчики экспортированных сущностей снимка."""

    sources: int = 0
    feed_items: int = 0
    clusters: int = 0
    comments: int = 0
    community_opinions: int = 0
    images: int = 0
    media_files_copied: int = 0


@dataclass(frozen=True, slots=True)
class ImportStats:
    """Счётчики импортированных (новых) сущностей снимка."""

    format_version: int = SNAPSHOT_VERSION
    sources_added: int = 0
    feed_items_added: int = 0
    clusters_added: int = 0
    comments_added: int = 0
    community_opinions_added: int = 0
    images_added: int = 0
    images_skipped_missing_media: int = 0


def _source_key(source_type: SourceType, external_id: str | None, canonical_url: str) -> str:
    if external_id:
        return f"{source_type.value}:{external_id}"
    return f"{source_type.value}:url:{canonical_url}"


def _format_dt(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def _parse_dt(value: str | None, *, aware: bool) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if aware:
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    if parsed.tzinfo is not None:
        return parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


def _is_valid_storage_key(storage_key: Any) -> bool:
    return (
        isinstance(storage_key, str)
        and "\n" not in storage_key
        and "\r" not in storage_key
        and STORAGE_KEY_PATTERN.fullmatch(storage_key) is not None
    )


def _resolve_storage(storage_dir: str | Path | None) -> LocalMediaStorage:
    root = storage_dir if storage_dir is not None else get_settings().resolved_media_storage_dir
    return LocalMediaStorage(root)


def export_demo_snapshot(
    db: Session,
    *,
    user_id: int,
    snapshot_path: Path,
    media_dir: Path | None = None,
    storage_dir: str | Path | None = None,
) -> ExportStats:
    """Экспортировать состояние ленты пользователя в JSON-снимок v2.

    Если задан ``media_dir`` (локальный кэш), копирует доступные файлы изображений
    из ``LocalMediaStorage(storage_dir)`` в ``media_dir/<storage_key>``.
    Если ``media_dir is None`` (экспорт в репозиторий), сохраняет только метаданные.
    """
    sources = list(
        db.scalars(
            select(Source)
            .join(UserSource, UserSource.source_id == Source.id)
            .where(UserSource.user_id == user_id, UserSource.enabled.is_(True))
            .order_by(Source.id)
        ).all()
    )
    source_ids = [source.id for source in sources]
    source_key_by_id: dict[int, str] = {
        source.id: _source_key(source.type, source.external_id, source.canonical_url)
        for source in sources
    }

    sources_payload = [
        {
            "key": source_key_by_id[source.id],
            "type": source.type.value,
            "name": source.name,
            "canonical_url": source.canonical_url,
            "external_id": source.external_id,
            "last_synced_at": _format_dt(source.last_synced_at),
        }
        for source in sources
    ]

    feed_items: list[FeedItem] = []
    if source_ids:
        feed_items = list(
            db.scalars(
                select(FeedItem)
                .where(FeedItem.source_id.in_(source_ids))
                .order_by(FeedItem.id)
            ).all()
        )
    item_ids = [item.id for item in feed_items]
    item_ref_by_id: dict[int, tuple[str, str]] = {
        item.id: (source_key_by_id[item.source_id], item.external_id) for item in feed_items
    }

    feed_items_payload = [
        {
            "source_key": source_key_by_id[item.source_id],
            "external_id": item.external_id,
            "title": item.title,
            "body_text": item.body_text,
            "original_url": item.original_url,
            "author": item.author,
            "published_at": _format_dt(item.published_at),
            "collected_at": _format_dt(item.collected_at),
            "raw_payload": item.raw_payload,
            "extracted_entities": item.extracted_entities,
            "content_hash": item.content_hash,
            "summary": item.summary,
            "importance_score": item.importance_score,
            "ai_metadata": item.ai_metadata,
            "processing_status": item.processing_status.value,
            "comment_refresh_stage": item.comment_refresh_stage,
            "last_comments_synced_at": _format_dt(item.last_comments_synced_at),
        }
        for item in feed_items
    ]

    clusters_payload: list[dict[str, Any]] = []
    cluster_key_by_id: dict[int, str] = {}
    if item_ids:
        cluster_links = list(
            db.scalars(
                select(ClusterItem)
                .where(ClusterItem.feed_item_id.in_(item_ids))
                .order_by(ClusterItem.cluster_id, ClusterItem.id)
            ).all()
        )
        cluster_ids = sorted({link.cluster_id for link in cluster_links})
        if cluster_ids:
            clusters = list(
                db.scalars(
                    select(ContentCluster)
                    .where(ContentCluster.id.in_(cluster_ids))
                    .order_by(ContentCluster.id)
                ).all()
            )
            links_by_cluster: dict[int, list[ClusterItem]] = {}
            for link in cluster_links:
                links_by_cluster.setdefault(link.cluster_id, []).append(link)

            for index, cluster in enumerate(clusters):
                key = f"cluster:{index}"
                cluster_key_by_id[cluster.id] = key
                members = [
                    {
                        "source_key": item_ref_by_id[link.feed_item_id][0],
                        "external_id": item_ref_by_id[link.feed_item_id][1],
                        "is_primary": bool(link.is_primary),
                    }
                    for link in links_by_cluster.get(cluster.id, [])
                    if link.feed_item_id in item_ref_by_id
                ]
                if not members:
                    continue
                clusters_payload.append(
                    {
                        "key": key,
                        "title": cluster.title,
                        "summary": cluster.summary,
                        "importance_score": cluster.importance_score,
                        "ai_metadata": cluster.ai_metadata,
                        "items": members,
                    }
                )

    comments_payload: list[dict[str, Any]] = []
    if item_ids:
        comments = list(
            db.scalars(
                select(SourceComment)
                .where(SourceComment.feed_item_id.in_(item_ids))
                .order_by(SourceComment.feed_item_id, SourceComment.id)
            ).all()
        )
        for comment in comments:
            src_key, item_ext_id = item_ref_by_id[comment.feed_item_id]
            comments_payload.append(
                {
                    "source_key": src_key,
                    "feed_item_external_id": item_ext_id,
                    "external_id": comment.external_id,
                    "parent_external_id": comment.parent_external_id,
                    "reply_depth": comment.reply_depth,
                    "author_label": comment.author_label,
                    "body_text": comment.body_text,
                    "score": comment.score,
                    "selection_bucket": comment.selection_bucket,
                    "published_at": _format_dt(comment.published_at),
                }
            )

    opinions_payload: list[dict[str, Any]] = []
    exported_cluster_ids = list(cluster_key_by_id.keys())
    if item_ids or exported_cluster_ids:
        opinions: list[CommunityOpinionSummary] = []
        if item_ids:
            opinions.extend(
                db.scalars(
                    select(CommunityOpinionSummary)
                    .where(
                        CommunityOpinionSummary.target_kind == "feed_item",
                        CommunityOpinionSummary.feed_item_id.in_(item_ids),
                    )
                    .order_by(CommunityOpinionSummary.id)
                ).all()
            )
        if exported_cluster_ids:
            opinions.extend(
                db.scalars(
                    select(CommunityOpinionSummary)
                    .where(
                        CommunityOpinionSummary.target_kind == "cluster",
                        CommunityOpinionSummary.cluster_id.in_(exported_cluster_ids),
                    )
                    .order_by(CommunityOpinionSummary.id)
                ).all()
            )
        for opinion in opinions:
            if opinion.target_kind == "feed_item" and opinion.feed_item_id in item_ref_by_id:
                src_key, item_ext_id = item_ref_by_id[opinion.feed_item_id]
                opinions_payload.append(
                    {
                        "target_kind": "feed_item",
                        "source_key": src_key,
                        "feed_item_external_id": item_ext_id,
                        "cluster_key": None,
                        "summary_text": opinion.summary_text,
                        "comment_count": opinion.comment_count,
                        "input_fingerprint": opinion.input_fingerprint,
                        "model_name": opinion.model_name,
                        "generated_at": _format_dt(opinion.generated_at),
                        "updated_at": _format_dt(opinion.updated_at),
                    }
                )
            elif opinion.target_kind == "cluster" and opinion.cluster_id in cluster_key_by_id:
                opinions_payload.append(
                    {
                        "target_kind": "cluster",
                        "source_key": None,
                        "feed_item_external_id": None,
                        "cluster_key": cluster_key_by_id[opinion.cluster_id],
                        "summary_text": opinion.summary_text,
                        "comment_count": opinion.comment_count,
                        "input_fingerprint": opinion.input_fingerprint,
                        "model_name": opinion.model_name,
                        "generated_at": _format_dt(opinion.generated_at),
                        "updated_at": _format_dt(opinion.updated_at),
                    }
                )

    images_payload: list[dict[str, Any]] = []
    media_files_copied = 0
    if item_ids:
        has_image_caption = has_column(db, "feed_item_images", "caption")
        img_stmt = (
            select(FeedItemImage)
            .where(FeedItemImage.feed_item_id.in_(item_ids))
            .order_by(FeedItemImage.feed_item_id, FeedItemImage.position)
        )
        if not has_image_caption:
            img_stmt = img_stmt.options(defer(FeedItemImage.caption))
        images = list(db.scalars(img_stmt).all())
        storage = _resolve_storage(storage_dir) if media_dir is not None else None
        if media_dir is not None:
            media_dir.mkdir(parents=True, exist_ok=True)
        for image in images:
            src_key, item_ext_id = item_ref_by_id[image.feed_item_id]
            images_payload.append(
                {
                    "source_key": src_key,
                    "feed_item_external_id": item_ext_id,
                    "storage_key": image.storage_key,
                    "mime_type": image.mime_type,
                    "size_bytes": image.size_bytes,
                    "width": image.width,
                    "height": image.height,
                    "position": image.position,
                    "is_primary": bool(image.is_primary),
                    "source_url": image.source_url,
                    "sha256": image.sha256,
                    "caption": image.caption if has_image_caption else None,
                }
            )
            if media_dir is not None and storage is not None:
                if not _is_valid_storage_key(image.storage_key):
                    logger.warning(
                        "Пропуск копирования медиафайла с некорректным ключом: %s",
                        image.storage_key,
                    )
                    continue
                raw_bytes = storage.read(image.storage_key)
                if raw_bytes is None:
                    logger.warning(
                        "Медиафайл отсутствует в хранилище и не скопирован в кэш: %s",
                        image.storage_key,
                    )
                    continue
                target_file = media_dir / image.storage_key
                target_file.write_bytes(raw_bytes)
                media_files_copied += 1

    snapshot_doc = {
        "version": SNAPSHOT_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "sources": sources_payload,
        "feed_items": feed_items_payload,
        "clusters": clusters_payload,
        "comments": comments_payload,
        "community_opinions": opinions_payload,
        "images": images_payload,
    }
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot_path.write_text(
        json.dumps(snapshot_doc, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    return ExportStats(
        sources=len(sources_payload),
        feed_items=len(feed_items_payload),
        clusters=len(clusters_payload),
        comments=len(comments_payload),
        community_opinions=len(opinions_payload),
        images=len(images_payload),
        media_files_copied=media_files_copied,
    )


def import_demo_snapshot(
    db: Session,
    *,
    user: User,
    snapshot_path: Path,
    media_dir: Path | None = None,
    storage_dir: str | Path | None = None,
) -> ImportStats:
    """Идемпотентно импортировать снимок демо-ленты (v2 или устаревший список v1)."""
    payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        return _import_legacy_v1(db, user=user, items_data=payload)
    if not isinstance(payload, dict) or payload.get("version") != SNAPSHOT_VERSION:
        raise ValueError(f"Неподдерживаемый формат снимка: {snapshot_path}")
    return _import_v2(
        db,
        user=user,
        payload=payload,
        media_dir=media_dir,
        storage_dir=storage_dir,
    )


def _ensure_user_source(db: Session, *, user_id: int, source_id: int) -> None:
    link = db.scalar(
        select(UserSource).where(
            UserSource.user_id == user_id,
            UserSource.source_id == source_id,
        )
    )
    if link is None:
        db.add(UserSource(user_id=user_id, source_id=source_id, enabled=True))
    elif not link.enabled:
        link.enabled = True


def _import_legacy_v1(db: Session, *, user: User, items_data: list[dict[str, Any]]) -> ImportStats:
    source = db.scalar(
        select(Source).where(
            Source.type == SourceType.HABR,
            Source.canonical_url == HabrClient.RSS_URL,
            Source.external_id == "habr:articles",
        )
    )
    sources_added = 0
    if source is None:
        source = Source(
            type=SourceType.HABR,
            name="Habr",
            canonical_url=HabrClient.RSS_URL,
            external_id="habr:articles",
        )
        db.add(source)
        db.flush()
        sources_added = 1

    _ensure_user_source(db, user_id=user.id, source_id=source.id)

    items_added = 0
    for row in items_data:
        exists = db.scalar(
            select(FeedItem).where(
                FeedItem.source_id == source.id,
                FeedItem.external_id == row["external_id"],
            )
        )
        if exists is not None:
            continue

        published_at = _parse_dt(row.get("published_at"), aware=False) or datetime.now(
            UTC
        ).replace(tzinfo=None)
        body_text = row.get("body_text") or ""
        summary = row.get("summary")
        if not summary and body_text:
            clean = " ".join(body_text.split())
            summary = (clean[:220].rstrip() + "…") if len(clean) > 220 else clean

        db.add(
            FeedItem(
                source_id=source.id,
                external_id=row["external_id"],
                title=row.get("title"),
                summary=summary,
                body_text=body_text,
                original_url=row["original_url"],
                author=row.get("author"),
                published_at=published_at,
                processing_status=ProcessingStatus.PROCESSED,
                raw_payload={},
            )
        )
        items_added += 1

    db.flush()
    return ImportStats(
        format_version=1,
        sources_added=sources_added,
        feed_items_added=items_added,
    )


def _find_or_create_source(
    db: Session,
    *,
    source_type: SourceType,
    name: str,
    canonical_url: str,
    external_id: str | None,
    last_synced_at: datetime | None,
) -> tuple[Source, bool]:
    existing: Source | None = None
    if external_id is not None:
        existing = db.scalar(
            select(Source).where(
                Source.type == source_type,
                Source.external_id == external_id,
            )
        )
    if existing is None:
        existing = db.scalar(
            select(Source).where(
                Source.type == source_type,
                Source.canonical_url == canonical_url,
            )
        )
    if existing is not None:
        return existing, False

    created = Source(
        type=source_type,
        name=name,
        canonical_url=canonical_url,
        external_id=external_id,
        last_synced_at=last_synced_at,
    )
    db.add(created)
    db.flush()
    return created, True


def _import_v2(
    db: Session,
    *,
    user: User,
    payload: dict[str, Any],
    media_dir: Path | None,
    storage_dir: str | Path | None,
) -> ImportStats:
    sources_added = 0
    source_id_by_key: dict[str, int] = {}

    for row in payload.get("sources") or []:
        source_type = SourceType(row["type"])
        key = row.get("key") or _source_key(
            source_type, row.get("external_id"), row["canonical_url"]
        )
        source, created = _find_or_create_source(
            db,
            source_type=source_type,
            name=row["name"],
            canonical_url=row["canonical_url"],
            external_id=row.get("external_id"),
            last_synced_at=_parse_dt(row.get("last_synced_at"), aware=False),
        )
        if created:
            sources_added += 1
        _ensure_user_source(db, user_id=user.id, source_id=source.id)
        source_id_by_key[key] = source.id

    feed_items_added = 0
    item_id_by_ref: dict[tuple[str, str], int] = {}

    for row in payload.get("feed_items") or []:
        source_key = row["source_key"]
        source_id = source_id_by_key.get(source_key)
        if source_id is None:
            continue
        external_id = row["external_id"]
        existing_item = db.scalar(
            select(FeedItem).where(
                FeedItem.source_id == source_id,
                FeedItem.external_id == external_id,
            )
        )
        if existing_item is not None:
            item_id_by_ref[(source_key, external_id)] = existing_item.id
            continue

        status_raw = row.get("processing_status") or ProcessingStatus.PROCESSED.value
        item = FeedItem(
            source_id=source_id,
            external_id=external_id,
            title=row.get("title"),
            body_text=row.get("body_text") or "",
            original_url=row["original_url"],
            author=row.get("author"),
            published_at=_parse_dt(row.get("published_at"), aware=False),
            collected_at=_parse_dt(row.get("collected_at"), aware=False)
            or datetime.now(UTC).replace(tzinfo=None),
            raw_payload=row.get("raw_payload"),
            extracted_entities=row.get("extracted_entities"),
            content_hash=row.get("content_hash"),
            summary=row.get("summary"),
            importance_score=row.get("importance_score"),
            ai_metadata=row.get("ai_metadata"),
            processing_status=ProcessingStatus(status_raw),
            comment_refresh_stage=int(row.get("comment_refresh_stage") or 0),
            last_comments_synced_at=_parse_dt(row.get("last_comments_synced_at"), aware=True),
        )
        db.add(item)
        db.flush()
        item_id_by_ref[(source_key, external_id)] = item.id
        feed_items_added += 1

    clusters_added = 0
    cluster_id_by_key: dict[str, int] = {}

    for row in payload.get("clusters") or []:
        cluster_key = row["key"]
        resolved_members: list[tuple[int, bool]] = []
        for member in row.get("items") or []:
            item_id = item_id_by_ref.get((member["source_key"], member["external_id"]))
            if item_id is not None:
                resolved_members.append((item_id, bool(member.get("is_primary", False))))
        if not resolved_members:
            continue

        member_ids = [member_id for member_id, _ in resolved_members]
        existing_links = list(
            db.scalars(select(ClusterItem).where(ClusterItem.feed_item_id.in_(member_ids))).all()
        )
        if existing_links:
            cluster_id = existing_links[0].cluster_id
            cluster_id_by_key[cluster_key] = cluster_id
            already_linked_ids = {link.feed_item_id for link in existing_links}
            has_primary = (
                db.scalar(
                    select(ClusterItem.id).where(
                        ClusterItem.cluster_id == cluster_id,
                        ClusterItem.is_primary.is_(True),
                    )
                )
                is not None
            )
            for item_id, is_primary in resolved_members:
                if item_id in already_linked_ids:
                    continue
                use_primary = is_primary and not has_primary
                if use_primary:
                    has_primary = True
                db.add(
                    ClusterItem(
                        cluster_id=cluster_id,
                        feed_item_id=item_id,
                        is_primary=use_primary,
                    )
                )
            db.flush()
            continue

        cluster = ContentCluster(
            title=row.get("title"),
            summary=row.get("summary"),
            importance_score=row.get("importance_score"),
            ai_metadata=row.get("ai_metadata"),
        )
        db.add(cluster)
        db.flush()
        cluster_id_by_key[cluster_key] = cluster.id
        clusters_added += 1

        has_primary = False
        for item_id, is_primary in resolved_members:
            use_primary = is_primary and not has_primary
            if use_primary:
                has_primary = True
            db.add(
                ClusterItem(
                    cluster_id=cluster.id,
                    feed_item_id=item_id,
                    is_primary=use_primary,
                )
            )
        db.flush()

    comments_added = 0
    for row in payload.get("comments") or []:
        item_id = item_id_by_ref.get((row["source_key"], row["feed_item_external_id"]))
        if item_id is None:
            continue
        exists = db.scalar(
            select(SourceComment.id).where(
                SourceComment.feed_item_id == item_id,
                SourceComment.external_id == row["external_id"],
            )
        )
        if exists is not None:
            continue
        db.add(
            SourceComment(
                feed_item_id=item_id,
                external_id=row["external_id"],
                parent_external_id=row.get("parent_external_id"),
                reply_depth=int(row.get("reply_depth") or 0),
                author_label=row.get("author_label"),
                body_text=row["body_text"],
                score=row.get("score"),
                selection_bucket=row.get("selection_bucket") or "latest",
                published_at=_parse_dt(row.get("published_at"), aware=True),
            )
        )
        comments_added += 1
    db.flush()

    opinions_added = 0
    for row in payload.get("community_opinions") or []:
        target_kind = row["target_kind"]
        now_utc = datetime.now(UTC)
        generated_at = _parse_dt(row.get("generated_at"), aware=True) or now_utc
        updated_at = _parse_dt(row.get("updated_at"), aware=True) or generated_at

        if target_kind == "feed_item":
            item_id = item_id_by_ref.get((row["source_key"], row["feed_item_external_id"]))
            if item_id is None:
                continue
            exists = db.scalar(
                select(CommunityOpinionSummary.id).where(
                    CommunityOpinionSummary.feed_item_id == item_id
                )
            )
            if exists is not None:
                continue
            db.add(
                CommunityOpinionSummary(
                    target_kind="feed_item",
                    feed_item_id=item_id,
                    cluster_id=None,
                    summary_text=row["summary_text"],
                    comment_count=int(row["comment_count"]),
                    input_fingerprint=row["input_fingerprint"],
                    model_name=row.get("model_name"),
                    generated_at=generated_at,
                    updated_at=updated_at,
                )
            )
            opinions_added += 1
        elif target_kind == "cluster":
            cluster_id = cluster_id_by_key.get(row.get("cluster_key") or "")
            if cluster_id is None:
                continue
            exists = db.scalar(
                select(CommunityOpinionSummary.id).where(
                    CommunityOpinionSummary.cluster_id == cluster_id
                )
            )
            if exists is not None:
                continue
            db.add(
                CommunityOpinionSummary(
                    target_kind="cluster",
                    feed_item_id=None,
                    cluster_id=cluster_id,
                    summary_text=row["summary_text"],
                    comment_count=int(row["comment_count"]),
                    input_fingerprint=row["input_fingerprint"],
                    model_name=row.get("model_name"),
                    generated_at=generated_at,
                    updated_at=updated_at,
                )
            )
            opinions_added += 1
    db.flush()

    images_added = 0
    images_skipped_missing_media = 0
    image_rows = payload.get("images") or []
    if image_rows:
        storage = _resolve_storage(storage_dir)
        for row in image_rows:
            item_id = item_id_by_ref.get((row["source_key"], row["feed_item_external_id"]))
            if item_id is None:
                continue
            storage_key = row.get("storage_key")
            if not _is_valid_storage_key(storage_key):
                images_skipped_missing_media += 1
                continue

            if (
                db.scalar(
                    select(FeedItemImage.id).where(FeedItemImage.storage_key == storage_key)
                )
                is not None
            ):
                continue

            sha256 = row.get("sha256")
            if (
                sha256
                and db.scalar(
                    select(FeedItemImage.id).where(
                        FeedItemImage.feed_item_id == item_id,
                        FeedItemImage.sha256 == sha256,
                    )
                )
                is not None
            ):
                continue

            if not storage.exists(storage_key):
                cached_file = (media_dir / storage_key) if media_dir is not None else None
                if cached_file is not None and cached_file.is_file():
                    storage.root_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(cached_file, storage.root_dir / storage_key)
                else:
                    images_skipped_missing_media += 1
                    continue

            is_primary = bool(row.get("is_primary", False))
            if is_primary:
                already_has_primary = (
                    db.scalar(
                        select(FeedItemImage.id).where(
                            FeedItemImage.feed_item_id == item_id,
                            FeedItemImage.is_primary.is_(True),
                        )
                    )
                    is not None
                )
                if already_has_primary:
                    is_primary = False

            raw_caption = row.get("caption")
            caption = raw_caption if isinstance(raw_caption, str) else None
            db.add(
                FeedItemImage(
                    feed_item_id=item_id,
                    storage_key=storage_key,
                    mime_type=row["mime_type"],
                    size_bytes=int(row["size_bytes"]),
                    width=row.get("width"),
                    height=row.get("height"),
                    position=int(row.get("position") or 0),
                    is_primary=is_primary,
                    source_url=row.get("source_url"),
                    sha256=sha256,
                    caption=caption,
                )
            )
            images_added += 1
        db.flush()

    return ImportStats(
        format_version=SNAPSHOT_VERSION,
        sources_added=sources_added,
        feed_items_added=feed_items_added,
        clusters_added=clusters_added,
        comments_added=comments_added,
        community_opinions_added=opinions_added,
        images_added=images_added,
        images_skipped_missing_media=images_skipped_missing_media,
    )
