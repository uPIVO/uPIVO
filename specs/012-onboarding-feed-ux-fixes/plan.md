# План реализации: Исправления UX онбординга, ленты и пересчёта интересов

**Ветка**: `012-onboarding-feed-ux-fixes` | **Дата**: 2026-12-26 | **Спецификация**: [spec.md](./spec.md)

**Входные данные**: Спецификация фичи `/specs/012-onboarding-feed-ux-fixes/spec.md` и исследовательские досье кодовой базы (`research.md`).

## Краткое описание (Summary)

Фича устраняет шесть взаимосвязанных UX- и функциональных проблем в онбординге, ленте и персонализации интересов:
1. **Отложенная атомарная регистрация (US1)**: расширение существующего публичного эндпоинта `POST /api/auth/register` опциональными полями `sources`, `interests` и `complete_onboarding=true` (создание `User` + `UserSource` + `UserInterest` в одной транзакции БД, выпуск `HttpOnly` cookie и постановка `initial_run` вне транзакции); разделение клиентского черновика на оперативную память Redux (`email`, `password`, `confirmPassword`) и `sessionStorage` (согласия, источники, интересы) + `skipAuth: true` для `POST /api/sources/preview`.
2. **Мгновенная клиентская фильтрация ленты (US2)**: разделение `unfilteredPool` и отображаемых `items` в `feedSlice`, проверка `source` + `related_sources`, монотонный `filterRequestId` + отмена устаревших запросов, фоновая догрузка строго в хвост списка и отключение повторной загрузки `fetchFavorites` при смене фильтров.
3. **Ограниченный асинхронный пересчёт интересов (US3)**: пакетный `PUT /api/users/{user_id}/interests`, лёгкий `GET /api/users/{user_id}/interests/recalculation-status`, ограниченный по окну (`INTERESTS_RECALC_WINDOW_DAYS`, `INTERESTS_RECALC_MAX_UNITS`) Celery-пересчёт с Redis-поколением (`generation`) и мягким rate limit (5 запусков / 5 мин), состояние обновления и polling на `/feed` без показа устаревших карточек.
4. **Трёхступенчатая иерархия кнопок и кликабельные `aria-disabled` (US4)**: единые уровни Primary / Secondary Accent / Neutral на токенах Tailwind + `shadcn/ui` и валидационная обратная связь при клике по неактивным основным кнопкам.
5. **Однострочная строка «Обновить ленту» (US5)**: `flex-nowrap justify-between` на `320–390px` с тап-таргетом ≥ 44×44 px и явной подписью для неограниченного демо-режима.
6. **Мгновенное восстановление прокрутки (US6)**: `useLayoutEffect` + `window.scrollTo({ top: scrollY, left: 0, behavior: 'instant' })`.

## Технический контекст (Technical Context)

**Язык / версии**: Python 3.12 (`backend/`), TypeScript (`strict: true`, React 18/19 + Vite, `frontend/`).

**Основные зависимости**:
- Backend: FastAPI, SQLAlchemy 2, Alembic, Pydantic v2 / `pydantic-settings`, Redis, Celery, `uv`.
- Frontend: React, Redux Toolkit (`createAsyncThunk`, `createSelector`), React Router, `axios`, Tailwind CSS + `shadcn/ui` + CSS Custom Properties.

**Хранилище**: PostgreSQL (существующая схема, **без новых миграций Alembic**), Redis (состояние пересчёта интересов, счётчик поколений `generation`, скользящее окно rate limit, кэш верификации источников), браузерный `sessionStorage` (только нечувствительная часть черновика онбординга).

**Тестирование**: `uv run ruff check .` + `uv run pytest` (`backend/`); `npm run typecheck`, `npm run lint`, `npm test` (`frontend/`).

**Целевая платформа**: Веб-приложение (мобильный приоритет 320–390 px + десктоп) + Linux/Docker FastAPI/Celery бэкенд.

**Тип проекта**: Веб-приложение (`backend/` + `frontend/`).

**Цели производительности**:
- Мгновенная локальная фильтрация ленты: `< 100 мс` (SC-004).
- Восстановление прокрутки: `0 мс` видимой анимации (SC-006).
- Пересчёт интересов ограничен окном (`≤ 40` единиц за последние `7` дней, параллелизм `4`) и частотой (`≤ 5` запусков / `5` мин).

