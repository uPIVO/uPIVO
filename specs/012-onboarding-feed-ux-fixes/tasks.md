# Задачи: Исправления UX онбординга, ленты и пересчёта интересов

**Входные документы**: `/specs/012-onboarding-feed-ux-fixes/` (`plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/api-contracts.md`, `contracts/ui-contracts.md`, `quickstart.md`)

**Тесты**: Целевые автоматические тесты (`pytest` для бэкенда, `vitest` + `tsc --noEmit` для фронтенда) включены в каждую историю, включая негативные и инвариантные проверки для критической логики (атомарный rollback при конфликте/валидации в `POST /api/auth/register`, отсутствие `email`/`password` в `sessionStorage`, Redis `generation`-guard и rate limit 5 запусков / 5 мин).

**Организация**: Задачи сгруппированы по пользовательским историям (US1–US6 в порядке приоритета P1 → P2) для независимой реализации и проверки, а в разделе «Стратегия реализации» сведены в непересекающиеся батчи по слоям (`BE` / `FE`).

## Формат: `[ID] [P?] [Story] Описание с точным путём файла`

- **[P]**: Задача может выполняться параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]**: Пользовательская история (`[US1]`–`[US6]`), указывается только в фазах историй

---

## Phase 1: Setup (Общая конфигурация и дизайн-токены)

**Цель**: Добавить параметры конфигурации пересчёта интересов на бэкенде и базовые токены/варианты 3-ступенчатой иерархии кнопок на фронтенде.

- [x] T001 [P] Добавить настройки окна, параллелизма, TTL и мягкого rate limit пересчёта интересов (`interests_recalc_window_days`, `interests_recalc_max_units`, `interests_recalc_concurrency`, `interests_recalc_rate_limit_count`, `interests_recalc_rate_limit_window_seconds`, `interests_recalc_status_ttl_seconds`) в `backend/app/core/config.py`
- [x] T002 [P] Добавить CSS-токен `--action-primary-soft-hover` в `frontend/src/index.css` и поддержку вариантов 3-ступенчатой иерархии кнопок (Tier 2 Secondary Accent и визуально неактивного `aria-disabled` состояния) в `frontend/src/components/ui/button.tsx`

---

## Phase 2: Foundational (Блокирующие предпосылки)

**Цель**: Подготовить общие схемы контрактов API и исправить флаг авторизации превью источников до начала работы над историями.

**⚠️ КРИТИЧНО**: Работа над US1 и US3 опирается на схемы и клиентские предпосылки из этой фазы.

- [x] T003 [P] Передать `skipAuth: true` в `previewSource()` в `frontend/src/api/sourcesApi.ts` (по `contracts/api-contracts.md`), чтобы неавторизованный пользователь с протухшей cookie не получал ложный `401 → sessionExpired()`
- [x] T004 [P] Расширить `RegisterRequest` (опциональные `sources`, `interests`, `complete_onboarding`) и `RegisteredUser` (опциональные `token`, `token_type`, `is_guest`, `initial_run`) в `backend/app/schemas/auth.py` согласно `contracts/api-contracts.md`
- [x] T005 [P] Добавить схемы `InterestReplaceRequest`, `InterestReplaceResponse` и `InterestsRecalculationStatusResponse` в `backend/app/schemas/interest.py` согласно `contracts/api-contracts.md` и `data-model.md` (`InterestsRecalculationStatus.status`, `InterestsRecalculationStatus.generation`, `InterestsRecalculationStatus.total_units`, `InterestsRecalculationStatus.processed_units`, `InterestsRecalculationStatus.failed_units`, `InterestsRecalculationStatus.retry_after_seconds`, `InterestsRecalculationStatus.message`, `InterestsRecalculationStatus.updated_at`)

**Checkpoint**: Базовые настройки, токены и схемы готовы — можно переходить к реализации историй.

---

## Phase 3: User Story 1 — Отложенная регистрация и сохранение черновика в онбординге (Priority: P1) 🎯 MVP

**Цель**: Отложить создание аккаунта до финала шага 3 («Интересы и темы») с атомарной транзакцией на бэкенде и разделённым хранением черновика (учётные данные строго в памяти Redux, согласия/источники/интересы в `sessionStorage`), сохранив гостевые сценарии и апгрейд живого гостя.

