# UPIVO Constitution

## Core Principles

### I. Shared Data Model & Layer Boundaries

Global content (`sources`, `feed_items`, `content_clusters`) MUST NOT be duplicated per user.
The personal layer (`user_sources`, `user_interests`, `feedback`, `user_item_scores`,
`folders`, `digests`) MUST reference shared entities rather than copying source publications.
Read-facing HTTP endpoints (feed, digests, favorites) MUST read persisted data and MUST NOT
trigger source collection. `raw_payload` MUST remain immutable after ingestion, and saved
digests (`Digest.items_snapshot`) MUST remain immutable historical snapshots.

**Rationale**: Keeping ingestion and storage shared avoids redundant polling and AI spend,
while keeping HTTP reads fast, predictable, and decoupled from external source latency.

### II. Provider-Neutral Connectors & AI Adapters

External integrations MUST sit behind stable, provider-neutral interfaces so swapping or
adding a backend provider does not change business logic, callers, or database schema:

- Source connectors MUST implement the shared `SourceConnector` protocol (`app/connectors/`).
- AI capabilities (summarization, personal relevance, general importance) MUST go through
  the unified contracts in `app/ai/base.py` and be wired exclusively via `app/ai/factory.py`.
  Concrete adapters (OpenRouter, OpenAI, Jev / TypeSafe, DeepSeek, or any future provider)
  MUST conform to those interfaces so any model or provider can be plugged in via
  configuration without changing downstream code.
- External AI calls MUST execute outside open database transactions.
- Pipeline runs MUST be safe to repeat without duplicating paid AI calls when inputs and
  configuration have not changed.

**Rationale**: Model quality, pricing, and availability change frequently. A single stable
adapter boundary protects the pipeline and API from vendor lock-in.

### III. Security, Auth & Secret Hygiene

All user-scoped API routes and `/api/auth/me` MUST require a signed RFC 7519 `HS256` JWT
(`AUTH_TOKEN_SECRET`, at least 32 characters) and MUST enforce token-owner matching (401 on
missing, invalid, or expired token or deleted user; 403 on cross-user access). Authentication
MUST support dual-mode transport: an `HttpOnly; SameSite=Lax` session cookie (with `Secure`
enabled by default outside `development`) is primary and MUST fail closed with 401 when
present and invalid/expired without falling back to `Authorization: Bearer`; `Authorization:
Bearer` fallback is permitted only when no session cookie is present. Only registration
(`/api/auth/register`), login (`/api/auth/login`), stateless logout (`/api/auth/logout`),
health endpoints, the narrow guest-onboarding preview endpoint (`POST /api/sources/preview`),
the narrow guest-onboarding completion endpoint (`POST /api/onboarding/guest-complete`),
and the narrow public source discovery endpoints (`GET /api/source-discovery/catalog` and
`GET /api/source-discovery/search`)
may remain public. Public access to `GET /api/source-discovery/catalog` and
`GET /api/source-discovery/search` MUST enforce strict per-IP rate limiting (`429` with
`Retry-After`), Redis caching, SSRF protections for outbound lookups, and MUST NOT expose
`existing_source_id` or any user/internal state to unauthenticated callers. Public access to `POST /api/sources/preview` MUST enforce strict SSRF
protections (host/scheme allowlist, manual validated redirects, non-public IP blocking, proxy
isolation, bounded timeout and response size), Redis caching of verified lookups, strict per-IP
rate limiting (`429` with `Retry-After`), and MUST NOT expose `existing_source_id` or any
user/internal state to unauthenticated callers. Public access to
`POST /api/onboarding/guest-complete` MUST validate sources using those same SSRF protections
prior to database writes, enforce atomic one-time execution (`UNIQUE(user_id)` plus a
short-window hashed idempotency key without credential re-issuance after expiry), enforce the
global pause switch (`GUEST_LIVE_RUNS_ENABLED`) and optional per-IP rate limiting (`429` with
`Retry-After`, covering both initial guest completion and guest manual retries) before database
writes or task dispatch, reuse shared per-run collection/AI bounds and shared catalog
deduplication, and MUST NOT enable `SCHEDULED_PIPELINE_ENABLED`. Anonymous guest workspaces
(`users.is_guest = true`) MUST enforce the same fail-closed dual-mode HS256 JWT and
token-owner `401`/`403` isolation, DB-level credential integrity (`CHECK` constraint keeping
guest `email`/`password_hash` null), prohibition of `/api/auth/login` and
`/api/auth/change-password`, fail-closed inactivity expiration (`GUEST_RETENTION_DAYS`) with
stale-cookie clearing on `/api/auth/me`, and maintenance-only personal-layer cleanup
(`guests.cleanup_expired`) that never deletes shared catalog rows or triggers collection/AI.
Cross-origin browser access MUST use explicit
`CORS_ALLOW_ORIGINS` with `allow_credentials=true` and MUST fail fast at startup if `*` is
configured. Secrets, API keys, passwords, tokens, and Telegram `.session` files MUST NEVER be
committed, logged, or exposed in API error responses. Database and internal infrastructure
error details MUST NOT leak to clients.

