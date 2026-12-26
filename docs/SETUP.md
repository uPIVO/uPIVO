# Первый запуск проекта с нуля

Для новичков есть [START_HERE.md](../START_HERE.md) и запуск одной командой:
`uv run --no-project --python 3.12 start.py`. Он поддерживает Docker/Compose и Podman,
создаёт `.env`, устанавливает зависимости, запускает БД/Redis и применяет миграции.
При Podman Compose устанавливается локально в `.tools/compose`.
Нужен uv; Python 3.12 он подберёт или скачает сам. При прямом запуске через
`python3 start.py` / `py start.py` скрипт требует Python 3.10+.
Ручные способы установки и запуска приведены ниже.

Нужны Docker Engine с Compose v2+ или Docker Desktop. Для локального Python
и тестов нужен uv 0.12.22 и Python 3.12; uv может скачать Python сам.
Python 3.13 пока не поддерживается. PostgreSQL 16 и Redis 7 берутся из Compose.
Скачайте проект удобным способом. Команды ниже выполняются из его корневой папки.

Установка uv: https://docs.astral.sh/uv/getting-started/installation/
Linux/macOS (явно запускается пользователем):

```bash
curl -LsSf https://astral.sh/uv/0.12.22/install.sh | sh
```

Windows PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/0.12.22/install.ps1 | iex"
```

Откройте новый терминал и проверьте `uv --version`, `docker compose version`.
Bootstrap ничего системного не устанавливает.

## A. Docker — рекомендуемый вариант

```bash
cp .env.example .env
docker compose config --quiet
docker compose up --build -d --wait
docker compose ps
curl http://localhost:8000/health
curl http://localhost:8000/health/db
```

В PowerShell: `Copy-Item .env.example .env`, для HTTP используйте
`Invoke-RestMethod http://localhost:8000/health`.
Swagger откройте в браузере: http://localhost:8000/docs.
One-shot сервис migrate автоматически выполняет `alembic upgrade head` до API.
Повторное применение вручную (из корня):

```bash
docker compose run --rm migrate
```

Тесты и ruff (dev-зависимости не входят в runtime Docker image):

```bash
cd backend
uv sync --locked
uv run pytest
uv run ruff check .
cd ..
docker compose down
```

`down` сохраняет named volume PostgreSQL. Не используйте `down -v`, если нужны данные.
Изменения кода попадут в контейнер после `docker compose up --build -d --wait`.

## B. Локальный Python + uv

В корне:

