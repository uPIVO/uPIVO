# Модель данных: Исправления UX онбординга, ленты и пересчёта интересов

**Ветка**: `012-onboarding-feed-ux-fixes` | **Дата**: 2026-12-26 | **Спецификация**: [spec.md](./spec.md)

## Миграции БД

**Новых миграций Alembic не требуется.** Все персистентные сущности (`users`, `sources`, `user_sources`, `user_interests`, `user_item_scores`, `user_initial_runs`, `feed_items`, `content_clusters`) уже существуют в PostgreSQL и полностью покрывают требования фичи. Краткоживущее состояние фонового пересчёта интересов, счётчик поколений и лимит частоты хранятся в Redis (аналогично существующим `enrichment_status` и rate limits).

---

## 1. Персистентные сущности PostgreSQL (существующие, без изменения схемы)

| Сущность / таблица | Роль в рамках фичи `012` | Инварианты и правила |
| --- | --- | --- |
| `users` | Создаётся атомарно в финале 3-шаговой регистрации (`is_guest = false`, `email`, `password_hash`). | Уникальный `email` (нормализованный lowercase), `ck_users_guest_credentials` соблюдается; при любой ошибке на шаге 3 строка не создаётся (`rollback`). |
| `sources` + `user_sources` | Привязываются к новому `user_id` в той же транзакции регистрации; используются для выборки актуального окна пересчёта (`enabled = true`). | Общие `sources` не дублируются на пользователя (Constitution I); дубликаты URL в рамках запроса регистрации дедуплицируются. |
| `user_interests` | Создаются атомарно при регистрации; пакетно синхронизируются через `PUT /api/users/{user_id}/interests`. | Непустой обрезанный текст, дедупликация без учёта регистра; пустой список валиден. |
| `user_item_scores` | При изменении интересов очищаются (`relevance_score = NULL`, `rank_score = NULL`, `reason = NULL`) для всех записей пользователя; далее воркер пересчитывает только ограниченное окно (`window_days`, `max_units`). | Записи вне актуального окна остаются с `relevance_score = NULL` → при ранжировании в `ranking.py` получают нейтральный `DEFAULT_RELEVANCE_SCORE = 0.5`. Запись новых оценок защищена `InterestGuardedRepository` (`interests_input_fingerprint` под `users FOR UPDATE`). |
| `user_initial_runs` | Создаётся вне транзакции регистрации после `commit()` вызовом `complete_onboarding(...)`. | При сбое постановки в Celery сохраняет `status = "failed"`, `reason_code = "dispatch_failed"`, `can_retry = true`. |

---

## 2. Эфемерные сущности Redis (бэкенд)

### 2.1 `InterestsRecalculationGeneration`
- **Ключ**: `upivo:interests_recalc_gen:{user_id}`
- **Тип**: `INTEGER` (атомарный `INCR`, TTL `24h` обновляется при каждом `INCR`)
- **Назначение**: Версия (поколение) последнего запущенного пересчёта интересов пользователя. Воркер проверяет равенство `current_gen == task_generation` до старта и перед/после оценки каждой единицы контента; при несовпадении немедленно прерывает устаревший цикл без перезаписи статуса в Redis.

### 2.2 `InterestsRecalculationStatus`
- **Ключ**: `upivo:interests_recalc_status:{user_id}`
- **Тип**: JSON-строка, TTL = `INTERESTS_RECALC_STATUS_TTL_SECONDS` (по умолчанию `600` с)
- **Поля**:
  - `status`: `"idle" | "queued" | "running" | "completed" | "completed_with_warnings" | "failed" | "rate_limited"`
  - `generation`: `int` (≥ 0)
  - `total_units`: `int` (≥ 0, ≤ `INTERESTS_RECALC_MAX_UNITS`)
  - `processed_units`: `int` (≥ 0)
  - `failed_units`: `int` (≥ 0)
  - `retry_after_seconds`: `int | None` (заполняется только при `status == "rate_limited"`)
  - `message`: `str | None` (безопасное человекочитаемое сообщение на русском)
  - `updated_at`: `ISO-8601 UTC datetime`

