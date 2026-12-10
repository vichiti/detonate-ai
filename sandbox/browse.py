"""Let Claude click through a suspicious page, inside the same locked-down browser as detonate.py.

    python browse.py <url> [--allow-private host:port ...]

Talks JSON lines over stdin/stdout (service.py relays them; the server relays Claude's calls):
  out: {"opened": {"page": <read_page text>, "browser_state": {...}}}     once the link has loaded
  in:  {"calls": [{"id", "name", "input"}, ...]}  ->  out: {"results": [...]}   one per call, in order
  in:  {"report": true}                            ->  out: {"report": <detonate.py-style report>}
Closes on end of input, and in any case after DEADLINE_SECONDS (rule 7).

The executor, not Claude, enforces the limits: it types only fake canary data, never runs page
JavaScript for Claude, only goes back/reload or to hosts this session already visited, and
blocks downloads. Hops found here are marked found_by "browser_agent" for the Guardian.
"""

import argparse
import asyncio
import base64
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from detonate import Detonation
from netguard import check_input_url, parse_allowlist

DEADLINE_SECONDS = 30
REFS_JS = (Path(__file__).parent / "refs.js").read_text()
TAB_ID = "tab-1"  # one tab: pop-ups are closed
MAX_TEXT = 8000
SAFE_KEYS = {"Enter", "Tab", "Escape", "Backspace", "Delete", "ArrowUp", "ArrowDown", "ArrowLeft",
             "ArrowRight", "PageUp", "PageDown", "Home", "End", "Space"}

# The only things the agent may type. Fake values that can't pay or log in anywhere.
CANARY = {
    "9000000000",            # mobile
    "4111 1111 1111 1111",   # card: the standard test number, never chargeable
    "4111111111111111",
    "12/30", "123",          # card expiry, CVV
    "123456",                # OTP
    "0000",                  # UPI PIN / PIN
    "Canary Test",           # name
    "canary@example.invalid",
    "QS4821",                # tracking id shown on the page itself
}
NOT_EXECUTED = "Not executed: an earlier action in this turn failed."


class Refused(Exception):
    """The action is not allowed in this sandbox (told to Claude as an error result)."""


