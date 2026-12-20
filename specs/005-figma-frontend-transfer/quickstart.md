# Quickstart & Verification Guide

**Feature**: `005-figma-frontend-transfer`

## 1. Backend Verification (`backend/`)

```bash
cd backend
uv run ruff check .
uv run pytest
```

With PostgreSQL running (`uv run --no-project --python 3.12 start.py --setup` from repo root):
```bash
cd backend
uv run alembic upgrade head
uv run alembic check
```

## 2. Frontend Verification (`frontend/`)

```bash
cd frontend
npm run typecheck
npm run lint
npm run test
npm run build
```

## 3. Manual / Browser E2E Checklist (`390×844` & `320×844` viewports)

1. **Guest Sandbox:** Open `/` → `Начать настройку` → add 1–2 sources → add/skip interests → verify demo feed, search, filters, reactions, bookmarks, demo digests, `Профиль (гость)` → reload page and confirm direct landing on `/feed`.
2. **Guest → Register Migration:** From `Профиль (гость)` tap `Создать аккаунт` → verify 2 separate 152-FZ checkboxes block submission when unchecked → register → confirm direct landing on `/feed` without repeating onboarding steps 2/3–3/3, and confirm guest sources/interests appear in `Мои источники` and `Настройка интересов`.
3. **Feed & Breakdown:** Search by `q`, filter by multiple platforms + specific sources, test `Не интересно` + `Отменить`, open single post & cluster breakdown (verify `Мнение сообщества` only at ≥3 comments), open `Первоисточник открыт`.
4. **Digests:** Update periodic settings (`default_type`, `period_hours`, `source_ids`, `schedule_time`), generate thematic digest, bookmark into custom folder, export `.md`, copy link, delete digest.
5. **Favorites & Folders:** Create folder, move article & digest into folder via `Выбор папки`, verify `Все | Статьи | Дайджесты` (zero `С заметкой` / notes), rename folder, delete folder and confirm items stay in `Без папки`.
6. **Sources & Interests:** Preview + add source (`POST /api/sources/preview`), inspect broken source, replace URL, trigger manual check twice (confirm `429` countdown), edit interests (confirm `409` duplicate error & unsaved-changes dialog).
7. **Profile & Security:** Change font size (confirm reload persistence), change password, logout confirmation, verify zero deferred Group C elements (`FR-016`) appear anywhere.
