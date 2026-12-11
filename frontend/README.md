# UPIVO Frontend

Мобильный веб-интерфейс UPIVO (`390px`, светлая тема) на стеке React 19 + TypeScript + Vite + Redux Toolkit + React Router + SCSS Modules.

## Локальный запуск

1. Поднимите бэкенд из корня репозитория (`http://127.0.0.1:8000`):
   ```bash
   uv run --no-project --python 3.12 start.py
   ```
2. Установите зависимости и запустите dev-сервер:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
   Запросы `/api` и `/media` проксируются на `http://127.0.0.1:8000` через `vite.config.ts`.

## Команды

- `npm run dev` — локальный dev-сервер (`http://localhost:5173`)
- `npm run build` — проверка типов и production-сборка в `dist/`
- `npm run lint` — проверка ESLint
- `npm run typecheck` — проверка TypeScript (`tsc --noEmit`)
- `npm run test` — запуск юнит-тестов (Vitest + Testing Library)

## Маршруты

- `/` — Приветствие (редирект на `/feed`, если пользователь уже авторизован)
- `/login` — Вход по почте
- `/feed` — Лента публикаций и кластеров
- `/item/:id` — Разбор публикации или кластера
- `/item/:id/source_reader` — Ридер первоисточника
