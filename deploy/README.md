# Deploying Detonate AI

- **Frontend** (Vue, static files) → Cloudflare Pages, or Vercel (see step 5).
- **Backend** (API, sandbox, Redis, demo site) → one Oracle Cloud Ampere A1 VM (arm64, Always Free), with Docker Compose and Caddy for HTTPS.

```
phone / laptop ──► https://<project>.pages.dev  (Cloudflare Pages: the Vue app + offline demo recordings)
                      │  fetch + live events, with X-Access-Code
                      ▼
                 https://<API_HOST>  (Caddy, automatic HTTPS)  ──►  server ──► sandbox, redis, demo-site
```

## 1. Create the VM (Oracle Cloud console)

1. Go to **Compute → Instances → Create instance**:
   - **Image:** Canonical Ubuntu 24.04.
   - **Shape:** Ampere `VM.Standard.A1.Flex`. 2 OCPU and 12 GB RAM is plenty; the sandbox needs about 1 GB.
   - **SSH key:** add yours.
2. Under **Networking → the subnet's Security List**, add ingress rules for TCP 80, TCP 443 and UDP 443 from `0.0.0.0/0`.
3. Note the VM's public IP.

## 2. Pick the API address

With your own domain, point an `A` record, such as `api.example.com`, to the VM's IP.

Without one, use `api.<IP>.sslip.io` (for example `api.203.0.113.10.sslip.io`). It resolves to that IP, and Caddy can still get a real certificate for it.

## 3. Set up the VM

```bash
ssh ubuntu@<IP>
git clone https://github.com/vichiti/detonate-ai.git && cd detonate-ai
bash deploy/setup.sh       # Docker + Compose, opens ports 80/443 in the VM's firewall
exit                       # log in again so the docker group applies
```

## 4. Configure and start the backend

```bash
ssh ubuntu@<IP> && cd detonate-ai
cp .env.example .env && nano .env
```

Fill in `.env`. It is never committed (CLAUDE.md rule 8).

```
ANTHROPIC_API_KEY=...                         # your key
API_HOST=api.203.0.113.10.sslip.io            # step 2
ACCESS_CODE=<a long random code>              # e.g. from: openssl rand -base64 12
ALLOWED_ORIGINS=https://detonate-ai.pages.dev # the Pages address from step 5 (no trailing slash)
```

Then start everything:

```bash
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml up -d --build
curl https://$API_HOST/health          # {"status":"ok"}
```

- Compose refuses to start if `API_HOST`, `ACCESS_CODE` or `ALLOWED_ORIGINS` is missing.
- Only Caddy is reachable from outside. The API port, the sandbox and Redis are not.
- Everything restarts by itself after a crash or a reboot.
- `BROWSER_AGENT` is forced off here.

## 5. Deploy the frontend (Cloudflare Pages)

**Workers & Pages → Create → Pages → Connect to Git**, then choose this repository:

| Setting | Value |
|---|---|
| Framework preset | Vue (or None) |
| Root directory | `frontend` |
| Build command | `npm run build` |
| Build output directory | `dist` |
| Environment variable | `VITE_API_BASE` = `https://<API_HOST>` |
| Environment variable | `NODE_VERSION` = `22` (the default Node on Pages is too old for Vite) |

The Pages address must match `ALLOWED_ORIGINS` on the VM. If you change it, update `.env` and run the `up -d` command again.

`frontend/public/_headers` sets the security headers. The demo recordings in `frontend/public/demo/` are served with the app.

### Or: deploy the frontend on Vercel

Use this instead of Cloudflare Pages, not as well. **Add New → Project**, then import this repository:

| Setting | Value |
|---|---|
| Root Directory | `frontend` |
| Framework Preset | Vite (detected) |
| Build / Output | taken from `frontend/vercel.json` (`npm run build` → `dist`) |
| Environment variable | `VITE_API_BASE` = `https://<API_HOST>` |
| Node.js Version | 22.x (**Settings → Build and Deployment**) |

- `frontend/vercel.json` sets the same security headers as `_headers`, which Vercel ignores.
- Set `ALLOWED_ORIGINS=https://<project>.vercel.app` in `.env` on the VM, then run the `up -d` command again. If you add a custom domain, put that address there instead, or list both, separated by a comma.
- Preview deployments get their own addresses, which aren't in `ALLOWED_ORIGINS`. Live checks fail on them, but offline replays still work. Test live checks on the production address.
- `VITE_API_BASE` is built into the app. If you change it, redeploy.

**Frontend only, no backend:** open `https://<project>.vercel.app/?demo=1`. All 5 samples replay from the recordings, with the "Offline demo" banner.

## 6. Warm up and rehearse

From your laptop:

```bash
python3 scripts/demo.py run --times 3 --api https://<API_HOST> --code <ACCESS_CODE>
```

- **Round 1** runs live (about 10 s a sample) and fills the cache.
- **Rounds 2 and 3** replay from the cache in about 2 s each.
- **Exit code 0** means the full demo ran 3 times in a row without failing.
- **Before the demo:** open the Pages address on the demo phone once and enter the access code. It's saved on that device.

## On the day: if something breaks

| Problem | What happens |
|---|---|
| Venue Wi-Fi or the VM is down, the API is busy or rate-limited | The 5 demo samples replay their recording, with a banner saying so. Other inputs show the usual error. |
| Want to be sure nothing depends on the network | Open `https://<project>.pages.dev/?demo=1`: the samples replay without calling the API. |
| A sample's verdict changed | The cache only keeps complete runs with the expected level (`server/app/demo_samples.toml`), so a bad run never replaces a good one. |

To refresh the offline recordings after changing the rules, run this against a local stack, then commit the new files:

```bash
python3 scripts/demo.py record
```

## Limits and settings (`.env` on the VM)

| Variable | Default | Meaning |
|---|---|---|
| `ACCESS_CODE` | (required) | Needed for every POST and `/mcp`. Results and live events are open (their id is the secret). |
| `RATE_PER_MINUTE` | 10 | Live checks a minute per visitor |
| `FLOOD_PER_MINUTE` | 60 | Any checks a minute per visitor, cached demo samples included |
| `DAILY_LIVE_CHECKS` | 200 | Live checks a day in total: caps the Claude bill |
| `DEMO_CACHE` | 1 | `0` turns the demo-sample cache off |

Visitors are counted by a salted hash of their IP, kept for 2 minutes. Redis keeps nothing on disk.

## Updating

```bash
cd detonate-ai && git pull
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml up -d --build
```
