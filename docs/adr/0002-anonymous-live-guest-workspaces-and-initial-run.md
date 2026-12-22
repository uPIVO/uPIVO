# ADR-0002: Анонимные живые гостевые воркспейсы и первичный запуск пайплайна

- **Date:** 2026-12-21
- **Status:** Accepted
- **Extends:** [ADR-0001](0001-public-rate-limited-source-preview.md) (остаётся `Accepted` для `POST /api/sources/preview`)

## Context

При первом знакомстве с UPIVO пользователь должен сразу увидеть реальную ленту по выбранным источникам — пройти один ограниченный прогон сбора и AI-анализа без обязательной предварительной регистрации. Статичное демо сохраняется как отдельная явная кнопка на экране выбора источников онбординга (`/onboarding/sources`) для нулевых затрат и быстрого осмотра интерфейса.

`ADR-0001` и Принцип III Конституции проекта (`.specify/memory/constitution.md`, `v1.3.0`) ограничивали публичный доступ маршрутами аутентификации, health-эндпоинтами и stateless-предпросмотром источников (`POST /api/sources/preview`) в предположении, что неавторизованный доступ не пишет в БД и не запускает сбор или AI. Запуск живого первичного прогона для гостя расширяет публичную поверхность записи и расходов и требует явного архитектурного решения и поправки Конституции (`v1.4.0`).

## Decision

1. **Единая модель `users` для гостей и in-place апгрейд:**
   - В таблицу `users` добавляются `is_guest` (`BOOLEAN NOT NULL DEFAULT false`), `last_active_at` (`TIMESTAMP NULL`), `guest_client_key_hash` (`VARCHAR(64) NULL UNIQUE`); поля `email` и `password_hash` становятся nullable под DB-level `CHECK`-ограничением `ck_users_guest_credentials` (у гостей `email`/`password_hash` строго `NULL` и заполнен `last_active_at`; у зарегистрированных `email`/`password_hash` строго NOT NULL и `guest_client_key_hash` строго `NULL`).
   - Апгрейд живого гостя выполняется отдельным авторизованным эндпоинтом `POST /api/auth/guest/upgrade`: строка `users` обновляется на месте (`FOR UPDATE`) с сохранением `users.id`, всего персонального слоя (источники, интересы, оценки, реакции, закладки, папки, тематические дайджесты) и уже идущего или завершённого `user_initial_runs` без копирования и без дублирования прогона. Обычный `POST /api/auth/register` остаётся без изменений.

2. **Один узкий публичный write-эндпоинт `POST /api/onboarding/guest-complete`:**
   - Черновики онбординга остаются локально в браузере; серверный гостевой воркспейс создаётся атомарно только при завершении шага интересов.
   - До любых мутаций в PostgreSQL и постановки Celery-задач выполняются обязательные проверки:
     - fail-closed проверка cookie/Bearer (`401` на невалидные/просроченные данные, `409` для зарегистрированного, идемпотентный `200` для активного живого гостя);
     - короткое 60-секундное окно идемпотентности по `sha256(client_key)` для гашения дабл-клика и конкурентных вкладок (после 60 с без валидного JWT возвращается `409` без повторной выдачи cookie — защита от угона сессии);
     - глобальный рубильник `GUEST_LIVE_RUNS_ENABLED` (`503`, `guest_live_runs_paused`) и опциональный Redis fixed-window IP rate limit `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW` (`429` + `Retry-After`, с учётом `TRUSTED_PROXY_CIDRS` и ограниченным in-memory fallback); та же политика покрывает ручные повторы гостей на `POST /api/onboarding/initial-run/retry` до инкремента `manual_retry_count`;
     - валидация и SSRF-защищённый резолв источников по правилам `ADR-0001` / Spec 007 **вне** открытой write-транзакции.
   - Общий каталог публикаций и AI-результатов переиспользуется без дублирования; периодический мониторинг (`SCHEDULED_PIPELINE_ENABLED`) остаётся выключенным; лимиты прогона совпадают с обычным онбордингом (`5` публикаций/источник, `15` AI-единиц/прогон, до `2` ручных повторов).

