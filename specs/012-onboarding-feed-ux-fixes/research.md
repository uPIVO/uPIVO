# Исследование и архитектурные решения: Исправления UX онбординга, ленты и пересчёта интересов

**Ветка**: `012-onboarding-feed-ux-fixes` | **Дата**: 2026-12-26 | **Спецификация**: [spec.md](./spec.md)

Все технические неопределённости из этапа планирования разрешены на основе анализа кодовой базы (`backend/app/*`, `frontend/src/*`) и ограничений Конституции проекта.

---

## 1. Отложенная атомарная регистрация в конце онбординга

### Decision
Расширить существующий публичный эндпоинт `POST /api/auth/register` опциональными полями `sources`, `interests` и `complete_onboarding: bool = False`, сохраняя полную обратную совместимость для вызовов с `{ email, password }`.

При `complete_onboarding=True`:
1. До открытия пишущей транзакции БД выполняется валидация `email`/`password`, нормализация интересов и SSRF-защищённая проверка источников через существующий `verify_source_url` (с Redis-кэшем от шага 2 и per-IP rate limiting).
2. Внутри одной атомарной транзакции БД создаются `User(is_guest=False)`, привязываются `Source` + `UserSource` (с дедупликацией) и `UserInterest` (с дедупликацией). При `DuplicateEmailError` (`409`), ошибке валидации (`422`) или ошибке БД выполняется полный `rollback()`, аккаунт не создаётся.
3. После `commit()` вне транзакции БД выпускается `HS256` JWT, устанавливается `HttpOnly; SameSite=Lax` cookie и вызывается `complete_onboarding(...)` для постановки задачи `pipeline.run_onboarding_initial_run`. Если постановка фоновой задачи падает после коммита, запрос всё равно возвращает `201 Created` с установленной cookie и `initial_run.status = "failed"` (`reason_code = "dispatch_failed"`, `can_retry = True`).

### Rationale
- **Соблюдение Constitution III**: Конституция явно фиксирует закрытый список публичных эндпоинтов (`/api/auth/register`, `/api/auth/login`, `/api/auth/logout`, health, `POST /api/sources/preview`, `POST /api/onboarding/guest-complete`). Расширение `/api/auth/register` не добавляет новый публичный маршрут и не требует правки Конституции.
- **Атомарность (FR-005)**: Полностью исключает «осиротевшие» пустые аккаунты при уходе со шага 2 или ошибке привязки источников/интересов.
- **Упрощение `blocked_draft` (FR-006)**: Регистрация из заблокированного гостевого черновика может использовать тот же атомарный вызов вместо хрупкого клиентского цикла `migrateGuestDataToAccount`.
- **Обратная совместимость**: Существующие интеграционные тесты и клиенты `POST /api/auth/register` с `{ email, password }` продолжают получать `201` с `{ id, email, created_at }` без установки cookie.

### Alternatives Considered
- **Новый публичный эндпоинт `POST /api/onboarding/register-complete`**: Чище по разделению OpenAPI-схем, но нарушает закрытый allowlist публичных маршрутов в Constitution III (потребовал бы MINOR-правки конституции).
- **Клиентская оркестрация (`register → login → POST sources → POST interests → complete`)**: Нарушает требование FR-005 об атомарности — при сбое после `register` в БД остаётся частично заполненный аккаунт.

---

## 2. Хранение черновика онбординга на фронтенде и `POST /api/sources/preview`

### Decision
- Вынести черновик отложенной регистрации в отдельный Redux-слайс `onboardingDraftSlice`:
  - **Строго в оперативной памяти (Redux, без записи в Web Storage)**: `email`, `password`, `confirmPassword`, флаг `isRegistrationFlow`.
  - **В `sessionStorage` (`upivo_register_draft_v1`, время жизни вкладки)**: `acceptedTerms`, `acceptedPrivacy`, проверенный список `sources`, список `interests`.
- Очищать обе части черновика при успешной регистрации, входе (`loginThunk.fulfilled`), апгрейде гостя (`upgradeGuestThunk.fulfilled`) или переходе в демо-режим.
- В `frontend/src/api/sourcesApi.ts` добавить `skipAuth: true` для `previewSource()`, чтобы неавторизованный пользователь с протухшей cookie не получал каскадный `401 → sessionExpired()` на шаге 2.