**Rationale**: User feeds, interests, and API credentials are sensitive; failing closed on
auth and redacting internals prevents accidental data exposure.

### IV. Migration-Driven Schema Evolution

Database schema changes MUST be authored as Alembic migrations alongside ORM model updates
(`app/models/`). Already-applied team migrations MUST NOT be edited in place; changes MUST
move forward via new revisions. The application MUST NOT auto-create tables on import or
startup. Schema changes MUST be verified with `uv run alembic upgrade head` and
`uv run alembic check`, and destructive or rename migrations MUST be reviewed manually for
data preservation and downgrade safety.

**Rationale**: Reproducible schema history prevents environment drift between local Docker
setups, CI, and teammates' databases.

### V. Verifiable Quality & Honest Failures

Every change MUST pass the minimum sufficient verification for its scope before review:
for backend changes, `uv run ruff check .` and `uv run pytest` (plus migration checks when
the schema changes); for frontend changes, the corresponding lint, typecheck, and test
checks once configured. Integration tests that validate database schema, migrations, or
real query behavior MUST NOT be replaced by mocks and presented as live DB verification.
Background task and pipeline failures MUST be surfaced as failed state after bounded
retries and MUST NOT be masked as success.

**Rationale**: Fast, honest checks catch regressions early without wasting time on
unjustified test runs or hiding broken background work.

### VI. Spec-First Simplicity (YAGNI)

Every non-trivial change MUST start from a clear specification of expected behavior,
constraints, and acceptance criteria before code generation. New layers, abstractions, or
dependencies MUST NOT be introduced without a concrete, justified need inside the current
scope. Code MUST respect existing module boundaries (`backend/app/*`, `frontend/`) and
remain understandable and explainable by the team.

**Rationale**: Coding agents can generate unnecessary complexity quickly. Explicit intent
and strict scope keep the codebase maintainable and defensible.

## Technology Stack & Architecture Constraints

- **Backend**: Python 3.12, `uv`, FastAPI, PostgreSQL, SQLAlchemy 2, Alembic, Redis,
  Celery / Celery Beat, Docker Compose. Python commands run from `backend/`; Compose
  commands run from the repository root.
- **Frontend**: React + TypeScript + Redux Toolkit + SCSS (Node.js / Vite) in `frontend/`.
  The frontend MUST interact with data strictly through the FastAPI backend REST API (no
  direct database access). Visual tokens and mobile ergonomics (`390px` viewport, `Inter`
  typography, `shadcn/ui` Zinc Light palette) follow the project Figma prototype and
  `docs/DESIGN.md`.
- **Module Placement**: Follow the documented module boundaries in `docs/ARCHITECTURE.md`
  (`api`, `auth`, `core`, `db`, `models`, `schemas`, `services`, `connectors`, `processing`,
  `clustering`, `pipeline`, `ai`, `workers`). Component documentation belongs in `docs/`,
  not at the repository root.
- **Language Policy**:
  - Spec Kit artifacts (`.specify/memory/constitution.md`, feature specs, plans, tasks,
    checklists) MUST be written in **English** to keep agent context compact and save tokens.
  - Project documentation (`docs/`, `README.md`), commit messages, PR titles/descriptions,
    and user-facing project copy follow repository conventions (Russian, keeping technical
    identifiers, API names, env vars, commands, and paths in standard technical form).

## Development Workflow & Quality Gates

- **Pull Requests Required**: All changes intended for the shared repository MUST go through
  a Pull Request on a dedicated task branch so another team member can review them before
  merging into `main`. Direct commits to `main` are prohibited.
- **Review Criteria**: A PR is ready for review when its scope matches its specification,
  changed behavior is demonstrated or covered by tests, quality checks pass, and no
  unrelated files, secrets, or local-only configs are included.
- **Local Verification Before Review**: Run `uv run ruff check .` and `uv run pytest` from
  `backend/` (and `alembic upgrade head` / `alembic check` on schema changes) before opening
  or updating a PR. Keep `.env`, `.session`, and local agent instruction files untracked.

## Governance

- This constitution supersedes ad-hoc conventions when writing specifications, plans, tasks,
  and reviewing pull requests.
- Amendments MUST be made through a Pull Request updating `.specify/memory/constitution.md`
  with an explicit rationale and semantic version bump:
  - **MAJOR**: Removing or incompatibly redefining a core principle or governance rule.
  - **MINOR**: Adding a new principle or section, or materially expanding guidance (for
    example, adding frontend UI/component standards).
  - **PATCH**: Clarifications, wording improvements, or typo fixes that do not change rules.
- Every implementation plan and PR review MUST verify compliance with these principles;
  any intentional exception MUST be documented with explicit justification in the plan or PR.

**Version**: 1.4.0 | **Ratified**: 2026-12-02 | **Last Amended**: 2026-12-21
