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

Приложение читает файл `.env` из корня **текущего чекаута / worktree** (рядом с папками `backend/` и `frontend/`, а не из `backend/.env`), независимо от того, из какой поддиректории запущена команда. У каждого worktree может быть свой независимый `.env`; переменные окружения процесса имеют приоритет над файлом. `.env.example` содержит названия переменных и безопасные dev-примеры.

### 1. Базовые переменные (БД, Redis, API, авторизация, LLM)

- Локальные `DATABASE_URL` / `REDIS_URL` используют `localhost`; Compose переопределяет их на `postgres` / `redis` внутри своей сети. При смене пароля, имени БД или `POSTGRES_PORT` / `REDIS_PORT` обновите локальные `DATABASE_URL` / `REDIS_URL` (внутри Compose порт Redis всегда `6379`). Спецсимволы пароля в URL нужно URL-encode; простые dev-примеры не предназначены для production.
- `APP_HOST` / `APP_PORT` используются `uv run python -m app.main` и Docker (прямой вызов `uvicorn` использует свои флаги: `--host 0.0.0.0 --port 8000`).
- `AUTH_TOKEN_SECRET` подписывает токен входа и используется для вывода ключа шифрования временных сессий импорта. В development есть значение по умолчанию `dev-only-change-me`; вне локальной разработки задайте свой секрет длиной не менее 32 символов. Срок токена — `AUTH_TOKEN_TTL_SECONDS` (по умолчанию 7 суток).
- `LLM_PROVIDER` / `LLM_API_KEY` по умолчанию пустые; для AI-анализа задайте провайдера и ключ в `.env`.

### 2. Telegram: API-ключи, сессии и импорт подписок

Все Telegram-переменные настраиваются в одном месте в `.env`. Реальные ключи, `api_hash`, `StringSession` и `.env` содержат секреты — храните их локально и не выводите в логи.

- **`TELEGRAM_API_ID` и `TELEGRAM_API_HASH`** — каждый разработчик получает отдельно на <https://my.telegram.org> (раздел **API development tools**) или безопасным способом от тимлида.
- **`TELEGRAM_SESSION`** — основная сессия скрапера публичных каналов. Как её сгенерировать и запустить консольный коллектор, описано в [Telegram collector](TELEGRAM.md).
- **`TELEGRAM_DISCOVERY_SESSION`** — выделенная read-only Telegram-сессия для живого поиска каналов и импорта папок `t.me/addlist/...` (отдельно от `TELEGRAM_SESSION` скрапера; если не задана, поиск Telegram работает в режиме каталога):
  1. Сгенерируйте `StringSession` на отдельном аккаунте:
     ```bash
     uv run python -c "from telethon.sync import TelegramClient; from telethon.sessions import StringSession; c=TelegramClient(StringSession(), API_ID, 'API_HASH'); c.start(); print(c.session.save())"
     ```
  2. Добавьте в `.env`:
     ```env
     TELEGRAM_API_ID=123456
     TELEGRAM_API_HASH=your_api_hash
     TELEGRAM_DISCOVERY_SESSION=your_discovery_string_session
     ```
- **`TELEGRAM_USER_IMPORT_ENABLED`** — одноразовый MTProto-импорт публичных каналов пользователя. По умолчанию включён (`true`), но кнопка в UI появляется только если в `.env` также заданы непустые `TELEGRAM_API_ID` и `TELEGRAM_API_HASH`. Отключить на сервере можно через `TELEGRAM_USER_IMPORT_ENABLED=false`.
  ```env
  TELEGRAM_USER_IMPORT_ENABLED=true
  # Опциональные лимиты импорта в час на пользователя:
  SOURCE_IMPORT_OAUTH_RATE_LIMIT_PER_HOUR=10
  SOURCE_IMPORT_TELEGRAM_RATE_LIMIT_PER_HOUR=3
  ```

> Временная сессия пользователя шифруется Fernet (ключ выводится через HKDF-SHA256 из `AUTH_TOKEN_SECRET`), хранится в Redis не более 5 минут без открытого номера телефона и завершается через `client.log_out()` сразу после чтения списка публичных каналов (включая ошибки).

### 3. Google OAuth2 (`youtube.readonly`) — импорт подписок YouTube

Если переменные ниже не заданы, кнопка импорта YouTube автоматически скрывается через `GET /api/source-import/capabilities`.

