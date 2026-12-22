"""Транзакционная очистка ранее сохранённых не-каналов Telegram (личные аккаунты, боты, группы).

Запуск из каталога backend/:
    uv run python -m scripts.cleanup_non_channel_telegram_sources --dry-run
    uv run python -m scripts.cleanup_non_channel_telegram_sources --apply
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import get_engine
from app.models.enums import SourceType
from app.models.feed_item import FeedItem
from app.models.source import Source
from app.models.user_source import UserSource
from app.services.source_parsing import SourceParsingError, parse_telegram_source
from app.services.source_verification import (
    TELEGRAM_REJECTION_MESSAGES,
    TelegramPageInspection,
    inspect_telegram_public_page,
)

_MARKED_CHANNEL_ID_RE = re.compile(r"^-100[0-9]+$")


@dataclass(frozen=True)
class CleanupCandidate:
    """Подтверждённый не-канал Telegram, подлежащий удалению."""

    source_id: int
    canonical_url: str
    classification: str
    user_sources_count: int
    feed_items_count: int


@dataclass
class CleanupReport:
    """Итог сканирования (и опционального удаления) не-каналов Telegram."""

    apply: bool
    scanned: int = 0
    kept_broadcast: int = 0
    skipped_private: int = 0
    skipped_unavailable: int = 0
    skipped_invalid: int = 0
    deleted: int = 0
    candidates: list[CleanupCandidate] = field(default_factory=list)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Проверить сохранённые источники Telegram и удалить подтверждённые не-каналы "
            "(личные аккаунты, боты, группы, супергруппы и несуществующие username)."
        ),
        add_help=False,
    )
    options = parser.add_argument_group("Параметры")
    options.add_argument(
        "-h",
        "--help",
        action="help",
        help="Показать эту справку и завершить работу.",
    )
    mode_group = options.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Только проверить источники и вывести отчёт без удаления (режим по умолчанию).",
    )
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Удалить подтверждённые не-каналы в одной транзакции (через ON DELETE CASCADE).",
    )
    options.add_argument(
        "--delay-seconds",
        type=float,
        default=0.3,
        help="Пауза в секундах между публичными проверками t.me (по умолчанию 0.3).",
    )
    options.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Максимальное число проверяемых Telegram-источников (для поэтапной проверки).",
    )
    return parser


def _load_dependency_counts(
    session: Session, source_ids: list[int]
) -> tuple[dict[int, int], dict[int, int]]:
    if not source_ids:
        return {}, {}
    us_rows = session.execute(
        select(UserSource.source_id, func.count(UserSource.id))
        .where(UserSource.source_id.in_(source_ids))
        .group_by(UserSource.source_id)
    ).all()
    fi_rows = session.execute(
        select(FeedItem.source_id, func.count(FeedItem.id))
        .where(FeedItem.source_id.in_(source_ids))
        .group_by(FeedItem.source_id)
    ).all()
    return (
        {int(sid): int(cnt) for sid, cnt in us_rows},
        {int(sid): int(cnt) for sid, cnt in fi_rows},
    )


def run_cleanup(
    *,
    apply: bool = False,
    delay_seconds: float = 0.3,
    limit: int | None = None,
    session_factory: sessionmaker[Session] | None = None,
    inspector: Callable[[str], TelegramPageInspection] = inspect_telegram_public_page,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> CleanupReport:
    """Сканирует Telegram-источники и при apply=True удаляет не-каналы в одной транзакции."""
    report = CleanupReport(apply=apply)
    factory = session_factory or sessionmaker(bind=get_engine())

    with factory() as read_session:
        stmt = (
            select(Source.id, Source.canonical_url)
            .where(Source.type == SourceType.TELEGRAM)
            .order_by(Source.id.asc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = [(int(row[0]), str(row[1])) for row in read_session.execute(stmt).all()]

    report.scanned = len(rows)
    raw_candidates: list[tuple[int, str, str]] = []
    public_checks = 0

    for source_id, canonical_url in rows:
        cleaned_url = canonical_url.strip()
        if _MARKED_CHANNEL_ID_RE.fullmatch(cleaned_url):
            report.skipped_private += 1
            continue

        try:
            parsed = parse_telegram_source(cleaned_url)
        except SourceParsingError:
            report.skipped_invalid += 1
            continue

        if parsed.verification_kind == "none" or not parsed.external_id:
            report.skipped_private += 1
            continue

        if public_checks > 0 and delay_seconds > 0:
            sleep_fn(delay_seconds)
        public_checks += 1

        inspection = inspector(parsed.external_id)
        if inspection.kind == "broadcast_channel":
            report.kept_broadcast += 1
        elif inspection.kind in TELEGRAM_REJECTION_MESSAGES:
            raw_candidates.append((source_id, canonical_url, inspection.kind))
        else:
            report.skipped_unavailable += 1

    target_ids = [item[0] for item in raw_candidates]
    with factory() as session:
        us_counts, fi_counts = _load_dependency_counts(session, target_ids)
        report.candidates = [
            CleanupCandidate(
                source_id=source_id,
                canonical_url=canonical_url,
                classification=classification,
                user_sources_count=us_counts.get(source_id, 0),
                feed_items_count=fi_counts.get(source_id, 0),
            )
            for source_id, canonical_url, classification in raw_candidates
        ]
        # Закрываем транзакцию чтения перед атомарной транзакцией удаления.
        session.rollback()

        if apply and target_ids:
            with session.begin():
                result = session.execute(delete(Source).where(Source.id.in_(target_ids)))
                report.deleted = (
                    int(result.rowcount) if result.rowcount is not None else len(target_ids)
                )

    return report


def print_report(report: CleanupReport) -> None:
    mode_label = "ПРИМЕНЕНИЕ (--apply)" if report.apply else "ПРОБНЫЙ ЗАПУСК (--dry-run)"
    print(f"Очистка не-каналов Telegram — {mode_label}")
    print(f"Проверено источников: {report.scanned}")
    print(f"Подтверждённые каналы (оставлены): {report.kept_broadcast}")
    print(f"Кандидаты на удаление (не-каналы): {len(report.candidates)}")
    print(f"Пропущено приватных (-100...): {report.skipped_private}")
    print(f"Пропущено недоступных (unavailable): {report.skipped_unavailable}")
    print(f"Пропущено с некорректным URL: {report.skipped_invalid}")
    if report.apply:
        print(f"Удалено источников: {report.deleted}")
    if report.candidates:
        print("\nДетали кандидатов:")
        for item in report.candidates:
            print(
                f"  - source_id={item.source_id} url={item.canonical_url} "
                f"type={item.classification} user_sources={item.user_sources_count} "
                f"feed_items={item.feed_items_count}"
            )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.delay_seconds < 0:
        parser.error("--delay-seconds не может быть отрицательным")
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit должен быть положительным числом")

    try:
        report = run_cleanup(
            apply=bool(args.apply),
            delay_seconds=args.delay_seconds,
            limit=args.limit,
        )
    except Exception as exc:
        print(f"Ошибка при очистке источников Telegram: {type(exc).__name__}", file=sys.stderr)
        return 1

    print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