**Независимая проверка**: Пройти регистрацию с переходом к юридическим документам и обратно, добавить источник на шаге 2, вернуться по «Назад» на шаг 1, отредактировать почту и завершить шаг 3 — аккаунт создаётся только на шаге 3, при занятой почте (`409`) аккаунт не создаётся и черновик сохраняется.

### Тесты для User Story 1 ⚠️

- [x] T006 [P] [US1] Добавить интеграционные и негативные тесты расширенного `POST /api/auth/register` (атомарное создание аккаунта + источников + интересов, полный rollback при `409` занятой почты и `422` невалидного источника/интереса, выдача cookie + `initial_run.status="failed"`/`reason_code="dispatch_failed"`/`can_retry=true` при сбое dispatch, обратная совместимость без `complete_onboarding`) в `backend/tests/test_auth_api.py`
- [x] T007 [P] [US1] Добавить модульные и инвариантные тесты `onboardingDraftSlice` (инвариант: `email`, `password`, `confirmPassword` никогда не записываются в `sessionStorage`/`localStorage`; согласия/источники/интересы восстанавливаются после `F5` и полностью очищаются после регистрации, входа, апгрейда гостя или сброса) в `frontend/src/store/__tests__/onboardingDraftSlice.test.ts`

### Реализация User Story 1

- [x] T008 [US1] Реализовать атомарную функцию регистрации с привязкой источников и интересов в одной транзакции БД (с предварительной SSRF-проверкой `verify_source_url` и per-IP rate limit до транзакции, соблюдая ограничения `data-model.md`: `users.email`, `users.password_hash`, `users.is_guest`, `sources.url`, `user_sources.enabled`, `user_interests.text`) в `backend/app/services/auth.py`
- [x] T009 [US1] Обновить обработчик `POST /api/auth/register` в `backend/app/api/auth.py`: при `complete_onboarding=True` вызывать атомарный сервис, после коммита вне транзакции выпускать JWT + устанавливать `HttpOnly` cookie и запускать `complete_onboarding(...)`, перехватывая сбой dispatch с возвратом `201` и `initial_run` по `data-model.md` (`user_initial_runs.status`, `user_initial_runs.reason_code`, `user_initial_runs.can_retry`)
- [x] T010 [P] [US1] Обновить `register()` и типы запроса/ответа в `frontend/src/api/authApi.ts` под расширенный контракт `POST /api/auth/register` (`contracts/api-contracts.md`)
- [x] T011 [P] [US1] Создать `frontend/src/store/onboardingDraftSlice.ts` и подключить его в `frontend/src/store/index.ts`, строго разделив поля в оперативной памяти Redux (`OnboardingRegisterDraft.isRegistrationFlow`, `OnboardingRegisterDraft.email`, `OnboardingRegisterDraft.password`, `OnboardingRegisterDraft.confirmPassword`) и `sessionStorage` (`OnboardingRegisterDraft.acceptedTerms`, `OnboardingRegisterDraft.acceptedPrivacy`, `OnboardingRegisterDraft.sources`, `OnboardingRegisterDraft.interests`) согласно `data-model.md`
- [x] T012 [US1] Добавить `completeDeferredRegistrationThunk` и очистку `onboardingDraftSlice` при `loginThunk.fulfilled`, `upgradeGuestThunk.fulfilled` и переходе в демо-режим в `frontend/src/store/authSlice.ts`
- [x] T013 [US1] Обновить `frontend/src/pages/RegisterPage/RegisterPage.tsx`: чтение/запись формы в `onboardingDraftSlice` (сохранение при переходах к `/documents` и «Назад»), переход нового пользователя на `/onboarding/sources` без создания аккаунта, перевод `blocked_draft` на атомарный `completeDeferredRegistrationThunk` и сохранение `live_guest` апгрейда (`contracts/ui-contracts.md`)
- [x] T014 [US1] Обновить `frontend/src/pages/OnboardingSourcesPage/OnboardingSourcesPage.tsx` и `frontend/src/pages/OnboardingInterestsPage/OnboardingInterestsPage.tsx`: шаг 2/3 отложенной регистрации с возвратом «Назад» → `/register`, локальный черновик источников/интересов с дедупликацией, финальная отправка `completeDeferredRegistrationThunk`, обработка `409` занятой почты (с возвратом на `/register` или `/login` без потери черновика) и восстановление после `F5`

