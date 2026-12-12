"""Загрузка демо-ленты из сохранённого прогона Хабра для локального просмотра фронтенда.

Запуск из директории backend/:
    uv run python scripts/seed_demo_feed.py
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import FeedItem, Source, SourceType, User, UserSource
from app.models.enums import ProcessingStatus
from app.services.auth import DuplicateEmailError, register_user
from app.utils.text import clean_plain_text, truncate_complete_sentences

DEMO_EMAIL = "demo@upivo.ru"
DEMO_PASSWORD = "demo12345"
DATA_FILE = Path(__file__).with_name("demo_feed.json")


def main() -> None:
    items_data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    engine = create_engine(get_settings().database_url.get_secret_value())

    with Session(engine) as db:
        user = db.execute(select(User).where(User.email == DEMO_EMAIL)).scalars().first()
        if user is None:
            try:
                user = register_user(db, DEMO_EMAIL, DEMO_PASSWORD)
            except DuplicateEmailError:
                user = db.execute(select(User).where(User.email == DEMO_EMAIL)).scalars().one()

        source = db.execute(select(Source).where(Source.type == SourceType.HABR)).scalars().first()
        if source is None:
            source = Source(
                type=SourceType.HABR,
                name="Habr",
                canonical_url="https://habr.com/ru/all/",
                external_id="habr_all",
            )
            db.add(source)
            db.flush()

        link = (
            db.execute(
                select(UserSource).where(
                    UserSource.user_id == user.id,
                    UserSource.source_id == source.id,
                )
            )
            .scalars()
            .first()
        )
        if link is None:
            db.add(UserSource(user_id=user.id, source_id=source.id, enabled=True))

        added = 0
        for row in items_data:
            exists = (
                db.execute(
                    select(FeedItem).where(
                        FeedItem.source_id == source.id,
                        FeedItem.external_id == row["external_id"],
                    )
                )
                .scalars()
                .first()
            )
            if exists is not None:
                continue

            published_at = (
                datetime.fromisoformat(row["published_at"])
                if row.get("published_at")
                else datetime.now(UTC)
            )
            body_text = row.get("body_text") or ""
            summary = row.get("summary")
            if not summary and body_text:
                clean = clean_plain_text(body_text)
                summary = truncate_complete_sentences(clean, 220)

            db.add(
                FeedItem(
                    source_id=source.id,
                    external_id=row["external_id"],
                    title=row["title"],
                    summary=summary,
                    body_text=body_text or None,
                    original_url=row["original_url"],
                    author=row.get("author"),
                    published_at=published_at,
                    processing_status=ProcessingStatus.PROCESSED,
                    raw_payload={},
                )
            )
            added += 1

        db.commit()
        print(
            f"Готово: добавлено {added} публикаций (всего в файле {len(items_data)}). "
            f"Демо-вход: {DEMO_EMAIL} / {DEMO_PASSWORD}"
        )


if __name__ == "__main__":
    main()
