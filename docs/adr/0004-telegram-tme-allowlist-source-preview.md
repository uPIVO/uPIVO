# ADR-0004: Расширение SSRF-allowlist предпросмотра источников на Telegram (t.me)

- **Date:** 2026-12-22
- **Status:** Accepted (дополняет [ADR-0001](0001-public-rate-limited-source-preview.md))

## Context

Публичные ссылки и хэндлы Telegram (`@username`, `t.me/<username>`, `t.me/s/<username>`, `telegram.me/<username>`) синтаксически неотличимы от личных аккаунтов, ботов, публичных групп и супергрупп. Ранее `POST /api/sources/preview`, `POST /api/sources` и `PATCH /api/sources/{id}` пропускали Telegram без сетевой проверки (`verification_kind="none"`), поэтому не-каналы попадали в общий каталог `sources` и падали только при фоновой синхронизации.

[ADR-0001](0001-public-rate-limited-source-preview.md) разрешает исходящие запросы из публичного `POST /api/sources/preview` только к хостам `youtube.com` и `habr.com`. Чтобы отсеивать личные аккаунты, ботов, группы, супергруппы и несуществующие username до сохранения (включая гостевой онбординг), нужно безопасно проверять публичные страницы Telegram.

## Decision

Дополнить [ADR-0001](0001-public-rate-limited-source-preview.md), расширив allowlist SSRF-защищённого клиента `safe_fetch_bounded` на хосты `t.me` и `telegram.me` при соблюдении тех же границ безопасности:

1. **Единая проверка по основной странице:** для любого публичного Telegram-кандидата выполняется **1 запрос** к `https://t.me/<username>` (не `/s/`, чтобы не отсеивать каналы с выключенным веб-превью) с `https://:443`, ручными редиректами (с проверкой хоста и IP на каждом хопе), блокировкой непубличных IP, `trust_env=False`, таймаутом `10 с`, лимитом тела `2 МБ` и явным заголовком `Accept-Language: en-US,en;q=0.9`.
2. **Классификация без ложных отказов:** принимается только broadcast-канал (`tgme_page_title` + `tgme_page_extra` с `subscribers`, не `Start Bot`). Боты (`Start Bot` / `monthly users`), группы/супергруппы (`members`), личные аккаунты (`tgme_page_title` + `@username`) и несуществующие username (`HTTP 200`, `tgme_page_icon`, отсутствие `tgme_page_title`) отклоняются с отдельными сообщениями на русском. Любой сбой сети, `429`/`403`, редирект на неразрешённый хост или урезанный пустой HTML-ответ трактуются как `unavailable` — **fail-closed `503`** везде без сохранения.
3. **Кэш в Redis и квоты `ADR-0001`:** переиспользуются существующие квоты (`15` uncached/мин для авторизованных; `8` uncached + `30` total/мин для гостей) без отдельной таблицы чёрного списка в PostgreSQL. TTL ключей `source_verify:tg:<username>`:
   - `24 ч` — подтверждённый `broadcast_channel`;
   - `15 мин` — подтверждённые отказы (`personal_user`, `bot`, `group_or_supergroup`, `not_found`);
   - не кэшируется — `unavailable` (`503`).
4. **Приватные каналы и сборщик:** идентификаторы `-100...` и `t.me/c/<id>` пропускают публичную HTTP-проверку и проверяются на `broadcast=True` в `TelegramConnector` (супергруппы `megagroup=True` также запрещены). Не-канал в сборщике завершается fail-fast без ретраев с записью в существующие `sources.sync_status = 'error'` и `sources.last_error`.

```mermaid
flowchart TD
    In["TG input (@user / t.me/... / -100...)"] --> Kind{"Приватный ID?"}
    Kind -->|"Да (-100 / t.me/c/)"| Collector["Сохранение -> проверка broadcast=True в Telethon"]
    Kind -->|"Нет (публичный username)"| Cache{"Redis source_verify:tg:<user>"}
    Cache -->|"Hit: channel (24h)"| Ok["200 broadcast_channel"]
    Cache -->|"Hit: reject (15m)"| Reject["422 с причиной на русском"]
    Cache -->|Miss| Fetch["safe_fetch_bounded https://t.me/<user> (en-US, manual redirects)"]
    Fetch -->|"Сбой / 429 / пустой HTML"| E503["503 fail-closed (не кэшировать)"]
    Fetch -->|"subscribers"| CacheOk["Кэш 24ч -> 200"]
    Fetch -->|"bot / group / user / not_found"| CacheRej["Кэш 15м -> 422"]
```

## Alternatives considered

- **Проверка через Telethon (MTProto) прямо в API** — отклонена: требует активной TG-сессии в API-процессе, создаёт задержки и риск `FloodWait`, небезопасна для анонимного гостевого `preview`.
- **Постоянная таблица чёрного списка в PostgreSQL** — отклонена: username в Telegram освобождаются и перевыпускаются, поэтому вечный бан ложно заблокирует новые каналы; существующий Redis с TTL даёт O(1)-проверку и самоочистку.
- **Проверка только через `t.me/s/<username>`** — отклонена: каналы с отключённым веб-превью ленты отдают `302` на `/s/`, хотя остаются валидными broadcast-каналами.
- **Fail-open при недоступности `t.me`** — отклонён: позволяет не-каналам попадать в общий каталог во время сбоев и расходится с контрактом YouTube/Habr.

## Consequences

- Личные аккаунты, боты, группы, супергруппы и несуществующие username отсекаются до записи в `sources` (включая гостевой онбординг), без новой таблицы в БД и без миграций.
- Публичная outbound-поверхность `POST /api/sources/preview` расширяется на `t.me` и `telegram.me`; требуются negative-тесты на SSRF, редиректы, HTTP 200 для несуществующего username, пустой rate-limit ответ и не-кэширование `503`.
- Для уже сохранённых не-каналов добавляется отдельный release/maintenance-скрипт (`--dry-run` → `--apply` в транзакции, без сетевых вызовов в Alembic).

## Assumptions

- `t.me` доступен с сервера бэкенда и продолжает отдавать английские структурные маркеры (`subscribers`, `members`, `Start Bot`, `monthly users`, `tgme_page_title`, `tgme_page_icon`) при `Accept-Language: en-US,en;q=0.9`.
- Реальные ограничения частоты запросов со стороны `t.me` покрываются 24-часовым кэшем каналов, 15-минутным негативным кэшем и лимитами `ADR-0001`.
