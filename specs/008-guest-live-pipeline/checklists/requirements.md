# Specification Quality Checklist: Immediate Live Initial Run for Guests & Explicit Demo Mode

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-12-21
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No `[NEEDS CLARIFICATION]` markers remain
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

- **Resolved Clarifications (2026-12-21)**:
  1. **FR-005 (Scope of Live Guest Workspace)**: Full feature parity inside the temporary guest workspace (including thematic digests) for the current closed-defense release.
  2. **FR-010 (Cost Control & Abuse-Prevention Bounds)**: Reuse registered onboarding defaults (5 publications/source, 15 AI units/run, up to 2 manual retries) with no extra guest-only source cap or restrictive default per-network block; keep configurable optional per-network rate limit and global pause toggle. Per-device rate limiting is deferred as a future enhancement (out of scope for this release).
  3. **Clarify Audit (5/5 Accepted)**:
     - Full personal layer (incl. reactions, bookmarks, folders, thematic digests) transfers on live-guest upgrade and is deleted on TTL cleanup without touching shared catalog.
     - Rate-limit/pause rejects completion before creating a server guest workspace, keeping the user on the completion step with «Создать аккаунт» / «Войти» / «Открыть демо»; registering from that blocked state migrates the local draft and triggers the new account's initial run.
     - Onboarding drafts stay local in the browser; the server guest workspace is created atomically only on onboarding completion.
     - Live Guest collection/AI is strictly one initial run (+ up to 2 manual retries, both covered by pause/optional rate limit); later source/interest edits operate against already-ingested shared catalog items only.
     - Expired/invalid guest credentials clear stale client credentials and redirect to Welcome with a Russian notice; active Live Guest offers explicit exit/reset with confirmation; signing into an existing account irreversibly clears the guest session.
- **Governance / ADR Flag**: Allowing unauthenticated guests to trigger live source collection, server-side workspace persistence, and paid AI analysis directly conflicts with the current scope of `.specify/memory/constitution.md` Principle III (`v1.3.0`) and `docs/adr/0001-public-rate-limited-source-preview.md`. A formal ADR update/addition and a targeted Constitution Principle III amendment must be approved before implementation.