**Переходы состояний**:
```text
idle ──(PUT interests, лимит ок, непустой список)──► queued ──(worker start)──► running
                                                                                   │
         ┌──────────────────────(все единицы ок)───────────────────────────────────┤
         ▼                                                                         │
     completed                completed_with_warnings ◄──(часть единиц упала)──────┤
                                                                                   │
                                     failed ◄────────────(все единицы упали)───────┘

any ──(PUT interests, лимит > 5/5 мин)──► rate_limited (интересы в БД сохранены)
any ──(PUT interests, пустой список)────► idle (оценки сброшены в NULL, пересчёт не нужен)
running ──(новый PUT interests)─────────► queued (generation + 1; старый воркер отбрасывается)
```

### 2.3 `InterestsRecalculationRateLimit`
- **Ключ**: `upivo:interests_recalc_rl:{user_id}`
- **Тип**: Redis Sorted Set (`ZSET`), score = Unix timestamp (float), member = `{timestamp}:{generation}`, TTL = `INTERESTS_RECALC_RATE_LIMIT_WINDOW_SECONDS` (`300` с)
- **Правило**: Перед постановкой пересчёта удаляются элементы старше `now - 300s` (`ZREMRANGEBYSCORE`). Если `ZCARD >= 5`, запуск пересчёта отклоняется с `status = "rate_limited"` и `retry_after_seconds = ceil(oldest_score + 300 - now)`. Иначе добавляется новый элемент и пересчёт ставится в очередь.

---

## 3. Клиентские сущности состояния (фронтенд)

### 3.1 `OnboardingRegisterDraft` (Redux `onboardingDraftSlice` + `sessionStorage`)

| Поле | Тип | Хранилище | Срок жизни / очистка |
| --- | --- | --- | --- |
| `isRegistrationFlow` | `boolean` | **Только память (Redux)** | До успешной регистрации, входа, апгрейда гостя или явного сброса |
| `email` | `string` | **Только память (Redux)** | Не переживает `F5`; очищается при завершении/входе/сбросе |
| `password` | `string` | **Только память (Redux)** | Не переживает `F5`; очищается при завершении/входе/сбросе |
| `confirmPassword` | `string` | **Только память (Redux)** | Не переживает `F5`; очищается при завершении/входе/сбросе |
| `acceptedTerms` | `boolean` | `sessionStorage['upivo_register_draft_v1']` + Redux | Переживает `F5` в пределах вкладки; очищается при завершении/входе/сбросе |
| `acceptedPrivacy` | `boolean` | `sessionStorage['upivo_register_draft_v1']` + Redux | Переживает `F5` в пределах вкладки; очищается при завершении/входе/сбросе |
| `sources` | `DraftSourceItem[]` (`{ type, url, name }`) | `sessionStorage['upivo_register_draft_v1']` + Redux | Дедупликация по каноническому `url`; очищается при завершении/входе/сбросе |
| `interests` | `DraftInterestItem[]` (`{ localId, text }`) | `sessionStorage['upivo_register_draft_v1']` + Redux | Дедупликация по `text.trim().toLowerCase()`; очищается при завершении/входе/сбросе |

### 3.2 `FeedFilterPoolState` (расширение `feedSlice`)
- `unfilteredPool: FeedCardItem[]` — накопленный локальный пул загруженных карточек (уникальных по `id`), используемый для мгновенной клиентской фильтрации и возврата к исходной ленте без задержки.
- `items: FeedCardItem[]` — отображаемый список карточек (мгновенно отфильтрованный срез + фоновая догрузка недостающих карточек строго в хвост).
- `filterRequestId: number` — монотонный идентификатор активного цикла фильтрации для отбрасывания устаревших фоновых ответов.
- `isBackgroundSyncing: boolean` — признак активного фонового запроса `/api/feed` после локальной фильтрации.
- `favoritesHydrated: boolean` — гидрация избранного выполняется только при `!favoritesHydrated` (не сбрасывается при смене фильтров).
- `scrollY: number` — сохранённая вертикальная координата прокрутки перед открытием `/item/:id`, восстанавливаемая мгновенно в `useLayoutEffect`.

### 3.3 `InterestsRecalculationClientState` (в `interestsSlice`)
- `recalculation: InterestsRecalculationStatusResponse | null` — последний известный статус пересчёта интересов.
- `isRecalculating: boolean` (производный селектор: `status === 'queued' || status === 'running'`).
