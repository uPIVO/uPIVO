# Specification Quality Checklist: Reject Non-Channel Telegram Sources

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-12-22
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain
- [x] Requirements are testable and unambiguous
- [x] Success criteria are measurable
- [x] Success criteria are technology-agnostic (no implementation details)
- [x] All acceptance scenarios are defined
- [x] Edge cases are identified
- [x] Scope is clearly bounded
- [x] Dependencies and assumptions identified

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria
- [x] User scenarios cover primary flows
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification

## Notes

- All open clarifications resolved on 2026-12-22:
  1. **FR-008**: Fail-closed `503` everywhere on `t.me` outage, rate limit, or stripped HTML (never cached).
  2. **FR-011**: Dedicated release/maintenance script (`--dry-run` → `--apply` in transaction, skipping `unavailable` targets); no network calls inside Alembic migrations.
  3. **FR-006**: Redis TTL cache (`24 h` broadcast channels, `15 min` confirmed rejections, none for `unavailable`); no DB blocklist table.
  4. **FR-010**: Fail-fast non-retryable rejection on collector, reusing `sources.sync_status = 'error'` and `sources.last_error`.
- Approved `ADR-0004` (`docs/adr/0004-telegram-tme-allowlist-source-preview.md`) complements `ADR-0001`.
