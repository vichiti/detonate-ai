# detonate-ai
scam detection

## Layout
- `server/` — FastAPI backend
  - `app/agents/bill.py` — Bill Agent: Claude reads the bill, Python checks it (`POST /check-bill`)
  - `app/orchestrator.py` — one entry point: classifies the input (Claude Haiku 5.5 or plain Python), runs the helpers in parallel, final verdict (`POST /check`, live progress at `GET /check/{id}/events`)
  - `app/guardian/final.py` — combines every part's verdict; fixed English + Hindi headlines
  - `app/agents/link.py` — link helper: sandbox (hops streamed live) + domain checks + link rules
  - `app/agents/contract.py` — Contract Agent: trap clauses with page boxes, English + Hindi (`POST /scan-contract`)
  - `app/skills/contract-traps/` — the trap list and judging guide the Contract Agent uses
  - `app/checks/bill.py` — invoice maths, amount in words, GST slabs, GSTIN, IFSC, payee, urgency
  - `app/guardian/prescan.py` — finds hidden tricks in PDFs and images before any AI reads them
  - `app/guardian/rules.py` — plain-Python rules (SAFE < CAUTION < DANGER < BLOCK), final say on every verdict
  - `app/checks/domain.py` — domain age (RDAP), TLS certificate, Safe Browsing, VirusTotal, look-alikes, punycode, shorteners
- `sandbox/` — locked-down Chromium that opens suspicious links (see [sandbox/README.md](sandbox/README.md))
- `frontend/` — Vue 3 + Vite + Tailwind + Pinia + vue-i18n (English / Hindi)
  - three screens: drop zone → live helpers (Server-Sent Events) → red / amber / green result
  - `src/stores/check.js` — follows one check; `src/i18n/` — all text, plus a title per rule code
  - `src/components/RedirectMap.vue` — Vue Flow map of every page a link went through, the dangerous one in red
  - `src/components/DocumentViewer.vue` — PDF.js page with tappable boxes on trap clauses and hidden text
  - `src/components/RescueChecklist.vue` — after a red verdict: "already shared an OTP or paid?" → 7 tick-box rescue steps (1930, cybercrime.gov.in, bank, PINs, apps, Sanchar Saathi, proof); numbers are fixed in `src/rescue.js`, never taken from the message
- `demo-samples/` — fake test pages with made-up brands only

## Run locally

Copy the env template and fill in your keys. All keys are optional. Without `ANTHROPIC_API_KEY`
bills are checked by the Python rules only and can't be marked safe. Without `SAFE_BROWSING_KEY` and
`VIRUSTOTAL_KEY` those two checks are skipped. VirusTotal is only asked about links, never sent them.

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

Server tests (need Tesseract and zbar: `brew install tesseract zbar` on macOS; no API key needed):

```bash
cd server && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest
```

Frontend (needs the Docker stack above; it reaches the API through `/api`):

```bash
cd frontend && npm install && npm run dev
```

Open it on your phone (same Wi-Fi): run `npm run dev:phone` instead and open the **Network** address
Vite prints, e.g. `http://192.168.1.20:5173`. If macOS asks whether `node` may accept incoming
connections, allow it.

Frontend tests:

```bash
cd frontend && npm test
```
