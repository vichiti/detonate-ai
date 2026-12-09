# detonate-ai
scam detection

## Layout
- `server/` — FastAPI backend
- `sandbox/` — isolated browser for opening links (not built yet)
- `frontend/` — Vue 3 + Vite + Tailwind
- `demo-samples/` — fake test pages with made-up brands only

## Run locally

Copy the env template and fill in your keys:

```bash
cp .env.example .env
```

Server + Redis in Docker (API on http://localhost:8001):

```bash
docker compose up --build
```

Server tests:

```bash
cd server && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest
```

Frontend dev server:

```bash
cd frontend && npm install && npm run dev
```