**Ограничения**:
- Не добавлять новые публичные HTTP-маршруты вне allowlist Constitution III.
- Не сохранять `email`/`password`/`confirmPassword` в `localStorage`/`sessionStorage`.
- Внешние AI-вызовы только через `app/ai/factory.py` и строго вне открытых транзакций БД.
- Без горизонтального скролла на `320px`, тап-таргеты ≥ `44×44px`, без новых `.scss`-файлов.

**Масштаб / объём**: 6 пользовательских историй (3 P1 + 3 P2), ~15–20 изменяемых файлов в `backend/` и `frontend/`, 0 миграций БД.

## Проверка соответствия Конституции (Constitution Check)

*Гейт проверен до Phase 0 и повторно подтверждён после Phase 1.*

| Принцип Конституции | Статус | Обоснование / примечание |
| --- | --- | --- |
| **I. Shared Data Model & Layer Boundaries** | PASS | Общие `sources`, `feed_items`, `content_clusters` не дублируются; чтение `/api/feed` и `/recalculation-status` не запускает сбор; сохранённые дайджесты не изменяются. |
| **II. Provider-Neutral Connectors & AI Adapters** | PASS | Пересчёт релевантности использует существующий `UserRelevanceService.score_user_content_unit` → `app/ai/factory.py`, все AI-вызовы выполняются вне открытых транзакций БД. |
| **III. Security, Auth & Secret Hygiene** | PASS | Новые публичные маршруты **не добавляются**: расширяется уже разрешённый `POST /api/auth/register` с SSRF-защитой, Redis-кэшем и per-IP rate limit до записи в БД; новые маршруты интересов защищены `Depends(require_same_user)`. Учётные данные черновика (`email`/`password`) хранятся строго в памяти приложения. |
| **IV. Migration-Driven Schema Evolution** | PASS | Изменений схемы PostgreSQL нет; эфемерные статусы и rate limit размещены в Redis по существующему паттерну проекта. |
| **V. Verifiable Quality & Honest Failures** | PASS | Ошибки первичного сбора (`dispatch_failed`) и ошибки AI при пересчёте интересов (`completed_with_warnings` / `failed`) честно фиксируются и отображаются в UI без маскировки под успех; план верификации включает `ruff`, `pytest`, `typecheck`, `lint`, `npm test`. |
| **VI. Spec-First Simplicity (YAGNI)** | PASS | Нет лишних таблиц БД, новых зависимостей или SSE-протоколов; переиспользуются существующие сервисы верификации, `complete_onboarding` и `UserRelevanceService`. |
| **Примечание — Language Policy & SCSS в Конституции v1.4.0** | FLAGGED (осознанное расхождение) | В `.specify/memory/constitution.md` (v1.4.0) указаны английский язык для артефактов Spec Kit и `SCSS` для фронтенда, тогда как `AGENTS.md`, `spec.md` и актуальная кодовая база (`Tailwind CSS + shadcn/ui`) используют русский язык документации и Tailwind CSS. Артефакты плана оформлены на русском языке в соответствии с `AGENTS.md` и `spec.md`, а фронтенд-решения опираются на фактический стек Tailwind + `shadcn/ui`; при желании команды стоит обновить Конституцию отдельным PR. |

**ADR-проверка**: каталог `docs/adr/` в рабочем дереве отсутствует; принятых ADR, затрагиваемых фичей, нет. Новых архитектурных решений уровня ADR, противоречащих текущим принципам, не вводится.

## Структура проекта (Project Structure)

### Документация (эта фича)

```text
specs/012-onboarding-feed-ux-fixes/
├── plan.md                      # Этот файл
├── research.md                  # Phase 0: обоснование решений и альтернатив
├── data-model.md                # Phase 1: сущности БД, Redis-ключи и клиентские сторы
├── quickstart.md                # Phase 1: сценарии ручной и автоматической проверки
├── contracts/
│   ├── api-contracts.md         # Phase 1: контракты HTTP API
│   └── ui-contracts.md          # Phase 1: UI-контракты и состояния экранов
└── tasks.md                     # Phase 2 (создаётся командой /speckit-tasks)
```