class Session(Detonation):
    def __init__(self, url, allow):
        super().__init__(url, allow)
        self.hosts = set()
        self.first_new_hop = None
        self.last_state = None

    async def start(self, playwright, url):
        await self.open(playwright, url)
        self.context.on("page", lambda popup: asyncio.ensure_future(popup.close()))  # one tab only
        self.first_new_hop = len(self.result["hops"])  # everything after this, the agent found
        self.hosts = {urlsplit(h["url"]).hostname for h in self.result["hops"]}
        return {"page": await self.read_page("interactive"), "browser_state": self.state(force=True)}

    # ---- what Claude sees ---------------------------------------------------

    def state(self, force=False):
        """browser_state block, or None when nothing changed (as the tool docs ask)."""
        current = {"tab_id": TAB_ID, "title": "", "url": self.page.url, "active": True}
        if not force and current["url"] == (self.last_state or {}).get("url"):
            return None
        self.last_state = current
        return {"type": "browser_state", "tabs": [current]}

    async def read_page(self, filter_="interactive"):
        text = await self.page.evaluate(REFS_JS, filter_)
        return text[:MAX_TEXT] or "(no visible elements)"

    def element(self, target):
        if not isinstance(target, dict) or target.get("type") != "ref":
            raise Refused("Error: use an element ref from read_page or find.")
        ref = str(target.get("ref", ""))
        if not ref.startswith("ref_") or not ref[4:].isdigit():
            raise Refused(f"Error: {ref} is not a valid ref.")
        return self.page.locator(f'[data-detonate-ref="{ref}"]').first

    @staticmethod
    def canary(text):
        if str(text).strip() not in CANARY:
            raise Refused("Error: this sandbox only types fake test data. Allowed values: "
                          + ", ".join(sorted(CANARY)))
        return str(text).strip()

    async def after_action(self):
        """Give a click or submit time to navigate, and let redirects settle."""
        await asyncio.sleep(0.3)
        try:
            await self.page.wait_for_load_state("load", timeout=5000)
        except Exception:
            pass
        await self.settle(quiet=1.0)

    # ---- the member tools ---------------------------------------------------

    async def call(self, name, args):
        """Run one browser member tool. Returns content blocks (text, image, browser_state)."""
        page = self.page
        if name in ("read_page", "find"):
            text = await self.read_page("all" if args.get("filter") == "all" or name == "find" else "interactive")
            if name == "find":
                words = [w.lower() for w in str(args.get("query", "")).split() if len(w) > 2]
                matches = [line for line in text.splitlines() if any(w in line.lower() for w in words)]
                text = "\n".join(matches[:20]) or "No matches"
            return [{"type": "text", "text": text}]
        if name == "get_page_text":
            text = await page.evaluate("document.body ? document.body.innerText : ''")
            return [{"type": "text", "text": text[:MAX_TEXT]}]
        if name == "screenshot":
            image = await page.screenshot(type="png")
            return [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                 "data": base64.b64encode(image).decode()}}]
        if name == "left_click":
            target = args.get("target") or {}
            if target.get("type") == "coordinate":
                await page.mouse.click(int(target["x"]), int(target["y"]))
                label = f"({target['x']}, {target['y']})"
            else:
                await self.element(target).click(timeout=3000)
                label = f"element {target['ref']}"
            await self.after_action()
            return [{"type": "text", "text": f"Clicked {label}."}]
        if name == "form_input":
            locator = self.element(args.get("target"))
            value = args.get("value")
            if isinstance(value, bool):
                await locator.set_checked(value, timeout=3000)
            elif await locator.evaluate("el => el.tagName") == "SELECT":
                await locator.select_option(label=str(value), timeout=3000)
            else:
                await locator.fill(self.canary(value), timeout=3000)
            return [{"type": "text", "text": f"Set {args['target']['ref']} to {value}."}]
        if name == "type":
            await page.keyboard.type(self.canary(args.get("text", "")))
            return [{"type": "text", "text": "Typed."}]
        if name == "key":
            keys = str(args.get("text", "")).split()
            if not keys or any(k not in SAFE_KEYS for k in keys):
                raise Refused("Error: only Enter, Tab, Escape, arrows and editing keys are allowed here.")
            for _ in range(min(int(args.get("repeat", 1)), 10)):
                for key in keys:
                    await page.keyboard.press(key)
            await self.after_action()
            return [{"type": "text", "text": f"Pressed {' '.join(keys)}."}]
        if name == "scroll":
            delta = 300 * min(int(args.get("scroll_amount", 3)), 10)
            dx, dy = {"up": (0, -delta), "down": (0, delta), "left": (-delta, 0), "right": (delta, 0)}[
                args.get("scroll_direction", "down")]
            await page.mouse.wheel(dx, dy)
            return [{"type": "text", "text": "Scrolled."}]
        if name == "scroll_to":
            await self.element(args.get("target")).scroll_into_view_if_needed(timeout=3000)
            return [{"type": "text", "text": "Scrolled to the element."}]
        if name == "wait":
            await asyncio.sleep(min(float(args.get("duration", 1)), 3))
            await self.settle(quiet=0.5)
            return [{"type": "text", "text": "Waited."}]
        if name == "navigate":
            await self.navigate(str(args.get("url", "")))
            return [{"type": "text", "text": f"Navigated to {page.url}"}]
        if name == "list_tabs":
            return [self.state(force=True)]
        raise Refused(f"Error: {name} is not available in this sandbox.")

    async def navigate(self, url):
        if url in ("back", "forward", "reload"):
            await {"back": self.page.go_back, "forward": self.page.go_forward, "reload": self.page.reload}[url]()
        else:
            parts = urlsplit(url if "://" in url else "https://" + url)
            if parts.scheme not in ("http", "https") or parts.hostname not in self.hosts:
                raise Refused("Error: this sandbox only goes back, reloads, or opens pages on sites "
                              "this link already led to.")
            await self.page.goto(parts.geturl(), wait_until="load")
        await self.after_action()

    async def run_calls(self, calls):
        """One result per call, in order. After a failure, the rest are not executed."""
        results, failed = [], False
        for call in calls:
            result = {"tool_use_id": call["id"]}
            if failed:
                results.append({**result, "is_error": True, "content": [{"type": "text", "text": NOT_EXECUTED}]})
                continue
            try:
                content = await asyncio.wait_for(self.call(call["name"], call.get("input") or {}), timeout=10)
                if call["name"] != "list_tabs":
                    state = self.state()
                    content += [state] if state else []
                results.append({**result, "content": content})
            except Exception as exc:
                failed = True
                text = str(exc) if isinstance(exc, Refused) else f"Error: {str(exc).splitlines()[0][:300]}"
                results.append({**result, "is_error": True, "content": [{"type": "text", "text": text}]})
        return results

    def report(self):
        report = {**self.result, "final_url": self.page.url}
        for hop in report["hops"][self.first_new_hop:]:
            hop["found_by"] = "browser_agent"
        return report


async def serve(url, allow, read_line, write):
    """Open url, then answer commands until input ends or the deadline passes."""
    session = Session(url, parse_allowlist(allow))
    started = time.monotonic()
    async with async_playwright() as playwright:
        try:
            write({"opened": await asyncio.wait_for(session.start(playwright, url), timeout=DEADLINE_SECONDS)})
            while True:
                left = DEADLINE_SECONDS - (time.monotonic() - started)
                line = await asyncio.wait_for(read_line(), timeout=max(left, 0.1))
                if not line:
                    break
                command = json.loads(line)
                if "calls" in command:
                    left = DEADLINE_SECONDS - (time.monotonic() - started)
                    write({"results": await asyncio.wait_for(session.run_calls(command["calls"]), timeout=left)})
                elif command.get("report"):
                    write({"report": session.report()})
        except TimeoutError:
            write({"error": "time limit reached"})
        finally:
            await session.close()


def main():
    parser = argparse.ArgumentParser(description="Let the browser agent click through a link in the sandbox.")
    parser.add_argument("url")
    parser.add_argument("--allow-private", action="append", default=[], metavar="HOST:PORT")
    args = parser.parse_args()
    if error := check_input_url(args.url):
        print(json.dumps({"error": error}), flush=True)
        sys.exit(2)

    def write(item):
        print(json.dumps(item), flush=True)

    async def read_line():
        return await asyncio.to_thread(sys.stdin.readline)

    asyncio.run(serve(args.url, args.allow_private, read_line, write))


if __name__ == "__main__":
    main()