**Checkpoint**: User Story 1 полностью функциональна и проверяема независимо (MVP).

---

## Phase 4: User Story 2 — Мгновенная фильтрация ленты со стабильной фоновой догрузкой (Priority: P1)

**Цель**: Обеспечить мгновенную клиентскую фильтрацию уже загруженных карточек ленты (включая объединённые кластеры по `related_sources`), стабильную фоновую догрузку недостающих карточек строго в хвост списка и отсутствие лишних запросов избранного.

**Независимая проверка**: На ленте с карточками разных платформ/источников переключить фильтр — список обновляется < 100 мс, верхние карточки не прыгают после фонового ответа, дубликатов нет, `GET /api/favorites` не вызывается повторно.

### Тесты для User Story 2 ⚠️

- [x] T015 [P] [US2] Добавить модульные тесты `matchesFeedFilters` и редьюсеров/thunks `feedSlice` (фильтрация по `source` и `related_sources`, tail-append без перестановки верхних карточек и дубликатов, отбрасывание устаревшего ответа по `filterRequestId`, пропуск `fetchFavorites` при `favoritesHydrated === true`) в `frontend/src/store/__tests__/feedSlice.filter.test.ts`
- [x] T016 [P] [US2] Добавить UI-тест сценариев фильтрации `FeedPage` (мгновенное обновление, показ `FeedSkeleton` вместо «Ничего не найдено» при 0 локальных совпадений во время фонового запроса, стабильность верхних карточек, мгновенное снятие фильтра) в `frontend/src/pages/FeedPage/__tests__/FeedPage.filtering.test.tsx`

### Реализация User Story 2

- [x] T017 [US2] Реализовать чистый предикат `matchesFeedFilters` (проверка `card.source` и `card.related_sources`), раздельный пул, монотонный токен запроса, tail-append с дедупликацией и гидрацию избранного только при `!favoritesHydrated` согласно `data-model.md` (`FeedFilterPoolState.unfilteredPool`, `FeedFilterPoolState.items`, `FeedFilterPoolState.filterRequestId`, `FeedFilterPoolState.isBackgroundSyncing`, `FeedFilterPoolState.favoritesHydrated`) в `frontend/src/store/feedSlice.ts`
- [x] T018 [US2] Интегрировать мгновенную клиентскую фильтрацию, отмену предыдущего фонового запроса через `promise.abort()` и отображение `FeedSkeleton` при 0 локальных совпадений во время `isBackgroundSyncing` в `frontend/src/pages/FeedPage/FeedPage.tsx` (`contracts/ui-contracts.md`)

**Checkpoint**: User Story 2 работает независимо и не ломает бесконечную прокрутку и SSE-карточки.

---

## Phase 5: User Story 3 — Реальный пересчёт ленты при изменении интересов (Priority: P1)

**Цель**: Консолидировать сохранение правок интересов в один запрос `PUT /api/users/{user_id}/interests`, запустить ограниченный по окну асинхронный Celery-пересчёт релевантности с Redis-версионированием и мягким rate limit (5 запусков / 5 мин), показывать честный статус и обновлять ленту без перемешивания старых карточек.

**Независимая проверка**: Отредактировать несколько интересов за одно сохранение → уходит один `PUT`, на `/feed` отображается состояние обновления с баннером «Подстраиваем ленту под новые интересы…» и polling статуса, по завершении карточки по новым интересам поднимаются выше, число пересчитанных единиц ≤ `INTERESTS_RECALC_MAX_UNITS`.

### Тесты для User Story 3 ⚠️

- [x] T019 [P] [US3] Добавить интеграционные и негативные тесты пересчёта интересов (`PUT /api/users/{id}/interests` одним циклом, сброс оценок вне окна в `NULL`, соблюдение лимита `max_units`/`window_days`, прерывание устаревшего `generation`, мягкий rate limit 5/5 мин с сохранением интересов, честные статусы `failed`/`completed_with_warnings` при ошибке AI, пустой список интересов) в `backend/tests/test_interests_recalculation.py`
- [x] T020 [P] [US3] Добавить UI-тесты `EditInterestsPage` и polling статуса пересчёта на `FeedPage` (один `PUT`, честные тосты для `queued`/`rate_limited`/`idle`, скрытие устаревших карточек с баннером «Подстраиваем ленту под новые интересы…» и автоперезагрузка ленты по завершении) в `frontend/src/pages/EditInterestsPage/__tests__/EditInterestsPage.recalculation.test.tsx`

