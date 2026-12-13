# UPIVO Frontend

Мобильный веб-интерфейс UPIVO (`390px`, светлая тема) на стеке React 19 + TypeScript + Vite + Redux Toolkit + React Router + Axios + Tailwind CSS + `shadcn/ui`.

## Локальный запуск

### Вместе с бэкендом (рекомендуется)

Из корня репозитория одной командой (`start.py` сам установит `node_modules` при первом запуске и поднимет API на `http://127.0.0.1:8000` и фронтенд на `http://localhost:5173`):

```bash
uv run --no-project --python 3.12 start.py
```

Чтобы запустить только бэкенд без фронтенда, добавьте флаг `--backend-only`.

### Отдельно от `start.py`

При уже работающем бэкенде (`http://127.0.0.1:8000`):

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
- `npx shadcn@latest add <component>` — добавить UI-компонент из `shadcn/ui` в `src/components/ui/`

## Маршруты

- `/` — Приветствие (редирект на `/feed`, если пользователь уже авторизован)
- `/login` — Вход по почте
- `/feed` — Лента публикаций и кластеров
- `/item/:id` — Разбор публикации или кластера
- `/item/:id/source_reader` — Ридер первоисточника
