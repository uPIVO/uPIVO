# Контракты HTTP API: Исправления UX онбординга, ленты и пересчёта интересов

**Ветка**: `012-onboarding-feed-ux-fixes` | **Дата**: 2026-12-26 | **Спецификация**: [spec.md](../spec.md)

Все новые и изменённые маршруты соблюдают правила аутентификации и безопасности Constitution III (fail-closed `HttpOnly; SameSite=Lax` JWT cookie + `Bearer` fallback, `require_same_user` для пользовательских маршрутов, SSRF-валидация и rate limiting для публичных источников).

---

## 1. Расширение `POST /api/auth/register` (отложенная атомарная регистрация)

**Доступ**: Публичный (уже входит в allowlist Constitution III).  
**Обратная совместимость**: При отсутствии `sources`, `interests` и `complete_onboarding=false` (по умолчанию) поведение и ответ полностью идентичны текущему (`201 Created`, без установки cookie).

### Запрос (`RegisterRequest`)

```json
{
  "email": "user@example.com",
  "password": "StrongPassword123",
  "sources": [
    { "type": "telegram", "url": "https://t.me/example_channel", "name": "Example Channel" }
  ],
  "interests": [
    { "text": "Искусственный интеллект" }
  ],
  "complete_onboarding": true
}
```

- `email`: `str` (`3..320`, нормализуется `normalize_email`).
- `password`: `str` (`8..128`).
- `sources`: `list[SourceAttachRequest] | None = None` (`max_length=50`). Если переданы, проверяются через `verify_source_url` (SSRF + Redis cache + per-IP rate limit) **до** открытия транзакции БД.
- `interests`: `list[InterestCreateRequest] | None = None` (`max_length=50`).
- `complete_onboarding`: `bool = False`. При `true` после коммита транзакции выпускается JWT-токен, устанавливается `HttpOnly` auth cookie и запускается `complete_onboarding(...)`.

### Ответ (`201 Created`, `RegisteredUser`)

```json
{
  "id": 42,
  "email": "user@example.com",
  "created_at": "2026-12-26T12:00:00Z",
  "token": "<hs256-jwt-when-complete_onboarding-true-else-null>",
  "token_type": "bearer",
  "is_guest": false,
  "initial_run": {
    "status": "queued",
    "is_active": true,
    "generation": 1,
    "sources_total": 1,
    "sources_processed": 0,
    "sources_failed": 0,
    "items_collected": 0,
    "items_analyzed": 0,
    "items_reused": 0,
    "reason_code": null,
    "message": "Ставим первичную синхронизацию в очередь — скоро в ленте появятся материалы.",
    "can_retry": false,
    "manual_retries_used": 0,
    "manual_retries_remaining": 2
  }
}
```

### Ошибки и атомарность
- `409 Conflict` (`{"detail": "Email already registered"}`) — почта занята; транзакция откатывается, аккаунт/источники/интересы не создаются.
- `422 Unprocessable Entity` — невалидный email/пароль, невалидный источник или интерес; транзакция откатывается.
- `429 Too Many Requests` (`Retry-After`) — превышен per-IP лимит проверки источников; транзакция не открывалась.
- `503 Service Unavailable` — временная недоступность внешней верификации источника; транзакция не открывалась.
- **Сбой постановки `initial_run` после коммита**: HTTP-ответ остаётся `201 Created` с установленной auth cookie и `initial_run.status = "failed"`, `reason_code = "dispatch_failed"`, `can_retry = true`.

---

## 2. Пакетная синхронизация интересов `PUT /api/users/{user_id}/interests`

**Доступ**: `Depends(require_same_user)` (`401` без валидной сессии, `403` для чужого `user_id`).  
**Назначение**: Консолидированное сохранение всех правок экрана `EditInterestsPage` в одном запросе и одном цикле пересчёта (FR-020).

### Запрос (`InterestReplaceRequest`)

```json
{
  "interests": [
    { "text": "Искусственный интеллект" },
    { "text": "Веб-разработка" }
  ]
}
```

- `interests`: `list[InterestCreateRequest]` (`max_length=50`). Пустой массив `[]` валиден (удаляет все интересы и сбрасывает персональные оценки в `NULL` без запуска LLM-пересчёта).
- Дубликаты (без учёта регистра и лишних пробелов) нормализуются/отклоняются согласованно с `user_interests.py`.

### Ответ (`200 OK`, `InterestReplaceResponse`)

```json
{
  "interests": [
    { "id": 10, "user_id": 42, "text": "Искусственный интеллект", "created_at": "2026-12-26T12:00:00Z" },
    { "id": 11, "user_id": 42, "text": "Веб-разработка", "created_at": "2026-12-26T12:05:00Z" }
  ],
  "recalculation": {
    "status": "queued",
    "generation": 3,
    "total_units": 0,
    "processed_units": 0,
    "failed_units": 0,
    "retry_after_seconds": null,
    "message": "Интересы сохранены — подстраиваем ленту под новые темы…",
    "updated_at": "2026-12-26T12:05:00Z"
  }
}
```

### Поведение при мягком лимите частоты (> 5 запусков за 5 минут)
- HTTP-статус: `200 OK` (интересы **успешно сохранены** в БД, оценки сброшены в `NULL`).
- `recalculation.status = "rate_limited"`, `retry_after_seconds > 0`, `message = "Интересы сохранены. Вы обновляли их слишком часто — пересчёт ленты станет доступен чуть позже."`.

---

## 3. Статус фонового пересчёта интересов `GET /api/users/{user_id}/interests/recalculation-status`

**Доступ**: `Depends(require_same_user)` (`401`/`403`).  
**Назначение**: Лёгкий опрос статуса фонового пересчёта из Redis (без тяжёлых SQL-запросов) для отображения индикатора на `/feed` и автоматического обновления ленты по готовности (FR-021).

### Ответ (`200 OK`, `InterestsRecalculationStatusResponse`)

```json
{
  "status": "running",
  "generation": 3,
  "total_units": 24,
  "processed_units": 12,
  "failed_units": 0,
  "retry_after_seconds": null,
  "message": "Подстраиваем ленту под новые интересы…",
  "updated_at": "2026-12-26T12:05:04Z"
}
```

Возможные значения `status`:
- `idle` — активного пересчёта нет (ключ в Redis отсутствует/истёк или интересы пусты).
- `queued` — задача поставлена в Celery, ожидает старта.
- `running` — идёт ограниченный пересчёт актуального окна (`processed_units` из `total_units`).
- `completed` — пересчёт успешно завершён, лента готова к загрузке.
- `completed_with_warnings` — часть единиц в окне не удалось оценить, остальные обновлены.
- `failed` — внешний AI-сервис недоступен, пересчёт не выполнен (ошибки не маскируются под успех).
- `rate_limited` — интересы сохранены, пересчёт отложен из-за лимита 5 запусков / 5 минут.

---

## 4. Существующие маршруты (контрактные уточнения)

- **`POST /api/sources/preview`**: без изменений на бэкенде; на фронтенде (`frontend/src/api/sourcesApi.ts`) вызов MUST передавать `skipAuth: true`.
- **`POST / PATCH / DELETE /api/users/{user_id}/interests`**: сохраняются для обратной совместимости; после коммита изменений вызывают тот же ограниченный механизм пересчёта (с rate limit и generation guard).
- **`GET /api/feed`**: без изменения контракта; фронтенд прекращает повторно вызывать `GET /api/favorites` при фильтрации, если `favoritesHydrated === true`.
