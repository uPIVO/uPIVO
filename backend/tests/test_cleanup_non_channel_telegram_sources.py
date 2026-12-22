"""Тесты скрипта очистки не-каналов Telegram и каскадного удаления через ON DELETE CASCADE."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.content_cluster import ClusterItem
from app.models.feed_item import FeedItem
from app.models.feed_item_folder import FeedItemFolder
from app.models.telegram_sync_state import TelegramSyncState
from app.models.user_source import UserSource
from app.services.source_verification import TelegramPageInspection
from scripts.cleanup_non_channel_telegram_sources import main, run_cleanup


def _create_cascade_sqlite_env():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    ddl = (
        """CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE,
            password_hash TEXT
        )""",
        """CREATE TABLE sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL,
            name TEXT NOT NULL,
            canonical_url TEXT NOT NULL,
            external_id TEXT,
            last_synced_at DATETIME,
            sync_status TEXT NOT NULL DEFAULT 'active',
            last_error TEXT,
            last_manual_check_at DATETIME,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE user_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
            enabled BOOLEAN NOT NULL DEFAULT 1,
            display_name TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (user_id, source_id)
        )""",
        """CREATE TABLE telegram_sync_state (
            source_id INTEGER PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
            last_message_id INTEGER NOT NULL DEFAULT 0
        )""",
        """CREATE TABLE feed_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
            external_id TEXT NOT NULL,
            title TEXT,
            body_text TEXT NOT NULL,
            original_url TEXT NOT NULL,
            processing_status TEXT NOT NULL DEFAULT 'pending',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE content_clusters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE cluster_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cluster_id INTEGER NOT NULL REFERENCES content_clusters(id),
            feed_item_id INTEGER NOT NULL REFERENCES feed_items(id) ON DELETE CASCADE,
            is_primary BOOLEAN NOT NULL DEFAULT 0,
            UNIQUE (cluster_id, feed_item_id)
        )""",
        """CREATE TABLE folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            name TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )""",
        """CREATE TABLE feed_item_folders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            folder_id INTEGER NOT NULL REFERENCES folders(id),
            feed_item_id INTEGER NOT NULL REFERENCES feed_items(id) ON DELETE CASCADE,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (folder_id, feed_item_id)
        )""",
    )
    with engine.begin() as conn:
        for statement in ddl:
            conn.execute(text(statement))
    return engine, sessionmaker(bind=engine)


def _seed_source_with_dependents(
    session,
    *,
    user_id: int,
    folder_id: int,
    cluster_id: int,
    source_type: str,
    name: str,
    canonical_url: str,
) -> int:
    session.execute(
        text(
            "INSERT INTO sources (type, name, canonical_url) "
            "VALUES (:type, :name, :url)"
        ),
        {"type": source_type, "name": name, "url": canonical_url},
    )
    source_id = int(
        session.scalar(
            text("SELECT id FROM sources WHERE canonical_url = :url"),
            {"url": canonical_url},
        )
    )
    session.execute(
        text("INSERT INTO user_sources (user_id, source_id, enabled) VALUES (:uid, :sid, 1)"),
        {"uid": user_id, "sid": source_id},
    )
    if source_type == "telegram":
        session.execute(
            text("INSERT INTO telegram_sync_state (source_id, last_message_id) VALUES (:sid, 42)"),
            {"sid": source_id},
        )
    session.execute(
        text(
            "INSERT INTO feed_items (source_id, external_id, title, body_text, original_url) "
            "VALUES (:sid, :ext, :title, 'body', :url)"
        ),
        {
            "sid": source_id,
            "ext": f"post-{source_id}",
            "title": f"Post for {name}",
            "url": f"{canonical_url}/1",
        },
    )
    item_id = int(
        session.scalar(
            text("SELECT id FROM feed_items WHERE source_id = :sid"),
            {"sid": source_id},
        )
    )
    session.execute(
        text(
            "INSERT INTO cluster_items (cluster_id, feed_item_id, is_primary) "
            "VALUES (:cid, :fid, 0)"
        ),
        {"cid": cluster_id, "fid": item_id},
    )
    session.execute(
        text("INSERT INTO feed_item_folders (folder_id, feed_item_id) VALUES (:flid, :fid)"),
        {"flid": folder_id, "fid": item_id},
    )
    return source_id


def _count(factory, table: str) -> int:
    with factory() as session:
        return int(session.scalar(text(f"SELECT COUNT(*) FROM {table}")))


def test_orm_models_define_ondelete_cascade_for_all_five_foreign_keys() -> None:
    expected = [
        (FeedItem.__table__.c.source_id, "sources.id"),
        (UserSource.__table__.c.source_id, "sources.id"),
        (TelegramSyncState.__table__.c.source_id, "sources.id"),
        (ClusterItem.__table__.c.feed_item_id, "feed_items.id"),
        (FeedItemFolder.__table__.c.feed_item_id, "feed_items.id"),
    ]
    for column, target_spec in expected:
        fks = list(column.foreign_keys)
        assert len(fks) == 1
        assert fks[0].target_fullname == target_spec
        assert fks[0].ondelete == "CASCADE"


def test_cleanup_dry_run_and_apply_cascades_and_skips_private_and_unavailable() -> None:
    engine, factory = _create_cascade_sqlite_env()
    try:
        with factory() as session:
            session.execute(
                text("INSERT INTO users (email, password_hash) VALUES ('u@example.com', 'h')")
            )
            user_id = int(session.scalar(text("SELECT id FROM users")))
            session.execute(
                text("INSERT INTO folders (user_id, name) VALUES (:uid, 'Tech')"),
                {"uid": user_id},
            )
            folder_id = int(session.scalar(text("SELECT id FROM folders")))
            session.execute(text("INSERT INTO content_clusters (title) VALUES ('Story')"))
            cluster_id = int(session.scalar(text("SELECT id FROM content_clusters")))

            broadcast_id = _seed_source_with_dependents(
                session,
                user_id=user_id,
                folder_id=folder_id,
                cluster_id=cluster_id,
                source_type="telegram",
                name="@valid_channel",
                canonical_url="https://t.me/valid_channel",
            )
            personal_id = _seed_source_with_dependents(
                session,
                user_id=user_id,
                folder_id=folder_id,
                cluster_id=cluster_id,
                source_type="telegram",
                name="@personal_acc",
                canonical_url="https://t.me/personal_acc",
            )
            bot_id = _seed_source_with_dependents(
                session,
                user_id=user_id,
                folder_id=folder_id,
                cluster_id=cluster_id,
                source_type="telegram",
                name="@helper_bot",
                canonical_url="https://t.me/helper_bot",
            )
            group_id = _seed_source_with_dependents(
                session,
                user_id=user_id,
                folder_id=folder_id,
                cluster_id=cluster_id,
                source_type="telegram",
                name="@public_group",
                canonical_url="https://t.me/public_group",
            )
            missing_id = _seed_source_with_dependents(
                session,
                user_id=user_id,
                folder_id=folder_id,
                cluster_id=cluster_id,
                source_type="telegram",
                name="@ghost_404",
                canonical_url="https://t.me/ghost_404",
            )
            private_id = _seed_source_with_dependents(
                session,
                user_id=user_id,
                folder_id=folder_id,
                cluster_id=cluster_id,
                source_type="telegram",
                name="-1001234567890",
                canonical_url="-1001234567890",
            )
            unavailable_id = _seed_source_with_dependents(
                session,
                user_id=user_id,
                folder_id=folder_id,
                cluster_id=cluster_id,
                source_type="telegram",
                name="@flaky_tg",
                canonical_url="https://t.me/flaky_tg",
            )
            reddit_id = _seed_source_with_dependents(
                session,
                user_id=user_id,
                folder_id=folder_id,
                cluster_id=cluster_id,
                source_type="reddit",
                name="r/python",
                canonical_url="https://www.reddit.com/r/python/",
            )
            session.commit()

        inspected: list[str] = []
        mapping = {
            "valid_channel": TelegramPageInspection(kind="broadcast_channel", title="Valid"),
            "personal_acc": TelegramPageInspection(kind="personal_user"),
            "helper_bot": TelegramPageInspection(kind="bot"),
            "public_group": TelegramPageInspection(kind="group_or_supergroup"),
            "ghost_404": TelegramPageInspection(kind="not_found"),
            "flaky_tg": TelegramPageInspection(kind="unavailable"),
        }

        def _fake_inspector(username: str) -> TelegramPageInspection:
            inspected.append(username)
            return mapping[username]

        # 1. Dry-run: отчёт содержит 4 кандидата, ничего не удалено.
        dry_report = run_cleanup(
            apply=False,
            delay_seconds=0.0,
            session_factory=factory,
            inspector=_fake_inspector,
            sleep_fn=lambda _s: None,
        )
        assert dry_report.scanned == 7
        assert dry_report.kept_broadcast == 1
        assert dry_report.skipped_private == 1
        assert dry_report.skipped_unavailable == 1
        assert dry_report.skipped_invalid == 0
        assert dry_report.deleted == 0
        assert {c.source_id for c in dry_report.candidates} == {
            personal_id,
            bot_id,
            group_id,
            missing_id,
        }
        assert all(
            c.user_sources_count == 1 and c.feed_items_count == 1 for c in dry_report.candidates
        )
        assert "-1001234567890" not in inspected
        assert _count(factory, "sources") == 8
        assert _count(factory, "user_sources") == 8
        assert _count(factory, "telegram_sync_state") == 7
        assert _count(factory, "feed_items") == 8
        assert _count(factory, "cluster_items") == 8
        assert _count(factory, "feed_item_folders") == 8

        # 2. Apply: удаляет только 4 подтверждённых не-канала, каскадом очищая зависимые таблицы.
        apply_report = run_cleanup(
            apply=True,
            delay_seconds=0.0,
            session_factory=factory,
            inspector=_fake_inspector,
            sleep_fn=lambda _s: None,
        )
        assert apply_report.deleted == 4

        with factory() as session:
            remaining_ids = set(session.scalars(text("SELECT id FROM sources")).all())
        assert remaining_ids == {broadcast_id, private_id, unavailable_id, reddit_id}
        assert _count(factory, "user_sources") == 4
        assert _count(factory, "telegram_sync_state") == 3
        assert _count(factory, "feed_items") == 4
        assert _count(factory, "cluster_items") == 4
        assert _count(factory, "feed_item_folders") == 4
        assert _count(factory, "content_clusters") == 1
        assert _count(factory, "folders") == 1
        assert _count(factory, "users") == 1
    finally:
        engine.dispose()


def test_cleanup_cli_rejects_invalid_arguments() -> None:
    with pytest.raises(SystemExit) as exc_both:
        main(["--dry-run", "--apply"])
    assert exc_both.value.code == 2

    with pytest.raises(SystemExit) as exc_delay:
        main(["--delay-seconds", "-1"])
    assert exc_delay.value.code == 2

    with pytest.raises(SystemExit) as exc_limit:
        main(["--limit", "0"])
    assert exc_limit.value.code == 2