1. **Создайте проект и включите YouTube Data API v3:**
   - Откройте [Google Cloud Console](https://console.cloud.google.com/).
   - В верхней панели слева нажмите на выбор проекта → **New Project**, задайте название (например, `Upivo`) и выберите созданный проект.
   - Откройте левое меню `☰` → **APIs & Services** → **Library**.
   - В поиске библиотеки введите `YouTube Data API v3`, откройте карточку API и нажмите **Enable**.
2. **Настройте экран согласия (Google Auth Platform / OAuth consent screen):**
   - Откройте левое меню `☰` → **Google Auth Platform** (в старом интерфейсе: **APIs & Services → OAuth consent screen**).
   - Если раздел ещё не настроен, нажмите **Get started** и заполните:
     - **App name:** `Upivo`
     - **User support email:** ваш Google-email
     - **Audience (User Type):** выберите **External**
     - **Contact Information:** ваш email → нажмите **Create**.
   - Пока приложение находится в статусе **Testing**, откройте в левом меню **Google Auth Platform → Audience** → блок **Test users** → **+ Add users** и добавьте свой Google-email (и email тестировщиков), иначе при входе Google вернёт `Error 403: access_denied`.
3. **Добавьте scope `youtube.readonly`:**
   - В левом меню откройте **Google Auth Platform → Data Access** (в старом интерфейсе: **OAuth consent screen → Scopes**).
   - Нажмите кнопку **Add or remove scopes**.
   - В открывшейся панели справа прокрутите вниз к полю **Manually add scopes** (или используйте фильтр сверху), вставьте:
     ```text
     https://www.googleapis.com/auth/youtube.readonly
     ```
   - Нажмите **Add to table** (убедитесь, что напротив scope стоит галочка) → **Update** → внизу страницы нажмите **Save**.
4. **Создайте OAuth 2.0 Client ID и укажите Authorized redirect URI:**
   - В левом меню откройте **Google Auth Platform → Clients** (или **APIs & Services → Credentials**).
   - Нажмите **+ Create client** (в старом интерфейсе: **+ Create Credentials → OAuth client ID**).
   - В поле **Application type** выберите **Web application**.
   - В поле **Name** введите, например, `Upivo Web`.
   - Внутри этой же формы прокрутите ниже до секции **Authorized redirect URIs** (через глобальный поиск консоли это поле не ищется — оно находится только внутри формы OAuth-клиента) → нажмите **+ ADD URI** и добавьте:
     - для локального запуска: `http://localhost:5173/oauth/callback/youtube`
     - для продакшена (можно добавить вторым URI): `https://<ваш-домен>/oauth/callback/youtube`
   - Нажмите **Create**.
5. **Скопируйте Client ID и Client secret в `.env`:**
   - В открывшемся окне (или кликнув по созданному клиенту в списке **Clients**) скопируйте **Client ID** и **Client secret** в `.env`:
     ```env
     YOUTUBE_OAUTH_CLIENT_ID=...apps.googleusercontent.com
     YOUTUBE_OAUTH_CLIENT_SECRET=...
     YOUTUBE_OAUTH_REDIRECT_URI=http://localhost:5173/oauth/callback/youtube
     ```
   - `YOUTUBE_OAUTH_REDIRECT_URI` в `.env` должен **посимвольно** совпадать с одним из URI, указанных в **Authorized redirect URIs** (включая `http`/`https`, порт и без лишнего `/` на конце).

> Upivo использует одноразовый Authorization Code + PKCE поток: после загрузки списка каналов токен немедленно отзывается через `https://oauth2.googleapis.com/revoke` и не сохраняется в PostgreSQL.

### 4. Reddit OAuth2 (`mysubreddits`) — импорт сабреддитов

Если переменные ниже не заданы, кнопка импорта Reddit автоматически скрывается через `GET /api/source-import/capabilities`.

1. Откройте <https://www.reddit.com/prefs/apps>, прокрутите вниз и нажмите **create another app...** (или **are you a developer? create an app...**).
2. Заполните форму:
   - **name:** `Upivo`
   - Тип приложения: выберите **web app**
   - **redirect uri:**
     - локально: `http://localhost:5173/oauth/callback/reddit`
     - прод: `https://<ваш-домен>/oauth/callback/reddit`
3. Нажмите **create app**.
4. В карточке созданного приложения скопируйте:
   - `REDDIT_OAUTH_CLIENT_ID` — короткая строка прямо под названием приложения и подписью `web app`;
   - `REDDIT_OAUTH_CLIENT_SECRET` — значение поля **secret**.
5. Добавьте в `.env`:
   ```env
   REDDIT_OAUTH_CLIENT_ID=...
   REDDIT_OAUTH_CLIENT_SECRET=...
   REDDIT_OAUTH_REDIRECT_URI=http://localhost:5173/oauth/callback/reddit
   REDDIT_OAUTH_USER_AGENT=Upivo/1.0 (by /u/<your_username>)
   ```

> Используется `duration=temporary` и scope `mysubreddits`. После загрузки подписок (без NSFW) токен отзывается через `/api/v1/revoke_token`.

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