### Реализация User Story 3

- [x] T021 [US3] Добавить выборку актуального окна `recent_candidate_units(user_id, max_units, window_days)` (только включённые `user_sources.enabled = true` по `data-model.md`, непустая выжимка, сортировка по свежести `DESC`, `LIMIT max_units`) в `backend/app/services/user_relevance_storage.py`
- [x] T022 [US3] Реализовать в `backend/app/services/user_relevance.py` Redis-управление состоянием пересчёта (`data-model.md`: `InterestsRecalculationGeneration`, `InterestsRecalculationStatus.status`, `InterestsRecalculationStatus.generation`, `InterestsRecalculationStatus.total_units`, `InterestsRecalculationStatus.processed_units`, `InterestsRecalculationStatus.failed_units`, `InterestsRecalculationStatus.retry_after_seconds`, `InterestsRecalculationStatus.message`, `InterestsRecalculationStatus.updated_at`, `InterestsRecalculationRateLimit`), ограниченный асинхронный пересчёт окна через `UserRelevanceService.score_user_content_unit` с `generation`-проверкой и `asyncio.Semaphore` (вне открытых транзакций БД)
- [x] T023 [US3] Обновить передачу `generation` в `schedule_user_recalculation(user_id, generation)` в `backend/app/workers/scheduler.py` и обновить Celery-задачу `relevance.recalculate_user(user_id, generation)` в `backend/app/workers/tasks.py`
- [x] T024 [US3] Реализовать атомарную синхронизацию `replace_interests(session, user_id, texts)` (по `data-model.md`: `user_interests.text`, сброс `user_item_scores.relevance_score`, `user_item_scores.rank_score`, `user_item_scores.reason` в `NULL`) и подключить ограниченный триггер пересчёта для `replace_interests` и одиночных мутаций в `backend/app/services/user_interests.py`
- [x] T025 [US3] Добавить эндпоинты `PUT /api/users/{user_id}/interests` и `GET /api/users/{user_id}/interests/recalculation-status` под `Depends(require_same_user)` (`contracts/api-contracts.md`) в `backend/app/api/interests.py`
- [x] T026 [P] [US3] Добавить API-функции `replaceInterests()` (`PUT`) и `fetchInterestsRecalculationStatus()` (`GET`) в `frontend/src/api/interestsApi.ts`
- [x] T027 [US3] Добавить `replaceInterestsThunk`, `fetchInterestsRecalculationStatusThunk`, состояние и мемоизированные селекторы (`data-model.md`: `InterestsRecalculationClientState.recalculation`, `InterestsRecalculationClientState.isRecalculating`) в `frontend/src/store/interestsSlice.ts`
- [x] T028 [US3] Перевести `frontend/src/pages/EditInterestsPage/EditInterestsPage.tsx` на единый `replaceInterestsThunk` с честными тостами и добавить в `frontend/src/pages/FeedPage/FeedPage.tsx` опрос статуса пересчёта (каждые 2 с и при возврате на экран, с cleanup), состояние обновления с баннером «Подстраиваем ленту под новые интересы…» без показа устаревших карточек и автозагрузку ленты по завершении (`contracts/ui-contracts.md`)

**Checkpoint**: User Story 3 полностью функциональна — изменение интересов реально пересчитывает и обновляет ленту.

---

## Phase 6: User Story 4 — Визуальная иерархия кнопок и обратная связь по неактивным кнопкам (Priority: P2)

**Цель**: Ввести явную трёхступенчатую иерархию кнопок (Primary / Secondary Accent / Neutral) и кликабельные `aria-disabled` основные кнопки с понятными сообщениями об ошибке на шагах регистрации и добавления источников.

**Независимая проверка**: На `/register` и `/onboarding/sources` кликнуть по неактивным основным кнопкам (не оранжевым) — отображаются конкретные ошибки; «Добавить источник» визуально выделен вторичным акцентом; после выполнения условий основные кнопки переходят в оранжевый Primary.

