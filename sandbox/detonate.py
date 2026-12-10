"""Open a suspicious link in a locked-down Chromium and report what it does.

    python detonate.py <url> [--allow-private host:port ...] [--events]

Prints JSON: every hop (url, status, how we got there), a screenshot per
rendered page, sensitive forms, blocked requests and blocked downloads.
The page is untrusted: we only observe it, never type into it or click.

With --events it prints one JSON line per hop the moment the browser starts it,
then a last line with the full report, so callers can show progress live.
"""

import argparse
import asyncio
import base64
import json
import sys
import time
from pathlib import Path

from playwright.async_api import async_playwright

from egress_proxy import EgressProxy
from netguard import block_reason, check_input_url, parse_allowlist

DEADLINE_SECONDS = 30  # whole run, including browser start
SETTLE_SECONDS = 4     # stop once nothing has navigated for this long
MAX_HOPS = 25
VIEWPORT = {"width": 1280, "height": 800}
FORMS_JS = (Path(__file__).parent / "forms.js").read_text()

# Chromium's own reason for a page-initiated navigation -> our label
NAVIGATION_REASONS = {
    "metaTagRefresh": "meta",
    "scriptInitiated": "js",
    "httpHeaderRefresh": "refresh_header",
    "formSubmissionGet": "form",
    "formSubmissionPost": "form",
    "anchorClick": "click",
}


class Detonation:
    """Collects what happens while one link is opened."""

    def __init__(self, url, allow, on_hop=None):
        self.allow = allow
        self.on_hop = on_hop  # called with each new hop, for live progress
        self.result = {
            "input_url": url,
            "final_url": None,
            "timed_out": False,
            "error": None,
            "hops": [],
            "blocked_requests": [],
            "downloads_blocked": [],
        }
        self.hop_by_request = {}
        self.nav_reasons = {}  # url -> label, from Chromium
        self.last_navigation = time.monotonic()
        self.tasks = set()

    # ---- network guard ---------------------------------------------------

    async def guard_request(self, route):
        request = route.request
        reason = await asyncio.to_thread(block_reason, request.url, self.allow)
        if reason is None:
            await route.continue_()
            return
        self.record_block(request.url, reason)
        hop = self.hop_by_request.get(request)
        if hop is not None:
            hop["blocked"] = reason
        await route.abort("blockedbyclient")

    def record_block(self, url, reason):
        self.result["blocked_requests"].append({"url": url, "reason": reason})

    async def guard_websocket(self, ws):
        reason = await asyncio.to_thread(block_reason, ws.url.replace("ws", "http", 1), self.allow)
        if reason is None:
            ws.connect_to_server()
        else:
            self.result["blocked_requests"].append({"url": ws.url, "reason": reason})
            await ws.close()

    # ---- hops ------------------------------------------------------------

    def is_main_navigation(self, request):
        return request.is_navigation_request() and request.frame == self.page.main_frame

    def on_request(self, request):
        if not self.is_main_navigation(request):
            return
        hops = self.result["hops"]
        if len(hops) >= MAX_HOPS:
            return
        if not hops:
            arrived_by = "initial"
        elif request.redirected_from is not None:
            arrived_by = "http"
        else:
            arrived_by = self.nav_reasons.pop(request.url, "other")
        hop = {
            "index": len(hops),
            "url": request.url,
            "status": None,
            "arrived_by": arrived_by,
            "screenshot": None,
            "forms": [],
        }
        hops.append(hop)
        self.hop_by_request[request] = hop
        self.last_navigation = time.monotonic()
        if self.on_hop:
            self.on_hop({"index": hop["index"], "url": hop["url"], "arrived_by": arrived_by})

    def on_response(self, response):
        hop = self.hop_by_request.get(response.request)
        if hop is None:
            return
        hop["status"] = response.status
        blocked = response.headers.get("x-detonate-blocked")  # set by our proxy
        if blocked:
            hop["blocked"] = blocked
        if 300 <= response.status < 400:
            hop["location"] = response.headers.get("location")

    def on_navigation_requested(self, event):
        if event.get("frameId") == self.main_frame_id:
            self.nav_reasons[event["url"]] = NAVIGATION_REASONS.get(event.get("reason"), "other")

    def on_load(self, page):
        url = page.url
        task = asyncio.ensure_future(self.capture(url))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def capture(self, url):
        """Screenshot + forms for the page that just loaded."""
        hop = next(
            (h for h in reversed(self.result["hops"])
             if h["url"] == url and not (300 <= (h["status"] or 0) < 400)),
            None,
        )
        if hop is None:
            return
        try:
            forms = await self.page.evaluate(FORMS_JS)
            image = await self.page.screenshot(type="jpeg", quality=70)
        except Exception:
            hop["screenshot_note"] = "left before render"
            return
        if self.page.url != url:  # navigated away while we were capturing
            hop["screenshot_note"] = "left before render"
            return
        hop["forms"] = forms
        hop["screenshot"] = base64.b64encode(image).decode()

    def on_download(self, download):
        self.result["downloads_blocked"].append(download.url)

    # ---- run ---------------------------------------------------------------

    async def open(self, playwright, url):
        """Start the hardened browser, open url and wait until redirects go quiet. Call close() after."""
        # All browser traffic goes through our proxy, which re-checks every
        # connection (including redirects) against the private-IP rules.
        self.proxy = await EgressProxy(self.allow, self.record_block).start()
        self.browser = await playwright.chromium.launch(
            chromium_sandbox=True,
            proxy={"server": f"http://127.0.0.1:{self.proxy.port}"},
        )
        self.context = context = await self.browser.new_context(
            accept_downloads=False,
            service_workers="block",
            viewport=VIEWPORT,
        )
        await context.route("**/*", self.guard_request)
        await context.route_web_socket("**/*", self.guard_websocket)

        self.page = page = await context.new_page()
        cdp = await context.new_cdp_session(page)
        frame_tree = await cdp.send("Page.getFrameTree")
        self.main_frame_id = frame_tree["frameTree"]["frame"]["id"]
        cdp.on("Page.frameRequestedNavigation", self.on_navigation_requested)
        await cdp.send("Page.enable")

        page.on("request", self.on_request)
        page.on("response", self.on_response)
        page.on("load", self.on_load)
        page.on("download", self.on_download)

        try:
            await page.goto(url, wait_until="load")
        except Exception as exc:
            self.result["error"] = str(exc).splitlines()[0]
        await self.settle()

    async def settle(self, quiet=SETTLE_SECONDS):
        """Keep watching for JS / meta redirects until nothing has navigated for `quiet` seconds."""
        while time.monotonic() - self.last_navigation < quiet:
            await asyncio.sleep(0.25)
        if self.tasks:
            await asyncio.wait(self.tasks, timeout=5)

    async def close(self):
        self.result["final_url"] = self.page.url if hasattr(self, "page") else None
        if hasattr(self, "browser"):
            await self.browser.close()
        if hasattr(self, "proxy"):
            await self.proxy.close()

    async def run(self, playwright, url):
        try:
            await self.open(playwright, url)
        finally:
            await self.close()


