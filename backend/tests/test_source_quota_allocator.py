"""Юнит-тесты честного распределителя квот AI-единиц между источниками."""

from __future__ import annotations

import pytest

from app.pipeline.personal_run import SourceQuotaAllocator


def test_allocator_reserves_floor_base_quota_and_remainder_in_overflow() -> None:
    allocator = SourceQuotaAllocator([10, 20, 30, 40], ai_limit=15)

    assert allocator.base_quota == 3
    assert allocator.shared_overflow_pool == 3
    assert allocator.total_granted == 0

    # Пока остальные источники не завершились, быстрый источник получает только свою базу.
    assert allocator.claim(10, 10) == 3
    assert allocator.remaining_base(10) == 0
    assert allocator.shared_overflow_pool == 3
    assert allocator.total_granted == 3


def test_allocator_redistributes_unused_slots_from_empty_and_failed_sources() -> None:
    allocator = SourceQuotaAllocator([1, 2, 3], ai_limit=15)
    assert allocator.base_quota == 5
    assert allocator.shared_overflow_pool == 0

    # Источник 1 успел забрать свою базу и ждёт 6 overflow-единиц.
    assert allocator.claim(1, 11) == 5
    allocator.release_source(1)
    assert allocator.shared_overflow_pool == 0

    # Источник 2 оказался пустым (0 кандидатов) — все 5 слотов переходят в общий пул.
    assert allocator.claim(2, 0) == 0
    assert allocator.release_source(2) == 5
    assert allocator.shared_overflow_pool == 5

    # Источник 3 упал — все 5 слотов также переходят в общий пул (итого 10).
    assert allocator.mark_failed(3) == 5
    assert allocator.shared_overflow_pool == 10

    # Повторный release/mark_failed идемпотентен и не удваивает пул.
    assert allocator.release_source(2) == 0
    assert allocator.mark_failed(3) == 0
    assert allocator.shared_overflow_pool == 10

    # Отложенные 6 кандидатов источника 1 забирают слоты из общего пула.
    assert allocator.drain_overflow(6) == 6
    assert allocator.shared_overflow_pool == 4
    assert allocator.total_granted == 11
    assert allocator.remaining_total == 4


def test_allocator_enforces_hard_ai_limit_cap_under_excess_demand() -> None:
    allocator = SourceQuotaAllocator([1, 2, 3, 4], ai_limit=15)

    granted = 0
    for sid in [1, 2, 3, 4]:
        granted += allocator.claim(sid, 20)
        allocator.release_source(sid)

    assert granted == 12
    assert allocator.shared_overflow_pool == 3
    assert allocator.drain_overflow(50) == 3
    assert allocator.total_granted == 15
    assert allocator.remaining_total == 0
    assert allocator.drain_overflow(10) == 0
    assert allocator.claim(1, 5) == 0


def test_allocator_handles_ai_limit_smaller_than_source_count_without_deadlock() -> None:
    allocator = SourceQuotaAllocator([1, 2, 3, 4], ai_limit=2)

    assert allocator.base_quota == 0
    assert allocator.shared_overflow_pool == 2
    assert allocator.claim(1, 5) == 2
    assert allocator.claim(2, 5) == 0
    assert allocator.total_granted == 2


def test_allocator_handles_empty_sources_and_rejects_negative_limit() -> None:
    allocator = SourceQuotaAllocator([], ai_limit=15)
    assert allocator.base_quota == 0
    assert allocator.shared_overflow_pool == 15
    assert allocator.claim(999, 3) == 0

    with pytest.raises(ValueError, match="ai_limit"):
        SourceQuotaAllocator([1], ai_limit=-1)
