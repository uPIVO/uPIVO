# Upivo

Агрегатор публикаций Telegram, сайтов и RSS/Habr.

Стек: Python 3.12, uv, FastAPI, PostgreSQL, SQLAlchemy 2, Alembic.
Redis и Celery подготовлены; worker/beat запускаются опционально.

Новичкам: **[Начни здесь — готовое окружение для разработки](START_HERE.md)**.
Из корня на любой системе: `uv run --no-project --python 3.12 start.py`.

## Запуск

Нужен Docker с Compose. Из корня проекта:

```bash
cp .env.example .env
docker compose up --build -d --wait
```

В PowerShell: `Copy-Item .env.example .env` вместо `cp`.
Миграции применяются автоматически.

Swagger: http://localhost:8000/docs · Health: http://localhost:8000/health

Остановка: `docker compose down` — данные БД сохраняются.

### Фронтенд

Нужен Node.js 20+. При обычном запуске `uv run --no-project --python 3.12 start.py` фронтенд поднимается автоматически вместе с бэкендом (при первом запуске сам делает `npm install`, доступен на http://localhost:5173; для запуска без фронтенда — флаг `--backend-only`).

Запуск фронтенда отдельно (при уже работающем бэкенде на `http://127.0.0.1:8000`):

```bash
cd frontend
npm install
npm run dev
```

Запросы `/api` и `/media` проксируются на бэкенд. Подробнее — в [frontend/README.md](frontend/README.md).

## Демо-данные и живой конвейер

После поднятия БД и применения миграций можно быстро заполнить ленту для аккаунта `demo@upivo.ru` / `demo12345` из `backend/`:

```bash
cd backend
# Восстановить ленту из локального кэша (.local/demo_snapshot.json) или снимка репозитория (scripts/demo_feed.json)
uv run python scripts/seed_demo_feed.py

# Восстановить из конкретного файла снимка
uv run python scripts/seed_demo_feed.py --input path/to/snapshot.json

# Живой прогон конвейера по всем 4 источникам (Habr, Reddit, YouTube, Telegram) + «Мнение общества»
# с автоматическим сохранением кэша в .local/demo_snapshot.json и .local/demo_media/
uv run python scripts/seed_demo_feed.py --live --limit 5

# Обновить общий снимок репозитория backend/scripts/demo_feed.json (метаданные без бинарных файлов)
uv run python scripts/seed_demo_feed.py --export-repo

# Или совместить живой прогон с обновлением снимка репозитория
uv run python scripts/seed_demo_feed.py --live --limit 5 --export-repo
```

Для ручного запуска конвейера по уже подключённым источникам произвольного пользователя используется модуль `app.pipeline`:

```bash
cd backend
uv run python -m app.pipeline --user demo@upivo.ru --limit 5
```

## Проверки

Нужен uv. Из корня проекта:

```bash
cd backend
uv sync --locked
uv run pytest
uv run ruff check .
```

## Документация

- [Установка и локальный запуск](docs/SETUP.md)
- [Разработка и миграции](docs/DEVELOPMENT.md)
- [Архитектура](docs/ARCHITECTURE.md)
- [Решение проблем](docs/TROUBLESHOOTING.md)
