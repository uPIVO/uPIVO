"""Business logic and database operations for user favorites."""

import logging

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from app.db.introspect import has_column, has_table
from app.models.content_cluster import ClusterItem, ContentCluster
from app.models.enums import FavoriteTargetType, ProcessingStatus
from app.models.favorite import Favorite
from app.models.feed_item import FeedItem
from app.models.folder import Folder
from app.models.source import Source
from app.models.user_source import UserSource
from app.schemas.favorites import (
    FavoriteCreateRequest,
    FavoriteItemResponse,
    FavoriteUpdateRequest,
    PaginatedFavoritesResponse,
)
from app.schemas.feed import FeedItemListItem, SourceBrief
from app.services.users import require_user
from app.utils.text import truncate_complete_sentences

logger = logging.getLogger(__name__)


class FavoriteItemNotFoundError(LookupError):
    """The favorite record does not exist for the specified user."""


class FavoriteFolderNotFoundError(LookupError):
    """The requested folder does not exist or does not belong to the user."""


class TargetContentUnavailableError(LookupError):
    """The target feed item or cluster does not exist or is not visible to the user."""


class FavoritesService:
    def __init__(self, db: Session):
        self.db = db

    def _has_folder_column(self) -> bool:
        return has_column(self.db, "favorites", "folder_id")

    def _resolve_folder_id(
        self, user_id: int, folder_id: int | None, has_folder_col: bool
    ) -> int | None:
        if folder_id is None:
            return None
        if not has_folder_col or not has_table(self.db, "folders"):
            raise FavoriteFolderNotFoundError(
                f"Folder {folder_id} not found for user {user_id}"
            )
        folder = self.db.scalar(
            select(Folder).where(Folder.id == folder_id, Folder.user_id == user_id)
        )
        if folder is None:
            raise FavoriteFolderNotFoundError(
                f"Folder {folder_id} not found for user {user_id}"
            )
        return folder.id

    def _reload_favorite(self, favorite_id: int, has_folder_col: bool) -> Favorite | None:
        stmt = select(Favorite).where(Favorite.id == favorite_id)
        if has_folder_col:
            stmt = stmt.options(undefer(Favorite.folder_id))
        return self.db.scalar(stmt)

    def check_feed_item_available(self, user_id: int, feed_item_id: int) -> FeedItem:
        """
        Check that the FeedItem exists, is normalized/processed,
        and its source is currently enabled in user_sources for this user.
        """
        query = (
            select(FeedItem)
            .join(
                UserSource,
                (UserSource.source_id == FeedItem.source_id)
                & (UserSource.user_id == user_id)
                & (UserSource.enabled.is_(True)),
            )
            .where(
                FeedItem.id == feed_item_id,
                FeedItem.processing_status.in_(
                    (ProcessingStatus.NORMALIZED, ProcessingStatus.PROCESSED)
                ),
            )
        )
        item = self.db.execute(query).scalar_one_or_none()
        if not item:
            raise TargetContentUnavailableError(
                f"FeedItem {feed_item_id} is unavailable or does not exist"
            )
        return item

    def check_cluster_available(self, user_id: int, cluster_id: int) -> ContentCluster:
        """
        Check that the ContentCluster exists and contains at least one
        feed item from an enabled source of this user with normalized/processed status.
        """
        query = (
            select(ContentCluster)
            .join(ClusterItem, ClusterItem.cluster_id == ContentCluster.id)
            .join(FeedItem, FeedItem.id == ClusterItem.feed_item_id)
            .join(
                UserSource,
                (UserSource.source_id == FeedItem.source_id)
                & (UserSource.user_id == user_id)
                & (UserSource.enabled.is_(True)),
            )
            .where(
                ContentCluster.id == cluster_id,
                FeedItem.processing_status.in_(
                    (ProcessingStatus.NORMALIZED, ProcessingStatus.PROCESSED)
                ),
            )
        )
        cluster = self.db.execute(query).first()
        if not cluster:
            raise TargetContentUnavailableError(
                f"ContentCluster {cluster_id} is unavailable or does not exist"
            )
        return cluster[0]

    def _find_favorite(
        self, user_id: int, target_type: FavoriteTargetType, target_id: int
    ) -> Favorite | None:
        """Find an existing favorite record for a user and target."""
        if target_type == FavoriteTargetType.FEED_ITEM:
            stmt = select(Favorite).where(
                Favorite.user_id == user_id,
                Favorite.target_type == FavoriteTargetType.FEED_ITEM,
                Favorite.feed_item_id == target_id,
            )
        else:
            stmt = select(Favorite).where(
                Favorite.user_id == user_id,
                Favorite.target_type == FavoriteTargetType.CLUSTER,
                Favorite.cluster_id == target_id,
            )
        if self._has_folder_column():
            stmt = stmt.options(undefer(Favorite.folder_id))
        return self.db.execute(stmt).scalar_one_or_none()

    def add_favorite(
        self, user_id: int, payload: FavoriteCreateRequest
    ) -> tuple[FavoriteItemResponse, bool]:
        """
        Save an item or cluster to favorites:
        - Validates parameters against contradictions.
        - Checks content availability per feed logic.
        - Handles concurrent duplicate requests without IntegrityError / HTTP 500.
        - If already saved, returns existing favorite with 200 without overwriting note.
        - If new, creates favorite and returns 201.
        Returns: (FavoriteItemResponse, is_new: bool)
        """
        require_user(self.db, user_id)

        target_type = payload.target_type
        target_id = payload.target_id
        if target_id is None:
            raise ValueError("Must provide either target_id, feed_item_id, or cluster_id")

        # Validate contradictory parameters
        if payload.feed_item_id is not None and payload.cluster_id is not None:
            raise ValueError(
                "Contradictory parameters: cannot specify both feed_item_id and cluster_id"
            )
        if payload.feed_item_id is not None and target_id != payload.feed_item_id:
            raise ValueError(
                f"Contradictory parameters: target_id ({target_id}) "
                f"and feed_item_id ({payload.feed_item_id}) must match"
            )
        if payload.cluster_id is not None and target_id != payload.cluster_id:
            raise ValueError(
                f"Contradictory parameters: target_id ({target_id}) "
                f"and cluster_id ({payload.cluster_id}) must match"
            )
        if target_type == FavoriteTargetType.FEED_ITEM and payload.cluster_id is not None:
            raise ValueError(
                "Contradictory parameters: cluster_id cannot be used "
                    "with target_type='feed_item'"
            )
        if target_type == FavoriteTargetType.CLUSTER and payload.feed_item_id is not None:
            raise ValueError(
                "Contradictory parameters: feed_item_id cannot be used "
                    "with target_type='cluster'"
            )

        # Check availability on creation
        if target_type == FavoriteTargetType.FEED_ITEM:
            self.check_feed_item_available(user_id, target_id)
        else:
            self.check_cluster_available(user_id, target_id)

        has_folder_col = self._has_folder_column()
        resolved_folder_id = (
            self._resolve_folder_id(user_id, payload.folder_id, has_folder_col)
            if payload.folder_id is not None
            else None
        )

        existing = self._find_favorite(user_id, target_type, target_id)
        if existing:
            # Idempotent: return existing without modifying note
            return self._build_favorite_response(existing, has_folder_col=has_folder_col), False

        # Support native ON CONFLICT for PostgreSQL if applicable
        dialect_name = getattr(getattr(self.db, "bind", None), "dialect", None)
        dialect_name = getattr(dialect_name, "name", "")

        if dialect_name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert as pg_insert

            index_elements = (
                [Favorite.user_id, Favorite.target_type, Favorite.feed_item_id]
                if target_type == FavoriteTargetType.FEED_ITEM
                else [Favorite.user_id, Favorite.target_type, Favorite.cluster_id]
            )
            values_dict: dict = {
                "user_id": user_id,
                "target_type": target_type,
                "feed_item_id": target_id if target_type == FavoriteTargetType.FEED_ITEM else None,
                "cluster_id": target_id if target_type == FavoriteTargetType.CLUSTER else None,
                "note": payload.note,
            }
            if has_folder_col:
                values_dict["folder_id"] = resolved_folder_id
            stmt = (
                pg_insert(Favorite)
                .values(**values_dict)
                .on_conflict_do_nothing(index_elements=index_elements)
                .returning(Favorite.id)
            )
            try:
                inserted_id = self.db.scalar(stmt)
                self.db.commit()
                if inserted_id is None:
                    # Concurrently saved by another request
                    existing = self._find_favorite(user_id, target_type, target_id)
                    if existing is None:
                        raise IntegrityError(
                            "Failed to retrieve existing favorite after conflict", None, None
                        )
                    return (
                        self._build_favorite_response(existing, has_folder_col=has_folder_col),
                        False,
                    )
                fav = self._reload_favorite(inserted_id, has_folder_col)
                if fav is None:
                    raise FavoriteItemNotFoundError(f"Favorite {inserted_id} not found")
                return self._build_favorite_response(fav, has_folder_col=has_folder_col), True
            except IntegrityError:
                self.db.rollback()
                existing = self._find_favorite(user_id, target_type, target_id)
                if existing:
                    return (
                        self._build_favorite_response(existing, has_folder_col=has_folder_col),
                        False,
                    )
                raise

        # Cross-dialect fallback (SQLite in tests, etc.) with savepoint concurrency guard
        fav_kwargs: dict = {
            "user_id": user_id,
            "target_type": target_type,
            "feed_item_id": target_id if target_type == FavoriteTargetType.FEED_ITEM else None,
            "cluster_id": target_id if target_type == FavoriteTargetType.CLUSTER else None,
            "note": payload.note,
        }
        if has_folder_col:
            fav_kwargs["folder_id"] = resolved_folder_id
        fav = Favorite(**fav_kwargs)
        try:
            with self.db.begin_nested():
                self.db.add(fav)
                self.db.flush()
            is_new = True
        except IntegrityError:
            if fav in self.db:
                self.db.expunge(fav)
            existing = self._find_favorite(user_id, target_type, target_id)
            if existing is None:
                raise
            fav = existing
            is_new = False

        self.db.commit()
        if has_folder_col:
            reloaded = self._reload_favorite(fav.id, has_folder_col)
            if reloaded is not None:
                fav = reloaded
        else:
            self.db.refresh(fav)
        return self._build_favorite_response(fav, has_folder_col=has_folder_col), is_new

    def get_user_favorites(
        self,
        user_id: int,
        limit: int = 20,
        offset: int = 0,
        *,
        folder_id: int | None = None,
        without_folder: bool = False,
    ) -> PaginatedFavoritesResponse:
        """List user's favorites in reverse chronological order (created_at DESC)."""
        require_user(self.db, user_id)

        has_folder_col = self._has_folder_column()
        if folder_id is not None and not has_folder_col:
            return PaginatedFavoritesResponse(items=[], total=0, limit=limit, offset=offset)

        base_query = select(Favorite).where(Favorite.user_id == user_id)
        if has_folder_col:
            if folder_id is not None:
                base_query = base_query.where(Favorite.folder_id == folder_id)
            elif without_folder:
                base_query = base_query.where(Favorite.folder_id.is_(None))
        # Total count
        total = len(self.db.execute(base_query).scalars().all())

        ordered_query = (
            base_query.order_by(Favorite.created_at.desc(), Favorite.id.desc())
            .offset(offset)
            .limit(limit)
        )
        if has_folder_col:
            ordered_query = ordered_query.options(undefer(Favorite.folder_id))
        rows = self.db.execute(ordered_query).scalars().all()

        folder_names: dict[int, str] = {}
        if has_folder_col and has_table(self.db, "folders"):
            folder_ids = {fav.folder_id for fav in rows if fav.folder_id is not None}
            if folder_ids:
                folder_rows = self.db.execute(
                    select(Folder.id, Folder.name).where(
                        Folder.id.in_(folder_ids), Folder.user_id == user_id
                    )
                ).all()
                folder_names = {fid: fname for fid, fname in folder_rows}

        items = [
            self._build_favorite_response(
                fav, has_folder_col=has_folder_col, folder_names=folder_names
            )
            for fav in rows
        ]
        return PaginatedFavoritesResponse(
            items=items,
            total=total,
            limit=limit,
            offset=offset,
        )

    def update_favorite_note(
        self,
        user_id: int,
        favorite_id: int,
        payload: FavoriteUpdateRequest,
    ) -> FavoriteItemResponse:
        """Update note and/or folder_id of existing favorite record."""
        require_user(self.db, user_id)

        has_folder_col = self._has_folder_column()
        stmt = select(Favorite).where(
            Favorite.id == favorite_id,
            Favorite.user_id == user_id,
        )
        if has_folder_col:
            stmt = stmt.options(undefer(Favorite.folder_id))
        fav = self.db.execute(stmt).scalar_one_or_none()

        if not fav:
            raise FavoriteItemNotFoundError(f"Favorite {favorite_id} not found for user {user_id}")

        fields_set = payload.model_fields_set
        resolved_folder_id: int | None = None
        should_update_folder = "folder_id" in fields_set
        if should_update_folder and payload.folder_id is not None:
            resolved_folder_id = self._resolve_folder_id(
                user_id, payload.folder_id, has_folder_col
            )

        if "note" in fields_set:
            fav.note = payload.note
        if should_update_folder and has_folder_col:
            fav.folder_id = resolved_folder_id if payload.folder_id is not None else None

        self.db.commit()
        if has_folder_col:
            reloaded = self._reload_favorite(fav.id, has_folder_col)
            if reloaded is not None:
                fav = reloaded
        else:
            self.db.refresh(fav)
        return self._build_favorite_response(fav, has_folder_col=has_folder_col)

    def delete_favorite(self, user_id: int, favorite_id: int) -> None:
        """
        Delete favorite by favorite_id.
        Idempotent: if favorite is already missing or belongs to another user,
        does nothing (or returns cleanly) after confirming user existence.
        """
        require_user(self.db, user_id)

        self.db.execute(
            delete(Favorite).where(
                Favorite.id == favorite_id,
                Favorite.user_id == user_id,
            )
        )
        self.db.commit()

    def delete_favorite_by_target(
        self,
        user_id: int,
        target_type: FavoriteTargetType,
        target_id: int,
    ) -> None:
        """Delete favorite by target_type and target_id (convenience helper)."""
        require_user(self.db, user_id)

        if target_type == FavoriteTargetType.FEED_ITEM:
            stmt = delete(Favorite).where(
                Favorite.user_id == user_id,
                Favorite.target_type == FavoriteTargetType.FEED_ITEM,
                Favorite.feed_item_id == target_id,
            )
        else:
            stmt = delete(Favorite).where(
                Favorite.user_id == user_id,
                Favorite.target_type == FavoriteTargetType.CLUSTER,
                Favorite.cluster_id == target_id,
            )
        self.db.execute(stmt)
        self.db.commit()

    def _build_favorite_response(
        self,
        fav: Favorite,
        *,
        has_folder_col: bool | None = None,
        folder_names: dict[int, str] | None = None,
    ) -> FavoriteItemResponse:
        """Construct a response with a card matching FeedItemListItem representation."""
        if has_folder_col is None:
            has_folder_col = self._has_folder_column()
        folder_id = fav.folder_id if has_folder_col else None
        folder_name: str | None = None
        if folder_id is not None:
            if folder_names is not None:
                folder_name = folder_names.get(folder_id)
            elif has_table(self.db, "folders"):
                folder_name = self.db.scalar(
                    select(Folder.name).where(Folder.id == folder_id, Folder.user_id == fav.user_id)
                )

        if fav.target_type == FavoriteTargetType.CLUSTER and fav.cluster_id:
            cluster = fav.cluster or self.db.get(ContentCluster, fav.cluster_id)
            # Find primary item and related sources
            query = (
                select(FeedItem, Source, ClusterItem.is_primary)
                .join(ClusterItem, ClusterItem.feed_item_id == FeedItem.id)
                .join(Source, FeedItem.source_id == Source.id)
                .where(ClusterItem.cluster_id == fav.cluster_id)
                .order_by(ClusterItem.is_primary.desc(), FeedItem.published_at.desc().nulls_last())
            )
            rows = self.db.execute(query).all()

            if rows:
                primary_item, primary_source, _ = rows[0]
            else:
                primary_item = None
                primary_source = None

            related_sources = []
            seen_src = set()
            for _, src, _ in rows:
                if src.id not in seen_src:
                    seen_src.add(src.id)
                    related_sources.append(SourceBrief(id=src.id, name=src.name, type=src.type))

            title = (
                cluster.title
                if cluster and cluster.title
                else (primary_item.title if primary_item else "Без названия")
            ) or "Без названия"
            summary = (
                cluster.summary
                if cluster and cluster.summary
                else (primary_item.summary if primary_item else None)
            ) or ""

            card = FeedItemListItem(
                id=primary_item.id if primary_item else 0,
                title=title,
                summary=summary,
                published_at=primary_item.published_at if primary_item else None,
                source=SourceBrief(
                    id=primary_source.id if primary_source else 0,
                    name=primary_source.name if primary_source else "Unknown",
                    type=primary_source.type if primary_source else "website",
                ),
                original_url=primary_item.original_url if primary_item else "",
                is_cluster=True,
                cluster_id=fav.cluster_id,
                items_count=len(rows),
                related_sources=related_sources,
            )

            return FavoriteItemResponse(
                id=fav.id,
                user_id=fav.user_id,
                target_type=FavoriteTargetType.CLUSTER,
                target_id=fav.cluster_id,
                feed_item_id=None,
                cluster_id=fav.cluster_id,
                folder_id=folder_id,
                folder_name=folder_name,
                note=fav.note,
                created_at=fav.created_at,
                card=card,
            )

        # Single FeedItem favorite
        feed_item = fav.feed_item or self.db.get(FeedItem, fav.feed_item_id)
        source = (
            self.db.get(Source, feed_item.source_id) if feed_item and feed_item.source_id else None
        )

        title = (feed_item.title if feed_item else "Без названия") or "Без названия"
        summary = (
            feed_item.summary
            if feed_item and feed_item.summary
            else (truncate_complete_sentences(feed_item.body_text, 250) if feed_item else "")
        )

        source_brief = SourceBrief(
            id=source.id if source else 0,
            name=source.name if source else "Unknown",
            type=source.type if source else "website",
        )

        card = FeedItemListItem(
            id=feed_item.id if feed_item else 0,
            title=title,
            summary=summary,
            published_at=feed_item.published_at if feed_item else None,
            source=source_brief,
            original_url=feed_item.original_url if feed_item else "",
            is_cluster=False,
            cluster_id=None,
            items_count=1,
            related_sources=[source_brief] if source else [],
        )

        return FavoriteItemResponse(
            id=fav.id,
            user_id=fav.user_id,
            target_type=FavoriteTargetType.FEED_ITEM,
            target_id=fav.feed_item_id or 0,
            feed_item_id=fav.feed_item_id,
            cluster_id=None,
            folder_id=folder_id,
            folder_name=folder_name,
            note=fav.note,
            created_at=fav.created_at,
            card=card,
        )