async def detonate(url, allow=(), deadline=DEADLINE_SECONDS, on_hop=None):
    """Open url in the sandbox browser and return the report as a dict."""
    error = check_input_url(url)
    if error:
        raise ValueError(error)
    job = Detonation(url, parse_allowlist(allow), on_hop)
    async with async_playwright() as playwright:
        try:
            await asyncio.wait_for(job.run(playwright, url), timeout=deadline)
        except TimeoutError:
            job.result["timed_out"] = True
    return job.result


def main():
    parser = argparse.ArgumentParser(description="Detonate a link in the sandbox browser.")
    parser.add_argument("url")
    parser.add_argument("--allow-private", action="append", default=[], metavar="HOST:PORT",
                        help="private address the browser may still reach (demo server only)")
    parser.add_argument("--deadline", type=float, default=DEADLINE_SECONDS)
    parser.add_argument("--events", action="store_true", help="print each hop live as a JSON line")
    args = parser.parse_args()

    def print_hop(hop):
        print(json.dumps({"event": "hop", "hop": hop}), flush=True)

    try:
        report = asyncio.run(detonate(args.url, args.allow_private, args.deadline,
                                      on_hop=print_hop if args.events else None))
    except ValueError as exc:
        print(json.dumps({"error": str(exc)}))
        sys.exit(2)
    print(json.dumps({"event": "report", "report": report} if args.events else report))


if __name__ == "__main__":
    main()
