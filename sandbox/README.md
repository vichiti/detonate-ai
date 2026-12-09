# sandbox

Opens a suspicious link in a locked-down Chromium and reports what it does.
The server calls it through `POST /detonate`; nothing here is reachable from outside Docker.

```bash
curl -s -X POST localhost:8001/detonate -H 'content-type: application/json' \
  -d '{"url":"http://demo-site:8090/s/qs4821"}'
```

## Report

```jsonc
{
  "input_url": "...", "final_url": "...", "timed_out": false, "error": null,
  "hops": [
    // arrived_by: initial | http (3xx) | js | meta | refresh_header | form | click | other
    {"index": 0, "url": "...", "status": 302, "arrived_by": "initial", "location": "/track?id=QS4821",
     "screenshot": null, "forms": []},
    {"index": 2, "url": "...", "status": 200, "arrived_by": "js", "screenshot": "<base64 JPEG>",
     "forms": [{"action": "...", "method": "post", "cross_origin": false,
                "fields": [{"name": "otp", "kind": "otp"}]}]}  // kinds: password, otp, card, upi_pin
  ],
  "blocked_requests": [{"url": "...", "reason": "private_ip"}],  // or dns_failed, scheme_not_allowed
  "downloads_blocked": ["..."]
}
```

- A 3xx hop draws nothing, so it has no screenshot. A page that leaves before it can be drawn gets `"screenshot_note": "left before render"`.
- `arrived_by` comes from Chromium's own record of why it navigated, not from guessing.
- Sensitive fields outside a `<form>` are reported with `action: null` (sent by JavaScript).

## Safety

| Rule (CLAUDE.md #7) | How |
|---|---|
| Non-root | runs as `pwuser`; no effective capabilities |
| Read-only filesystem | `read_only: true`; only `/tmp` and `/home/pwuser` are writable (tmpfs) |
| 30 s timeout | one deadline around each run; the service kills the process at 35 s |
| No downloads | `accept_downloads=False`; attempts are listed in `downloads_blocked` |
| Private IPs blocked | see below |

**Private IPs.** Every browser connection goes through `egress_proxy.py`, a small proxy inside
the sandbox. It resolves the host once, refuses loopback/LAN/link-local/metadata addresses, and then
connects to exactly the address it checked. This covers redirects, images and scripts,
WebSockets, and DNS rebinding. `netguard.py` also checks each request before it leaves the page.
Only `SANDBOX_ALLOW_PRIVATE` (set in `docker-compose.yml`, currently `demo-site:8090`) may be private.
Callers of the API can't change it.

**Chromium's own sandbox stays on.** Docker's default seccomp profile blocks the user namespaces
it needs, so the container uses `seccomp_profile.json`, Playwright's published profile
(from github.com/microsoft/playwright, `utils/docker/seccomp_profile.json`): Docker's default
plus `clone`/`setns`/`unshare`. `SYS_CHROOT` is added back so Chromium can chroot inside its own namespace.
`pwuser` still has no effective capabilities, and `no-new-privileges` is set.

Also: service workers blocked, no permissions granted, fresh browser per run, at most 2 runs at once,
the sandbox network can't reach Redis, and no ports are published to the host.

## Files

- `detonate.py` — `python3 detonate.py <url> [--allow-private host:port]`, prints the JSON report
- `egress_proxy.py` — the connect-time IP check
- `netguard.py` — URL and IP rules (pure Python)
- `forms.js` — runs in the page and finds password / OTP / card / UPI PIN fields
- `service.py` — internal HTTP API on port 9000 used by the server

## Tests

Network rules (no browser, runs on your Mac):

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest tests/test_netguard.py
```

Browser tests run inside the real hardened container. Playwright doesn't support Chromium on macOS 13,
and testing where it actually runs is better anyway. They use demo sample 1 and need no network:

```bash
docker compose --profile test run --rm --build sandbox-tests
```
