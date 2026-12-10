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

## Use it from Claude (MCP)

The API also serves an MCP server at `http://localhost:8001/mcp` (MCP Python SDK 2.3, spec 2026-07-28).
It is local only: port 8001 listens on this Mac, and `/mcp` accepts only `localhost` / `127.0.0.1`.

| Tool | Does |
|---|---|
| `detonate_url` | Opens a link in the sandbox and returns the verdict (an MCP Task for clients that support Tasks) |
| `check_bill` / `scan_contract` | A bill or agreement as base64 → verdict |
| `guardian_verdict` | The fixed rules alone on a message, instant, no AI |
| `rescue_steps` | Asks "already shared an OTP, sent money or installed an app?" (elicitation) → the 7 rescue steps |

Skills over MCP: every folder in `server/app/skills/` (`detonate-ai`, `contract-traps`) is listed by
`skills/list` and readable as `skill://<name>/<file>` resources.

Code: `server/app/mcp_server.py` (tools), `mcp_tasks.py` (Tasks), `mcp_skills.py` (Skills), tests in `server/tests/test_mcp.py`.

**Claude Code** (with `docker compose up -d` running):

```bash
claude mcp add --transport http detonate-ai http://localhost:8001/mcp
```

Then in a new Claude Code session: *"Check this link: http://quickshlp-courier.test:8090/s/qs4821"*.

**Claude Desktop** (chat): add to `claude_desktop_config.json` (runs the server inside the container over stdio):

```json
{
  "mcpServers": {
    "detonate-ai": {
      "command": "docker",
      "args": ["compose", "-f", "/full/path/to/detonate-ai/docker-compose.yml",
               "exec", "-T", "server", "python", "-m", "app.mcp_server"]
    }
  }
}
```

## Optional: Claude browser agent (bonus, off by default)

Plain Playwright only watches a link. With `BROWSER_AGENT=1`, Claude Sonnet 5.5 with the browser use
tool (`browser_toolset_20260801`) also clicks through the page's buttons and forms in the same sandbox,
so the Guardian judges the hidden steps too. On sample 1 it fills the fee form with fake data and
reaches `/confirm`, which asks for a UPI PIN: the verdict goes from DANGER to BLOCK.

```bash
BROWSER_AGENT=1 docker compose up -d --build server sandbox
```

(or put `BROWSER_AGENT=1` in `.env`). Limits are enforced by the sandbox executor (`sandbox/browse.py`),
not by the prompt: it types only fake canary data (test card 4111 1111 1111 1111, mobile 9000000000,
OTP 123456, PIN 0000, ...), never runs page JavaScript or uploads files, only goes back/reloads or to
sites the link already led to, blocks downloads, and kills the session after 30 seconds. It may press a
scam page's "Pay" button, but only with that fake data, so no money can move. Claude's pages are
evidence for `rules.py`; its own words never set a level. Code: `server/app/agents/browse.py`.

## Demo and deployment

- **Run the full demo:** `python3 scripts/demo.py run --times 3`. It runs all 5 samples through the API and checks each verdict.
- **Demo-sample cache:** the 5 samples in `server/app/demo_samples.toml` are cached in Redis after a good live run, so a repeat takes about 2 s. Nothing else anyone sends is ever stored.
- **Offline demo mode:** if the API can't be reached, the frontend replays a recorded check of a demo sample (`frontend/public/demo/`, made by `scripts/demo.py record`). A banner says it's a recording. `?demo=1` forces it.
- **Access code and rate limits:** set `ACCESS_CODE` to require the `X-Access-Code` header. There are limits per visitor and per day on live checks (`server/app/guard.py`).
- **Deploy:** frontend to Cloudflare Pages, backend to an Oracle Cloud Arm VM with Caddy. See [deploy/README.md](deploy/README.md).
