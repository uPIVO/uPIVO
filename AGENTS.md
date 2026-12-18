# Инструкции проекта

## Язык проекта

В этом проекте документация, сообщения коммитов и остальные проектные тексты ведутся на русском языке. Это относится также к заголовкам и описаниям PR и Issues, комментариям и docstrings, сообщениям CLI, ошибкам и логам, а также обсуждениям и отчётам.

Идентификаторы кода, имена API и переменных окружения, команды, пути и технические обозначения сохраняйте в принятой технической форме; не переводите их механически.

## Размещение документации

Документацию отдельных компонентов размещайте в `docs/` (например, `docs/REDDIT.md`), не в корне репозитория.

## Дизайн и Figma

Правила дизайна, UI-кита (`shadcn/ui`), мобильной эргономики и организации холста Figma описаны в `docs/DESIGN.md` — читайте этот файл при работе с макетами или фронтендом. Реестр экранов, состояний, переходов прототипа и словарь UI-терминов хранятся в `docs/SCREENS.md` — сверяйтесь с ним до работы с макетами/фронтендом и синхронизируйте с доской Figma после изменений экранов или переходов.

## Фронтенд (стек и паттерны)

- **Стек:** React + Vite + TypeScript (`strict: true`) + Redux Toolkit + React Router (`react-router-dom`) + `axios` + `shadcn/ui` поверх Tailwind CSS (если в ветке ещё используется SCSS без Tailwind, сначала проверить `package.json`/`components.json`).
- **UI-компоненты (`shadcn/ui`) и стилизация (`Tailwind CSS`):** базовые компоненты (кнопки, карточки, модалки, табы и т.д.) не верстаем вручную с нуля, а добавляем через CLI `npx shadcn@latest add <component>`. Если в `frontend/` ещё не настроены Tailwind CSS и `components.json` — инициализировать через `npx shadcn@latest init`. После перехода на Tailwind CSS кастомные компоненты тоже писать на Tailwind + CSS Custom Properties темы, не плодя параллельно новые `.scss`-файлы.
- **TypeScript:** обязательный `tsc --noEmit` в `typecheck` и `build`; без `any`, `as any`, `@ts-ignore` и непроверенных `!`; union-литералы / `as const` вместо `enum`; `unknown` + narrowing для внешних данных.
- **React:** только функциональные компоненты, `<StrictMode>`, стабильные `key` по `id`, без `{count && ...}` для чисел, производные значения вычислять в рендере (не в `useEffect`), обязательный cleanup в `useEffect`.
- **Redux Toolkit:** только типизированные `useAppDispatch` / `useAppSelector` (не сырые `useDispatch`/`useSelector`); явные `PayloadAction<T>` и 3 дженерика в `createAsyncThunk`; селекторы выносить отдельно и мемоизировать производные списки через `createSelector` (не делать инлайн-подписку на весь слайс или `.filter()` в `useAppSelector`); прокидывать `signal` из `thunkAPI` в запросы, отменять через `promise.abort()` на unmount, пробрасывать `AbortError` отдельно (не показывать как ошибку UI) и использовать `condition` от дублей.
- **HTTP и доступность:** HTTP-запросы идут через `axios` (`src/api/client.ts`); отменённые запросы (`CanceledError` / `AbortError`) пробрасывать отдельно от сетевых ошибок; семантический HTML (`<main>`, `<button>`, `<label htmlFor>`, `aria-label` на иконочных кнопках), видимый `:focus-visible`, `100dvh`, без горизонтального скролла на `320px`, тап-таргеты `≥ 44×44px`, чистая консоль без предупреждений React.

## Запуск локального окружения

Для поднятия PostgreSQL, Redis, синхронизации зависимостей и применения миграций используйте `start.py` из корня репозитория (он сам выбирает `docker compose` или `podman-compose`, ждёт готовности БД/Redis и прогоняет `alembic upgrade head`):

- `uv run --no-project --python 3.12 start.py --setup` — поднять `postgres` и `redis`, дождаться готовности и применить миграции без запуска API.
- `uv run --no-project --python 3.12 start.py` — то же самое + запуск локального FastAPI (`uvicorn --reload`).
- `uv run --no-project --python 3.12 start.py --check` — прогнать `ruff` и `pytest` без контейнеров.
- `uv run --no-project --python 3.12 start.py --stop` — остановить `postgres` и `redis` с сохранением данных.