### Тесты для User Story 4 ⚠️

- [x] T029 [P] [US4] Добавить UI-тесты 3-ступенчатой иерархии кнопок и кликабельных `aria-disabled` состояний с сообщениями об ошибке на `RegisterPage` и `OnboardingSourcesPage` в `frontend/src/pages/RegisterPage/__tests__/RegisterPage.buttons.test.tsx`

### Реализация User Story 4

- [x] T030 [P] [US4] Обновить стили и обработчик клика кнопки отправки (`aria-disabled={!isFormReady}`, нативный `disabled={isLoading}`, понятная ошибка и фокус на первом невалидном поле) в `frontend/src/pages/RegisterPage/RegisterPage.tsx` (`contracts/ui-contracts.md`)
- [x] T031 [P] [US4] Оформить «Добавить источник» в стиле Tier 2 Secondary Accent, а «Продолжить» — с `aria-disabled={items.length === 0}` (нативный `disabled={submitting}`) и сообщением «Добавьте хотя бы один источник, чтобы продолжить» при клике в `frontend/src/pages/OnboardingSourcesPage/OnboardingSourcesPage.tsx` (`contracts/ui-contracts.md`)

**Checkpoint**: User Story 4 проверяема визуально и тестами независимо от бэкенда.

---

## Phase 7: User Story 5 — Однострочная раскладка кнопки «Обновить ленту» и подписи квоты (Priority: P2)

**Цель**: Разместить кнопку «Обновить ленту» слева и подпись квоты/статуса справа на одной горизонтальной строке на мобильных ширинах `320–390px` без горизонтального скролла и с точной подписью для неограниченного демо-режима.

**Независимая проверка**: Открыть `/feed` на ширине `390px` и `320px` в обычном и неограниченном демо-режиме — кнопка слева (≥ 44×44 px), подпись справа на одной строке, в демо-режиме текст «Ограничения на обновление выключены для демонстрации».

### Тесты для User Story 5 ⚠️

- [x] T032 [P] [US5] Добавить/обновить тесты однострочной раскладки и точного текста «Ограничения на обновление выключены для демонстрации» при `isGuestUnrestricted === true` в `frontend/src/pages/FeedPage/FeedPage.manualRun.test.tsx`

### Реализация User Story 5

- [x] T033 [US5] Обновить контейнер строки ручного обновления на `flex-nowrap items-center justify-between gap-2 min-w-0` (`min-h-11 min-w-11 shrink-0` у кнопки, `min-w-0 flex-1 text-right` у подписи) и вернуть «Ограничения на обновление выключены для демонстрации» в `manualRunStatusCaption` при `block_reason === null && isGuestUnrestricted` в `frontend/src/pages/FeedPage/FeedPage.tsx` (`contracts/ui-contracts.md`)

**Checkpoint**: User Story 5 завершена и проверена.

---

## Phase 8: User Story 6 — Мгновенное восстановление позиции прокрутки ленты (Priority: P2)

**Цель**: Восстанавливать сохранённую позицию прокрутки ленты мгновенно до отрисовки кадра без видимой плавной анимации от верха страницы.

**Независимая проверка**: Прокрутить `/feed` вниз на 2–3 экрана, открыть `/item/:id`, нажать «Назад» — лента открывается ровно на прежней карточке за 0 мс анимации.

### Тесты для User Story 6 ⚠️

- [x] T034 [P] [US6] Добавить тест мгновенного восстановления прокрутки (`window.scrollTo` с `behavior: 'instant'`, отсутствие вызова при `scrollY === 0`) в `frontend/src/pages/FeedPage/__tests__/FeedPage.scroll.test.tsx`

### Реализация User Story 6

- [x] T035 [US6] Перенести восстановление `FeedFilterPoolState.scrollY` (по `data-model.md`) из `useEffect` в `useLayoutEffect` и вызывать `window.scrollTo({ top: scrollY, left: 0, behavior: 'instant' })` в `frontend/src/pages/FeedPage/FeedPage.tsx` (`contracts/ui-contracts.md`)

**Checkpoint**: Все 6 пользовательских историй реализованы и покрыты целевыми тестами.

---

