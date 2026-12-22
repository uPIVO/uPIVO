"""Write story clusters. feed_items rows are left in place."""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai.repository import ContentUnitAnalysisRepository
from app.clustering.cluster import (
    AssignedCluster,
    ClusterPlan,
    ClusterView,
    StoredCluster,
    StoryItem,
    assign_clusters,
    build_plans,
    cluster_views,
    stale_cluster_ids,
    unclustered_count,
)
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.enums import ProcessingStatus
from app.models.feed_item import FeedItem
from app.models.user_item_score import UserItemScore


def cluster_feed(
    session: Session,
    *,
    write: bool,
    protected_cluster_ids: Collection[int] = (),
) -> tuple[list[ClusterView], int]:
    """Read feed_items, plan stories, optionally upsert content_clusters.

    Caller commits. A dry run passes write=False and should roll back.
    """
    items, processing_item_ids = _load_items(session)
    existing = _load_clusters(session)
    processing_cluster_ids = {
        cluster.id
        for cluster in existing
        if any(member_id in processing_item_ids for member_id, _is_primary in cluster.members)
    }
    plans = build_plans(items)
    assigned = assign_clusters(existing, plans)
    if not write:
        cluster_ids = [slot.cluster_id for slot in assigned]
        return cluster_views(plans, items, cluster_ids), unclustered_count(plans, items)

    cluster_ids = _write(
        session,
        existing,
        assigned,
        protected_cluster_ids=protected_cluster_ids,
        processing_item_ids=processing_item_ids,
        processing_cluster_ids=processing_cluster_ids,
    )
    return cluster_views(plans, items, cluster_ids), unclustered_count(plans, items)


def _load_items(session: Session) -> tuple[list[StoryItem], frozenset[int]]:
    rows = session.scalars(
        select(FeedItem)
        .where(
            FeedItem.processing_status.in_(
                (
                    ProcessingStatus.NORMALIZED,
                    ProcessingStatus.PROCESSING,
                    ProcessingStatus.PROCESSED,
                )
            )
        )
        .order_by(FeedItem.id)
    ).all()
    processing_item_ids = frozenset(
        row.id for row in rows if row.processing_status is ProcessingStatus.PROCESSING
    )
    items = [
        StoryItem(
            id=row.id,
            title=row.title,
            body_text=row.body_text,
            content_hash=row.content_hash,
            published_at=row.published_at,
        )
        for row in rows
    ]
    return items, processing_item_ids


def _load_clusters(session: Session) -> list[StoredCluster]:
    clusters = session.scalars(select(ContentCluster).order_by(ContentCluster.id)).all()
    links = session.scalars(select(ClusterItem)).all()
    members: dict[int, list[tuple[int, bool]]] = {cluster.id: [] for cluster in clusters}
    for link in links:
        members.setdefault(link.cluster_id, []).append((link.feed_item_id, link.is_primary))
    return [
        StoredCluster(
            id=cluster.id,
            title=cluster.title,
            summary=cluster.summary,
            members=tuple(sorted(members.get(cluster.id, []))),
        )
        for cluster in clusters
    ]