3. **Изоляция, fail-closed TTL и maintenance-only очистка:**
   - Гости используют стандартный `HS256` JWT (`HttpOnly; SameSite=Lax` cookie первичен и fail-closed, `Authorization: Bearer` только при отсутствии cookie) и ту же проверку владельца (`401`/`403`).
   - Для `is_guest=true` запрещены `POST /api/auth/login` (`401`) и `POST /api/auth/change-password` (`403`).
   - Неактивность дольше `GUEST_RETENTION_DAYS` (по умолчанию `7` дней) проверяется fail-closed (`401` даже при неистёкшем `exp` JWT); `GET /api/auth/me` при `401` удаляет протухший cookie.
   - Периодическая задача Celery Beat `guests.cleanup_expired` (`GUEST_CLEANUP_ENABLED=true`, раз в час) переиспользует `delete_user_account` (`FOR UPDATE SKIP LOCKED`), полностью независима от `SCHEDULED_PIPELINE_ENABLED=false`, не запускает сбор/AI и не удаляет записи общего каталога.

4. **Контекст закрытой защиты и порог перед публичным запуском:**
   - Для текущей закрытой защиты по умолчанию заданы `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW=0` (без жёсткого IP-ограничения для общего Wi-Fi/NAT на защите) и `GUEST_LIVE_RUNS_ENABLED=true`.
   - **Обязательно до любого публичного релиза в открытый интернет:** включить `GUEST_LIVE_RUN_IP_RATE_LIMIT_PER_WINDOW > 0`, явно настроить `TRUSTED_PROXY_CIDRS` и при необходимости добавить per-device квоты в единой точке политики `guest_policy.py`.

```mermaid
flowchart TD
    Req["POST /api/onboarding/guest-complete"] --> Auth{"Cookie / Bearer?"}
    Auth -->|"Невалидные"| E401["401 Unauthorized (fail-closed)"]
    Auth -->|"Registered JWT"| E409R["409 Conflict"]
    Auth -->|"Live Guest JWT"| Idem200["200 идемпотентный статус прогона"]
    Auth -->|"Отсутствуют"| IdemKey{"client_key в окне 60 с?"}
    IdemKey -->|"Да, <= 60 с"| Idem200
    IdemKey -->|"Да, > 60 с"| E409K["409 (cookie не выдаётся)"]
    IdemKey -->|"Нет"| Policy{"GUEST_LIVE_RUNS_ENABLED<br/>и IP rate limit?"}
    Policy -->|"Pause"| E503["503 (0 строк в БД, 0 задач)"]
    Policy -->|"Limit"| E429["429 + Retry-After (0 строк в БД, 0 задач)"]
    Policy -->|"OK"| Verify["SSRF-проверка источников Spec 007 (вне транзакции)"]
    Verify --> Tx["1 транзакция: User(is_guest=true) + Sources + Interests + UserInitialRun"]
    Tx --> Dispatch["Post-commit Celery dispatch + HS256 HttpOnly cookie"]
```

## Alternatives considered

- **Отдельные таблицы гостевого воркспейса + копирование при регистрации** — отклонён: дублирует все 11 таблиц персонального слоя, усложняет миграцию и повышает риск потери реакций/закладок/папок/дайджестов и гонок со статусом уже идущего прогона.
- **Перегрузить `POST /api/auth/register` для апгрейда гостя** — отклонён: смешивает публичную регистрацию и авторизованное повышение роли, усложняет обработку `partialSignup` и ломает чистое разделение с Demo/blocked-draft потоками.
- **Оставить гостя оффлайновым/демо по умолчанию** — отклонён: противоречит требованию пользователя сразу проходить реальный пайплайн, оставляя демо отдельной кнопкой.

## Consequences

- Новые пользователи проходят реальный пайплайн сразу без барьера регистрации, а при последующем апгрейде через `POST /api/auth/guest/upgrade` не теряют ни одного элемента персонального слоя и не вызывают повторный сбор.
- Появляется одна узкая публичная точка запуска сбора и платного AI (`POST /api/onboarding/guest-complete`); критичные security/concurrency negative-тесты (fail-closed `401`, cross-workspace `403`, запрет login/change-password, `ck_users_guest_credentials`, 60s idempotency vs `409`, `503`/`429` без записи в БД и dispatch, безопасность `guests.cleanup_expired`) обязательны на каждом изменении.
- Разделение «Гостевой режим» (`mode='guest_live'`) и «Демо-режим» (`mode='demo'`) устраняет скрытые откаты в статичные демо-данные.

## Assumptions

- `SCHEDULED_PIPELINE_ENABLED` остаётся `false`; фоновый сбор и AI по расписанию не включаются.
- При входе в существующий аккаунт (`POST /api/auth/login`) гостевая сессия перезаписывается без слияния данных; пользователь предупреждён, что временные гостевые данные сбрасываются при выходе или по истечении `GUEST_RETENTION_DAYS`.
- Для реального прогона в окружении должны быть запущены PostgreSQL, Redis, Celery worker (и Celery Beat для `guests.cleanup_expired`) и настроены ключи провайдеров.