## Phase 9: Polish & Cross-Cutting Verification (Финальная проверка)

**Цель**: Прогнать полный набор проверок качества бэкенда и фронтенда и валидировать сквозные сценарии из `quickstart.md`.

- [x] T036 [P] Выполнить проверки бэкенда (`uv run ruff check .` и `uv run pytest` в `backend/`) и исправить возможные регрессии
- [x] T037 [P] Выполнить проверки фронтенда (`npm run typecheck`, `npm run lint`, `npm test` в `frontend/`) и исправить возможные регрессии
- [x] T038 Проверить все сквозные сценарии и крайние случаи из `specs/012-onboarding-feed-ux-fixes/quickstart.md` (мобильная вёрстка `320px`/`390px`, отсутствие `email`/`password` в `sessionStorage`, сохранность гостевого онбординга и `live_guest` апгрейда)

---

## Зависимости и порядок выполнения

### Зависимости между фазами

- **Phase 1 (Setup)** и **Phase 2 (Foundational)** выполняются первыми и разблокируют все истории.
- **US1 (BE)** и **US3 (BE)** не пересекаются по файлам и могут выполняться параллельно на одном или разных бэкенд-воркерах.
- **US1 (FE)** и **US4 (FE)** касаются общих страниц (`RegisterPage.tsx`, `OnboardingSourcesPage.tsx`), поэтому их лучше выполнять последовательно в одном FE-потоке.
- **US2 (FE)**, **US3 (FE)**, **US5 (FE)** и **US6 (FE)** касаются `FeedPage.tsx`, поэтому правки `FeedPage.tsx` выполняются последовательно без конфликтов слияния.

### Пример параллельного запуска внутри историй

```text
# Phase 1 + Phase 2 (полностью параллельно между BE и FE):
BE: T001, T004, T005
FE: T002, T003

# После Phase 2 — параллельный прогресс BE и FE:
BE (US1): T006 → T008 → T009
BE (US3): T019 → T021 → T022 → T023 → T024 → T025
FE (US1+US4): T007, T010, T011 → T012 → T013, T014 → T029, T030, T031
```

---

## Стратегия реализации (Execution Batches по слоям)

Для минимизации конфликтов файлов и количества волн оркестрации задачи разбиваются на 4 чистых батча с явным владением слоями (`BE` в `backend/`, `FE` в `frontend/`):

| Батч | Слой | Включённые задачи | Параллельность | Основная проверка |
| --- | --- | --- | --- | --- |
| **Batch 1 — BE Core (US1 + US3)** | `BE` (`backend/`) | `T001`, `T004`, `T005`, `T006`, `T008`, `T009`, `T019`, `T021`–`T025`, `T036` | Параллельно с **Batch 2 (FE Onboarding)** | `uv run ruff check .` + `uv run pytest` (вкл. `test_auth_api.py`, `test_interests_recalculation.py`) |
| **Batch 2 — FE Onboarding & Buttons (US1 + US4)** | `FE` (`frontend/`) | `T002`, `T003`, `T007`, `T010`–`T014`, `T029`–`T031` | Параллельно с **Batch 1 (BE Core)** (контракты уже зафиксированы в `contracts/api-contracts.md`) | `npm run typecheck` + `vitest` (`onboardingDraftSlice.test.ts`, `RegisterPage.buttons.test.tsx`) |
| **Batch 3 — FE Feed, Interests & Scroll (US2 + US3 + US5 + US6)** | `FE` (`frontend/`) | `T015`–`T018`, `T020`, `T026`–`T028`, `T032`–`T035`, `T037` | После **Batch 2** (использует общий `FeedPage.tsx` и `frontend/src/store/index.ts`; на том же тёплом FE-воркере) | `npm run typecheck` + `npm run lint` + `npm test` |
| **Batch 4 — E2E & Cross-Cutting Verification** | `QA / Main` | `T038` | После **Batch 1** и **Batch 3** | Ручная/живая проверка сценариев из `quickstart.md` |

**Рекомендуемый MVP**: завершение **Batch 1 (US1)** + **Batch 2 (US1 + US4)** сразу закрывает критический баг отложенной регистрации и иерархии кнопок онбординга; **Batch 1 (US3)** + **Batch 3** доводят фичу до 100% готовности.
