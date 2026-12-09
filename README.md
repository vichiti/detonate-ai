# detonate-ai
scam detection

## Layout
- `server/` — FastAPI backend
  - `app/guardian/prescan.py` — finds hidden tricks in PDFs and images before any AI reads them
  - `app/guardian/rules.py` — plain-Python rules (SAFE < CAUTION < DANGER < BLOCK), final say on every verdict
  - `app/checks/domain.py` — domain age (RDAP), TLS certificate, Safe Browsing, VirusTotal, look-alikes, punycode, shorteners
- `sandbox/` — locked-down Chromium that opens suspicious links (see [sandbox/README.md](sandbox/README.md))
- `frontend/` — Vue 3 + Vite + Tailwind
- `demo-samples/` — fake test pages with made-up brands only

## Run locally

Copy the env template and fill in your keys. `SAFE_BROWSING_KEY` and `VIRUSTOTAL_KEY` are optional;
without them those two checks are skipped. VirusTotal is only asked about links, never sent them.

```bash
cp .env.example .env
```

Server, Redis, sandbox and the demo site in Docker (API on http://localhost:8001):

```bash
docker compose up --build
```

Check a link in the sandbox (demo sample 1):

```bash
curl -s -X POST localhost:8001/detonate -H 'content-type: application/json' -d '{"url":"http://demo-site:8090/s/qs4821"}'
```

Sandbox browser tests (run inside the hardened container):

```bash
docker compose --profile test run --rm --build sandbox-tests
```

Server tests (the image OCR tests need Tesseract: `brew install tesseract` on macOS; without it they are skipped):

```bash
cd server && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest
```

Frontend dev server:

```bash
cd frontend && npm install && npm run dev
```