def _write(
    session: Session,
    existing: list[StoredCluster],
    assigned: list[AssignedCluster],
    *,
    protected_cluster_ids: Collection[int] = (),
    processing_item_ids: frozenset[int] = frozenset(),
    processing_cluster_ids: set[int] | None = None,
) -> list[int | None]:
    active_processing_clusters = processing_cluster_ids or set()
    # Защищаем кластеры с PROCESSING-участниками и отложенные overflow-кластеры от удаления.
    protected = set(protected_cluster_ids) | active_processing_clusters
    stale = sorted(cid for cid in stale_cluster_ids(existing, assigned) if cid not in protected)
    # Запись состава и AI-сохранение используют один lock родительского кластера.
    stale_rows = [
        session.get(ContentCluster, cluster_id, with_for_update=True, populate_existing=True)
        for cluster_id in stale
    ]
    if stale:
        links = session.scalars(select(ClusterItem).where(ClusterItem.cluster_id.in_(stale))).all()
        member_ids = sorted({link.feed_item_id for link in links})
        if member_ids:
            session.scalars(
                select(FeedItem)
                .where(FeedItem.id.in_(member_ids))
                .order_by(FeedItem.id)
                .with_for_update()
            ).all()
        for link in links:
            session.delete(link)
        session.flush()
        for row in stale_rows:
            if row is not None:
                session.delete(row)
        # Персональные результаты удаляются FK ON DELETE CASCADE.
        session.flush()

    repository = ContentUnitAnalysisRepository()
    cluster_ids: list[int | None] = []
    for slot in assigned:
        if slot.cluster_id is None:
            if any(mid in processing_item_ids for mid in slot.plan.member_ids):
                # Не оборачиваем активный одиночный PROCESSING-элемент в новый кластер,
                # чтобы не сорвать сохранение его воркера; дубли откладываем в PENDING.
                _defer_inflight_duplicates(
                    session,
                    slot.plan.member_ids,
                    existing_ids=frozenset(),
                    processing_item_ids=processing_item_ids,
                )
                cluster_ids.append(None)
                continue
            promoted_cluster_id = _try_promote_processed_singleton(session, slot.plan)
            if promoted_cluster_id is not None:
                cluster_ids.append(promoted_cluster_id)
                continue
            row = ContentCluster(title=slot.plan.title, summary=None)
            session.add(row)
            session.flush()
            cluster_id = row.id
            _sync_members(session, cluster_id, slot.plan)
        else:
            row = session.get(
                ContentCluster, slot.cluster_id, with_for_update=True, populate_existing=True
            )
            if row is None:
                raise RuntimeError(f"Кластер {slot.cluster_id} исчез во время сохранения.")
            if row.summary is not None:
                # Сохраняем готовое саммари и оценки кластера при позднем добавлении дублей.
                _attach_late_members_preserving_cluster(session, row.id, slot.plan)
            elif row.id in active_processing_clusters:
                # Не меняем состав, title или primary кластера в PROCESSING, чтобы его
                # воркер не получил stale_candidate; поздние дубли откладываем в PENDING.
                links = session.scalars(
                    select(ClusterItem.feed_item_id).where(ClusterItem.cluster_id == row.id)
                ).all()
                _defer_inflight_duplicates(
                    session,
                    slot.plan.member_ids,
                    existing_ids=frozenset(links),
                    processing_item_ids=processing_item_ids,
                )
            else:
                if row.title != slot.plan.title:
                    repository.invalidate_target(session, kind="cluster", unit_id=row.id)
                    row.title = slot.plan.title
                _sync_members(session, row.id, slot.plan)
            cluster_id = slot.cluster_id
        cluster_ids.append(cluster_id)
    return cluster_ids


def _defer_inflight_duplicates(
    session: Session,
    member_ids: tuple[int, ...],
    *,
    existing_ids: frozenset[int],
    processing_item_ids: frozenset[int],
) -> None:
    """Переводит поздние необработанные дубли в PENDING, не трогая PROCESSING-воркер."""
    candidate_ids = sorted(set(member_ids) - existing_ids - processing_item_ids)
    if not candidate_ids:
        return
    session.execute(
        update(FeedItem)
        .where(
            FeedItem.id.in_(candidate_ids),
            FeedItem.processing_status == ProcessingStatus.NORMALIZED,
            FeedItem.summary.is_(None),
        )
        .values(processing_status=ProcessingStatus.PENDING)
    )
    session.flush()


def _attach_late_members_preserving_cluster(
    session: Session,
    cluster_id: int,
    plan: ClusterPlan,
) -> None:
    """Добавляет поздние публикации в уже обработанный кластер без сброса его ИИ-полей."""
    links = session.scalars(select(ClusterItem).where(ClusterItem.cluster_id == cluster_id)).all()
    existing_ids = {link.feed_item_id for link in links}
    new_ids = sorted(set(plan.member_ids) - existing_ids)
    if not new_ids:
        return
    locked_items = session.scalars(
        select(FeedItem)
        .where(FeedItem.id.in_(sorted(existing_ids | set(new_ids))))
        .order_by(FeedItem.id)
        .with_for_update()
    ).all()
    items_by_id = {item.id: item for item in locked_items}
    for feed_item_id in new_ids:
        session.add(
            ClusterItem(
                cluster_id=cluster_id,
                feed_item_id=feed_item_id,
                is_primary=False,
            )
        )
        item = items_by_id.get(feed_item_id)
        if item is not None and item.processing_status != ProcessingStatus.PROCESSED:
            item.processing_status = ProcessingStatus.PROCESSED