### Исходный код (затрагиваемые модули репозитория)

```text
backend/
├── app/
│   ├── api/
│   │   ├── auth.py                      # Расширение POST /api/auth/register (атомарный онбординг)
│   │   └── interests.py                 # PUT /api/users/{id}/interests + GET .../recalculation-status
│   ├── core/
│   │   └── config.py                    # Настройки окна, параллелизма, TTL и rate limit пересчёта интересов
│   ├── schemas/
│   │   ├── auth.py                      # Опциональные sources/interests/complete_onboarding и initial_run
│   │   └── interest.py                  # InterestReplaceRequest, InterestReplaceResponse, RecalculationStatusResponse
│   ├── services/
│   │   ├── auth.py                      # Атомарное создание User + UserSource + UserInterest
│   │   ├── user_interests.py            # replace_interests() + вызов ограниченного пересчёта
│   │   ├── user_relevance.py            # Ограниченный пересчёт окна + generation guard + Redis status/rate limit
│   │   └── user_relevance_storage.py    # recent_candidate_units(user_id, max_units, window_days)
│   └── workers/
│       ├── scheduler.py                 # Передача generation в relevance.recalculate_user
│       └── tasks.py                     # Обновление задачи relevance.recalculate_user(user_id, generation)
└── tests/
    ├── test_auth_api.py                 # Тесты атомарной регистрации, rollback на 409/422, fallback при сбое dispatch
    └── test_interests_recalculation.py  # Тесты PUT interests, окна пересчёта, generation guard, rate limit 5/5 мин

frontend/
├── src/
│   ├── api/
│   │   ├── authApi.ts                   # Расширенный payload/response для POST /api/auth/register
│   │   ├── interestsApi.ts              # replaceInterests() (PUT) + fetchInterestsRecalculationStatus() (GET)
│   │   └── sourcesApi.ts                # skipAuth: true для previewSource()
│   ├── components/ui/
│   │   └── button.tsx                   # Поддержка 3-ступенчатой иерархии (secondary accent + aria-disabled)
│   ├── index.css                        # Токен --action-primary-soft-hover (при необходимости)
│   ├── store/
│   │   ├── index.ts                     # Регистрация onboardingDraftSlice
│   │   ├── onboardingDraftSlice.ts      # Черновик регистрации: memory (credentials) + sessionStorage (consents/sources/interests)
│   │   ├── authSlice.ts                 # completeDeferredRegistrationThunk + очистка черновика при login/upgrade
│   │   ├── feedSlice.ts                 # unfilteredPool, filterRequestId, tail-append, skip redundant fetchFavorites
│   │   └── interestsSlice.ts            # replaceInterestsThunk + poll recalculation status
│   └── pages/
│       ├── RegisterPage/RegisterPage.tsx                # Черновик, 3-ступенчатые кнопки, aria-disabled с ошибкой, blocked_draft
│       ├── OnboardingSourcesPage/OnboardingSourcesPage.tsx # Шаг 2 из 3, Back → /register, Secondary «Добавить источник», aria-disabled «Продолжить»
│       ├── OnboardingInterestsPage/OnboardingInterestsPage.tsx # Финал отложенной регистрации, обработка 409 и F5
│       ├── EditInterestsPage/EditInterestsPage.tsx      # Единый PUT интересов + честные тосты
│       └── FeedPage/FeedPage.tsx                        # Однострочный «Обновить ленту» + демо-подпись, polling пересчёта, мгновенная фильтрация, useLayoutEffect scroll
```

**Решение по структуре**: Используется существующая двухкомпонентная структура `backend/` + `frontend/` без создания новых пакетов или слоёв.

## Учёт сложности (Complexity Tracking)

Нарушений принципов Конституции (I–VI) нет. Зафиксировано только документальное расхождение с Конституцией v1.4.0 по языку артефактов Spec Kit (русский по `AGENTS.md` и `spec.md` вместо английского) и устаревшему упоминанию `SCSS` вместо `Tailwind CSS + shadcn/ui`.
