# Quickstart: Running UPIVO Frontend + Backend Locally

## 1. Start Backend (PostgreSQL + Redis + FastAPI)

From the repository root:

```bash
uv run --no-project --python 3.12 start.py
```

FastAPI will listen on `http://127.0.0.1:8000`.

## 2. Start Frontend (Vite + React)

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Requests to `/api/*` and `/media/*` are automatically proxied to `http://127.0.0.1:8000`.

## 3. Quality Checks

```bash
cd frontend
npm run lint
npm run typecheck
npm run test
npm run build
```