```bash
cp .env.example .env
docker compose up -d --wait postgres redis
cd backend
uv python install 3.12
uv sync --locked
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

В PowerShell используйте `Copy-Item` вместо `cp`. Остальные команды одинаковые.
В новом терминале, в backend:

```bash
uv run pytest
uv run ruff check .
```

Swagger: http://localhost:8000/docs. Проверки: `/health` и `/health/db`.
Остановка API: Ctrl+C; затем из корня `docker compose down`.
Без Docker можно установить PostgreSQL 16 отдельно, создать пользователя/БД
из `.env` и выставить DATABASE_URL; Redis для health/API не нужен.

## Конфигурация и ключи

Приложение читает корневой `.env` независимо от текущей директории; переменные
процесса имеют приоритет. `.env.example` содержит названия и безопасные dev-примеры.
Локальные DATABASE_URL/REDIS_URL используют localhost; Compose переопределяет
их на postgres/redis внутри своей сети. При смене пароля/имени БД обновите и
DATABASE_URL для локального запуска. Спецсимволы пароля в URL нужно URL-encode;
простые dev-примеры не предназначены для production.

APP_HOST/APP_PORT используются `uv run python -m app.main` и Docker.
AUTH_TOKEN_SECRET подписывает токен входа. В development есть значение по
умолчанию `dev-only-change-me`; вне локальной разработки задайте свой секрет.
Срок токена — `AUTH_TOKEN_TTL_SECONDS` (по умолчанию 7 суток).
Прямой вызов uvicorn использует свои флаги: `--host 0.0.0.0 --port 8000`.
При смене POSTGRES_PORT измените локальный DATABASE_URL на тот же порт.
При смене REDIS_PORT измените локальный REDIS_URL; внутри Compose порт всегда 6379.

TELEGRAM_API_ID и TELEGRAM_API_HASH каждый разработчик получает отдельно
через https://my.telegram.org или безопасным способом от тимлида.
До задачи Telegram они могут оставаться пустыми. Session — чувствительные данные.
Реальные ключи, api_hash, session-файлы и `.env` содержат секреты: храните их локально
и не выводите в логи.
LLM_PROVIDER/LLM_API_KEY сейчас пустые; provider не выбран.

Локальная Telegram-сессия и запуск консольного коллектора описаны в
[Telegram collector](TELEGRAM.md). Ключи и StringSession остаются только в root `.env`.

## Опциональные workers

```bash
docker compose --profile workers up --build -d
```

Worker/Beat не содержат продуктовых или periodic tasks. Redis используется как
broker; result backend пока не нужен. Обычный API не импортирует Celery.
Остановка всего профиля: `docker compose --profile workers down`.

## Bootstrap

Из корня: `bash scripts/bootstrap.sh` или `./scripts/bootstrap.ps1`.
Сначала создайте `.env` и запустите PostgreSQL. Скрипт выполняет locked sync,
миграции и выводит следующие команды; существующий `.env` не перезаписывает.


## Настройка внешних провайдеров обнаружения и импорта подписок (012 / 013)

Каждый провайдер включается независимо через переменные окружения в `.env`. Если переменные не заданы, соответствующие кнопки скрываются через `GET /api/source-import/capabilities` (а поиск Telegram падает в режим каталога).

### 1. `TELEGRAM_DISCOVERY_SESSION` (поиск каналов и импорт папок `012`)

Используется выделенная read-only Telegram-сессия (отдельно от `TELEGRAM_SESSION` скрапера).

1. Получите `TELEGRAM_API_ID` и `TELEGRAM_API_HASH` на <https://my.telegram.org>.
2. Сгенерируйте `StringSession` на отдельном аккаунте:
   ```bash
   uv run python -c "from telethon.sync import TelegramClient; from telethon.sessions import StringSession; c=TelegramClient(StringSession(), API_ID, 'API_HASH'); c.start(); print(c.session.save())"
   ```
3. Добавьте в `.env`:
   ```env
   TELEGRAM_API_ID=123456
   TELEGRAM_API_HASH=your_api_hash
   TELEGRAM_DISCOVERY_SESSION=your_discovery_string_session
   ```

### 2. Google OAuth2 (`youtube.readonly`) — импорт подписок YouTube (`013`)

1. Откройте [Google Cloud Console](https://console.cloud.google.com/) → создайте проект и включите **YouTube Data API v3**.
2. Настройте **OAuth consent screen** (добавьте scope `https://www.googleapis.com/auth/youtube.readonly`).
3. Создайте **OAuth 2.0 Client ID** (тип: *Web application*).
4. Добавьте Authorized redirect URI:
   - локально: `http://localhost:5173/oauth/callback/youtube`
   - прод: `https://<ваш-домен>/oauth/callback/youtube`
5. Добавьте в `.env`:
   ```env
   YOUTUBE_OAUTH_CLIENT_ID=...apps.googleusercontent.com
   YOUTUBE_OAUTH_CLIENT_SECRET=...
   YOUTUBE_OAUTH_REDIRECT_URI=http://localhost:5173/oauth/callback/youtube
   ```

> Upivo использует одноразовый Authorization Code + PKCE поток: после загрузки списка каналов токен немедленно отзывается через `https://oauth2.googleapis.com/revoke` и не сохраняется в PostgreSQL.

### 3. Reddit App (`mysubreddits`) — импорт сабреддитов (`013`)

1. Откройте <https://www.reddit.com/prefs/apps> → **Create another app**.
2. Выберите тип **web app**, укажите redirect URI:
   - локально: `http://localhost:5173/oauth/callback/reddit`
   - прод: `https://<ваш-домен>/oauth/callback/reddit`
3. Добавьте в `.env`:
   ```env
   REDDIT_OAUTH_CLIENT_ID=...
   REDDIT_OAUTH_CLIENT_SECRET=...
   REDDIT_OAUTH_REDIRECT_URI=http://localhost:5173/oauth/callback/reddit
   REDDIT_OAUTH_USER_AGENT=Upivo/1.0 (by /u/<your_username>)
   ```

> Используется `duration=temporary` и scope `mysubreddits`. После загрузки подписок (без NSFW) токен отзывается через `/api/v1/revoke_token`.

### 4. `TELEGRAM_USER_IMPORT_ENABLED` — одноразовый MTProto-импорт (`013`)

Переиспользует `TELEGRAM_API_ID` и `TELEGRAM_API_HASH`, по умолчанию выключен:

```env
TELEGRAM_USER_IMPORT_ENABLED=true
```

Опциональные лимиты:

```env
SOURCE_IMPORT_OAUTH_RATE_LIMIT_PER_HOUR=10
SOURCE_IMPORT_TELEGRAM_RATE_LIMIT_PER_HOUR=3
```

> Временная сессия пользователя шифруется Fernet (ключ выводится через HKDF-SHA256 из `AUTH_TOKEN_SECRET`), хранится в Redis не более 5 минут без plaintext телефона, и гарантированно завершается через `client.log_out()` сразу после чтения списка публичных каналов (включая ошибки).