### Rationale
- Соответствует FR-002, FR-003, FR-004 и FR-007: персональные учётные данные (`email`, `password`) никогда не попадают в `sessionStorage`/`localStorage` (защита от утечки через DevTools/XSS и соблюдение 152-ФЗ), переживают переходы к `/documents` и «Назад» внутри SPA, а после `F5` пользователь сохраняет набранные источники/интересы и просто повторно вводит почту и пароль на шаге 1.
- Бэкенд `POST /api/sources/preview` уже поддерживает неавторизованные вызовы с SSRF-защитой, Redis-кэшем и лимитом `30 req/min` на IP (`backend/app/api/users.py:L131-L164`).

### Alternatives Considered
- **Хранить `email` в `sessionStorage`**: Отклонено — по уточнению спецификации (FR-007) и почта, и пароль хранятся строго в памяти приложения.
- **Передавать форму через `location.state`**: Отклонено — теряется при цепочке переходов `/register → /documents → back` или `/register → /onboarding/sources → /onboarding/interests → back → back`.

---

## 3. Трёхступенчатая иерархия кнопок и кликабельные `aria-disabled` кнопки

### Decision
Использовать существующую дизайн-систему на Tailwind CSS + `shadcn/ui` + CSS Custom Properties (`frontend/src/index.css`) без добавления новых `.scss`-файлов:
- **Уровень 1 (Primary)**: активное состояние `bg-action-primary text-text-on-action hover:bg-action-primary-pressed` (`#c84308` / `#a63606`); визуально неактивное состояние при `aria-disabled="true"` — `bg-surface-muted text-text-muted border border-border-default cursor-not-allowed` (нейтральный серый, не оранжевый). Нативный атрибут `disabled` используется только во время сетевой отправки (`isLoading` / `submitting`), чтобы клик по неактивной кнопке оставался доступным и показывал текстовую причину блокировки.
- **Уровень 2 (Secondary Accent, «Добавить источник»)**: `bg-action-primary-soft text-action-primary border border-action-primary-border` (`#fff3ec` / `#c84308` / `#f3b594`) + hover-токен `--action-primary-soft-hover` (`#ffe7d9`). Отчётливо выделяется на белом/светлом фоне, но визуально уступает залитому оранжевому Primary.
- **Уровень 3 (Neutral / Auxiliary)**: `bg-surface-subtle text-text-primary border border-border-default hover:bg-surface-muted` или `variant="ghost"`.

### Rationale
- Все базовые семантические токены (`--action-primary-soft`, `--action-primary-border`, `--surface-muted`, `--border-default`) уже определены в `frontend/src/index.css:L25-L28`.
- Использование `aria-disabled="true"` вместо нативного `disabled` — стандартный паттерн доступности (WAI-ARIA) для кликабельных заблокированных кнопок с валидационной обратной связью (FR-009, FR-010).

### Alternatives Considered
- **Отдельный компонент кнопки вне `shadcn/ui`**: Отклонено по YAGNI и правилам `AGENTS.md` — достаточно добавить/уточнить варианты в существующем `frontend/src/components/ui/button.tsx` и стилях страниц.

---

## 4. Однострочная раскладка «Обновить ленту» и подпись квоты/демо

### Decision
- В `FeedPage.tsx` заменить контейнер `flex flex-wrap items-center gap-x-3 gap-y-1.5` на `flex flex-nowrap items-center justify-between gap-2 min-w-0`.
- Кнопка слева: `min-h-11 min-w-11 shrink-0 whitespace-nowrap px-3` (сохраняет тап-таргет ≥ 44×44 px и не сжимается).
- Подпись справа: `min-w-0 flex-1 text-right text-caption leading-tight text-text-muted` — остаётся на той же горизонтальной линии справа, при нехватке ширины (320–390 px) аккуратно переносит текст внутри правого слота без переноса под кнопку и без горизонтального скролла.
- В `manualRunStatusCaption`: при `block_reason === null && isGuestUnrestricted === true` возвращать точную строку `'Ограничения на обновление выключены для демонстрации'` (FR-013).

### Rationale
- Решает проблему переноса подписи под кнопку на `390px` и обеспечивает безопасное отображение длинной подписи статуса на `320px` без overflow (FR-012, SC-003).

### Alternatives Considered
- **Уменьшение кнопки ниже 44 px или обрезка подписи через `truncate`**: Отклонено — нарушает требование доступности (≥44×44 px) и делает подпись демо-режима нечитаемой.

---