def _try_promote_processed_singleton(session: Session, plan: ClusterPlan) -> int | None:
    """Создаёт кластер на базе уже обработанной одиночной статьи без повторного вызова ИИ."""
    member_rows = session.scalars(
        select(FeedItem)
        .where(FeedItem.id.in_(sorted(plan.member_ids)))
        .order_by(FeedItem.id)
        .with_for_update()
    ).all()
    processed_candidates = [
        item
        for item in member_rows
        if item.processing_status == ProcessingStatus.PROCESSED and item.summary is not None
    ]
    if not processed_candidates:
        return None
    promoted = next(
        (item for item in processed_candidates if item.id == plan.primary_id),
        max(processed_candidates, key=lambda item: (len(item.body_text or ""), -item.id)),
    )
    cluster = ContentCluster(
        title=promoted.title if promoted.title is not None else plan.title,
        summary=promoted.summary,
        importance_score=promoted.importance_score,
        ai_metadata=dict(promoted.ai_metadata) if promoted.ai_metadata is not None else None,
    )
    session.add(cluster)
    session.flush()
    session.add(
        ClusterItem(
            cluster_id=cluster.id,
            feed_item_id=promoted.id,
            is_primary=True,
        )
    )
    for item in member_rows:
        if item.id == promoted.id:
            continue
        session.add(
            ClusterItem(
                cluster_id=cluster.id,
                feed_item_id=item.id,
                is_primary=False,
            )
        )
        if item.processing_status != ProcessingStatus.PROCESSED:
            item.processing_status = ProcessingStatus.PROCESSED
    _migrate_user_item_scores_to_cluster(
        session,
        feed_item_id=promoted.id,
        cluster_id=cluster.id,
    )
    return cluster.id


def _migrate_user_item_scores_to_cluster(
    session: Session,
    *,
    feed_item_id: int,
    cluster_id: int,
) -> None:
    """Атомарно переносит персональные оценки статьи на новый кластер без конфликтов UNIQUE."""
    existing_cluster_users = set(
        session.scalars(
            select(UserItemScore.user_id).where(UserItemScore.cluster_id == cluster_id)
        ).all()
    )
    scores = session.scalars(
        select(UserItemScore)
        .where(UserItemScore.feed_item_id == feed_item_id)
        .order_by(UserItemScore.id)
        .with_for_update()
    ).all()
    for score in scores:
        if score.user_id in existing_cluster_users:
            session.delete(score)
            continue
        score.cluster_id = cluster_id
        score.feed_item_id = None
        existing_cluster_users.add(score.user_id)
    session.flush()


def _sync_members(session: Session, cluster_id: int, plan: ClusterPlan) -> None:
    links = session.scalars(select(ClusterItem).where(ClusterItem.cluster_id == cluster_id)).all()
    by_feed = {link.feed_item_id: link for link in links}
    desired = {feed_item_id: feed_item_id == plan.primary_id for feed_item_id in plan.member_ids}
    # Блокируем и старых, и новых участников до изменения членства. Одиночное
    # AI-сохранение блокирует те же FeedItem перед проверкой отсутствия кластера.
    session.scalars(
        select(FeedItem)
        .where(FeedItem.id.in_(sorted(set(by_feed) | set(desired))))
        .order_by(FeedItem.id)
        .with_for_update()
    ).all()
    if {item_id: link.is_primary for item_id, link in by_feed.items()} != desired:
        repository = ContentUnitAnalysisRepository()
        repository.invalidate_target(session, kind="cluster", unit_id=cluster_id)
        for item_id in sorted(set(desired) - set(by_feed)):
            repository.invalidate_target(session, kind="feed_item", unit_id=item_id)
    needs_flush = False
    for feed_item_id, link in by_feed.items():
        if feed_item_id not in desired:
            session.delete(link)
            needs_flush = True
            continue
        if link.is_primary and not desired[feed_item_id]:
            link.is_primary = False
            needs_flush = True
    # Clear the old primary before promoting another row under the partial unique index.
    if needs_flush:
        session.flush()
    for feed_item_id, link in by_feed.items():
        if feed_item_id in desired and desired[feed_item_id] and not link.is_primary:
            link.is_primary = True
    for feed_item_id, is_primary in desired.items():
        if feed_item_id not in by_feed:
            session.add(
                ClusterItem(
                    cluster_id=cluster_id,
                    feed_item_id=feed_item_id,
                    is_primary=is_primary,
                )
            )