## 5. Мгновенная клиентская фильтрация ленты и стабильная фоновая догрузка в хвост

### Decision
- Хранить в `feedSlice` раздельно:
  - `unfilteredPool: FeedCardItem[]` — пул уже загруженных карточек без фильтров (обновляется при первичной загрузке, догрузке, SSE `mergeCardReady`/`flushPendingNewItems`, а также пополняется уникальными карточками из фоновых ответов).
  - `items: FeedCardItem[]` — текущий отображаемый список.
  - `filterRequestId: number` — монотонный счётчик поколения активного запроса фильтрации.
  - `isBackgroundSyncing: boolean` — флаг фоновой догрузки (отдельно от начальной загрузки).
- При изменении/сбросе фильтров:
  1. Инкрементировать `filterRequestId`, отменить предыдущий незавершённый thunk `loadFeedPage` через `promise.abort()`.
  2. Синхронно отфильтровать `unfilteredPool` чистым предикатом `matchesFeedFilters(card, filters)`, проверяя `card.source` и весь массив `card.related_sources` (согласовано с `backend/app/services/feed.py:L252-L260`). Записать результат в `state.items` немедленно (< 10 мс).
  3. Запустить фоновый `GET /api/feed?...&offset=0&limit=20` с `filterRequestId`. Если `state.items.length === 0`, показывать `FeedSkeleton`, а не пустое состояние, пока `isBackgroundSyncing === true`.
  4. По приходе ответа: если `requestId !== state.filterRequestId`, игнорировать ответ; иначе добавить в конец `state.items` только карточки, чьих `id` ещё нет в `state.items` (строго tail-append без перестановки верхних карточек), обновить `offset` и `hasMore` для дальнейшего infinite scroll.
- В `loadFeedPage` изменить условие гидрации избранного с `reset || !state.feed.favoritesHydrated` на `!state.feed.favoritesHydrated` (FR-017), а батчи `fetchFeedbackBatch` запрашивать только для вновь добавленных `id`.

### Rationale
- Устраняет все три корневые причины задержки, выявленные в анализе: повторную загрузку до 100 записей избранного, отсутствие мгновенного отклика до завершения водопада запросов и прыжки верхних карточек после ответа сервера (FR-014..FR-017, SC-004).

### Alternatives Considered
- **Полностью клиентская фильтрация без фонового запроса**: Отклонено — если на сервере есть более глубокие подходящие карточки за пределами загруженных первых 20, пользователь их не увидит.
- **Полная замена `state.items` ответом сервера**: Отклонено — вызывает визуальный скачок верхних карточек через 0.5–1 с (нарушает FR-015).

---

## 6. Ограниченный асинхронный пересчёт релевантности интересов

### Decision
- **Консолидированное сохранение (`PUT /api/users/{user_id}/interests`)**: Новый эндпоинт атомарно синхронизирует полный список интересов пользователя за один запрос (добавляет новые, удаляет отсутствующие, сохраняет неизменённые). Существующие `POST`/`PATCH`/`DELETE` сохраняются для обратной совместимости и используют тот же внутренний триггер пересчёта.
- **Сброс оценок за пределами окна**: При фактическом изменении набора интересов существующий `invalidate_user_relevance(session, user_id)` сбрасывает `relevance_score = NULL`, `rank_score = NULL`, `reason = NULL` для всех записей пользователя — тем самым публикации вне актуального окна автоматически получают нейтральное базовое значение `DEFAULT_RELEVANCE_SCORE = 0.5` в `ranking.py` (FR-018).
- **Ограниченное окно пересчёта (FR-019)**: Новые настройки в `backend/app/core/config.py`:
  - `INTERESTS_RECALC_WINDOW_DAYS = 7` (дни свежести публикаций/кластеров);
  - `INTERESTS_RECALC_MAX_UNITS = 40` (верхний предел карточек за один пересчёт, покрывает 2 страницы ленты);
  - `INTERESTS_RECALC_CONCURRENCY = 4` (ограничение параллелизма AI-вызовов);
  - `INTERESTS_RECALC_RATE_LIMIT_COUNT = 5` и `INTERESTS_RECALC_RATE_LIMIT_WINDOW_SECONDS = 300` (5 запусков за 5 минут на пользователя);
  - `INTERESTS_RECALC_STATUS_TTL_SECONDS = 600`.
- **Отвязка от заглушки `viewed_status_provider`**: Вместо тупиковой проверки `if self._viewed_status_provider is None: return False` задача `relevance.recalculate_user(user_id, generation)` выбирает кандидатов через `UserRelevanceCatalog.recent_candidate_units(user_id, max_units, window_days)` (только включённые источники, непустая выжимка, упорядочены по свежести `DESC`, `LIMIT max_units`).
- **Версионирование (`generation`), статус и rate limit в Redis (без миграций БД)**:
  - `upivo:interests_recalc_gen:{user_id}` — монотонный `INCR` при каждом новом запуске; воркер сверяет `generation` до старта и вокруг каждой единицы и немедленно прерывает устаревший цикл (плюс существующий `InterestGuardedRepository` проверяет `interests_input_fingerprint` под `users FOR UPDATE`).
  - `upivo:interests_recalc_status:{user_id}` — JSON-статус (`idle | queued | running | completed | completed_with_warnings | failed | rate_limited`, `generation`, `total_units`, `processed_units`, `failed_units`, `retry_after_seconds`, `message`, `updated_at`) с TTL 600 с.
  - `upivo:interests_recalc_rl:{user_id}` — Redis sorted set (скользящее окно 300 с, лимит 5). При превышении интересы всё равно сохраняются в БД, статус фиксируется как `rate_limited`, возвращается `retry_after_seconds`.
- **Опрос статуса и UI ленты (FR-021)**:
  - Лёгкий эндпоинт `GET /api/users/{user_id}/interests/recalculation-status` читает статус из Redis.
  - Пока статус `queued` или `running`, `FeedPage` не показывает устаревший список карточек (отображает состояние обновления + `FeedSkeleton` + баннер/тост «Подстраиваем ленту под новые интересы…»), опрашивает статус раз в 2 с (с очисткой таймера на unmount) и по переходу в терминальный статус автоматически вызывает `loadFeedPage({ reset: true })`.

### Rationale
- Не требует новой таблицы БД и миграции Alembic (Constitution IV, VI — YAGNI), полностью соответствует существующему паттерну ephemeral-статусов (`enrichment_status_ttl_seconds`) и rate limits в Redis.
- Все внешние вызовы AI выполняются через существующий `UserRelevanceService.score_user_content_unit` (Constitution II — вне открытых транзакций БД, через `app/ai/factory.py`).
- Исключает N избыточных пересчётов при пакетном редактировании и защищает бюджет LLM от спама и обработки всего исторического архива.

### Alternatives Considered
- **Таблица `user_interest_recalc_runs` в PostgreSQL**: Отклонено по YAGNI — статус пересчёта интереса живёт минуты (как `enrichment_status`), не требует исторического аудита в БД; Redis обеспечивает атомарный `INCR`, TTL и скользящее окно rate limit без миграции схемы.
- **Синхронный пересчёт в HTTP-запросе сохранения интересов**: Отклонено — до 40 LLM-вызовов займут 10–30+ секунд и приведут к таймаутам HTTP-запроса.
- **SSE-стриминг пересчёта интересов**: Отклонено по YAGNI — короткий polling (2 с) лёгкого Redis-эндпоинта проще, надёжнее переживает переходы между `/interests/edit` → `/interests` → `/feed` и явно согласован в Clarifications спецификации.

---

## 7. Мгновенное восстановление позиции прокрутки ленты

### Decision
- В `frontend/src/pages/FeedPage/FeedPage.tsx` заменить `useEffect` восстановления прокрутки (`L483-L492`) на `useLayoutEffect`.
- Вызывать `window.scrollTo({ top: scrollY, left: 0, behavior: 'instant' })`, явно перекрывая глобальное CSS-правило `html { scroll-behavior: smooth }` из `frontend/src/index.css:L294-L297`.
- Сохранять условие `scrollY > 0 && cardItems.length > 0 && !scrollRestoredRef.current`, чтобы при `scrollY === 0` не было лишних вызовов.

### Rationale
- `useLayoutEffect` выполняется синхронно после коммита DOM и до отрисовки кадра браузером, а `behavior: 'instant'` отключает плавную прокрутку для этого вызова — пользователь сразу видит нужную карточку без пролёта сверху и без мелькания (FR-022, SC-006).

### Alternatives Considered
- **Удалить `scroll-behavior: smooth` глобально**: Отклонено — может повлиять на якорные переходы на других страницах; локальный `behavior: 'instant'` точечный и безопасный.
