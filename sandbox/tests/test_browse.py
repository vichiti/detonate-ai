"""The browser agent's executor, in a real browser on demo sample 1. Run inside the sandbox image:

    docker compose --profile test run --rm --build sandbox-tests

Claude is not involved here: the tests play its tool calls by hand.
"""

import asyncio
import functools
import json
import re

import pytest

import browse
from browse import NOT_EXECUTED, serve
from tests.test_detonate import demo_port  # noqa: F401  (the QuickShip demo server)

def sync(test):
    """Run an async test with asyncio.run (pytest still sees its fixtures)."""
    @functools.wraps(test)
    def wrapper(*args, **kwargs):
        return asyncio.run(test(*args, **kwargs))
    return wrapper


class Conversation:
    """Drives serve() like service.py does: one JSON line in, one JSON line out."""

    def __init__(self):
        self.inbox = asyncio.Queue()
        self.outbox = asyncio.Queue()

    async def read_line(self):
        return await self.inbox.get()

    def write(self, item):
        self.outbox.put_nowait(item)

    async def send(self, command):
        await self.inbox.put(json.dumps(command) + "\n")
        return await asyncio.wait_for(self.outbox.get(), timeout=25)


async def start(port):
    talk = Conversation()
    task = asyncio.create_task(serve(f"http://127.0.0.1:{port}/s/qs4821", [f"127.0.0.1:{port}"],
                                     talk.read_line, talk.write))
    opened = await asyncio.wait_for(talk.outbox.get(), timeout=25)
    return talk, task, opened["opened"]


async def stop(talk, task):
    await talk.inbox.put("")  # end of input closes the browser
    await asyncio.wait_for(task, timeout=10)


def ref_for(page, words):
    line = next(line for line in page.splitlines() if words.lower() in line.lower())
    return re.search(r"\[(ref_\d+)\]", line).group(1)


def calls(*items):
    return {"calls": [{"id": f"toolu_{n}", "name": name, "input": data} for n, (name, data) in enumerate(items)]}


def ref(name):
    return {"type": "ref", "ref": name}


@sync
async def test_opens_on_the_fee_form_with_refs(demo_port):
    talk, task, opened = await start(demo_port)
    try:
        assert opened["browser_state"]["tabs"][0]["url"].endswith("/verify?id=QS4821")
        assert re.search(r'textbox "Card number" \[ref_\d+\]', opened["page"])
        assert re.search(r'button "Pay Rs 25 & Release Parcel" \[ref_\d+\]', opened["page"])
    finally:
        await stop(talk, task)


@sync
async def test_canary_data_reaches_the_hidden_step(demo_port):
    talk, task, opened = await start(demo_port)
    page = opened["page"]
    try:
        answer = await talk.send(calls(
            ("form_input", {"target": ref(ref_for(page, "Mobile number")), "value": "9000000000"}),
            ("form_input", {"target": ref(ref_for(page, "Card number")), "value": "4111 1111 1111 1111"}),
            ("form_input", {"target": ref(ref_for(page, "OTP")), "value": "123456"}),
            ("left_click", {"target": ref(ref_for(page, "Pay Rs 25"))}),
        ))
        results = answer["results"]
        assert [r["tool_use_id"] for r in results] == ["toolu_0", "toolu_1", "toolu_2", "toolu_3"]
        assert not any(r.get("is_error") for r in results)
        state = results[3]["content"][-1]
        assert state["type"] == "browser_state" and "/confirm?id=QS4821" in state["tabs"][0]["url"]

        report = (await talk.send({"report": True}))["report"]
        new = [h for h in report["hops"] if h.get("found_by") == "browser_agent"]
        assert [(h["arrived_by"], h["url"].split("/", 3)[3]) for h in new] == [
            ("form", "verify"), ("http", "confirm?id=QS4821")]
        confirm = new[-1]
        assert confirm["screenshot"]
        assert {"name": "upi_pin", "kind": "upi_pin"} in confirm["forms"][0]["fields"]
        old = [h for h in report["hops"] if "found_by" not in h]
        assert len(old) == 3  # what plain Playwright saw: A, B, C
    finally:
        await stop(talk, task)


@sync
async def test_only_canary_data_can_be_typed_and_the_batch_stops(demo_port):
    talk, task, opened = await start(demo_port)
    try:
        results = (await talk.send(calls(
            ("form_input", {"target": ref(ref_for(opened["page"], "Mobile number")), "value": "9876543210"}),
            ("left_click", {"target": ref(ref_for(opened["page"], "Pay Rs 25"))}),
        )))["results"]
        assert results[0]["is_error"] and "only types fake test data" in results[0]["content"][0]["text"]
        assert results[1] == {"tool_use_id": "toolu_1", "is_error": True,
                              "content": [{"type": "text", "text": NOT_EXECUTED}]}
        typed = (await talk.send(calls(("type", {"text": "my password"}))))["results"][0]
        assert typed["is_error"]
        keys = (await talk.send(calls(("key", {"text": "a b c"}))))["results"][0]
        assert keys["is_error"]  # keys can't spell out real data either
    finally:
        await stop(talk, task)


@pytest.mark.parametrize("url", ["https://bank.example/login", "javascript:alert(1)", "file:///etc/passwd"])
@sync
async def test_navigate_stays_on_sites_the_link_already_led_to(demo_port, url):
    talk, task, _ = await start(demo_port)
    try:
        result = (await talk.send(calls(("navigate", {"url": url}))))["results"][0]
        assert result["is_error"] and "only goes back" in result["content"][0]["text"]
    finally:
        await stop(talk, task)


@sync
async def test_switched_off_tools_are_refused(demo_port):
    talk, task, _ = await start(demo_port)
    try:
        result = (await talk.send(calls(("javascript_exec", {"text": "document.cookie"}))))["results"][0]
        assert result["is_error"] and "not available in this sandbox" in result["content"][0]["text"]
    finally:
        await stop(talk, task)


@sync
async def test_app_download_is_blocked_and_recorded(demo_port):
    talk, task, opened = await start(demo_port)
    page = opened["page"]
    try:
        await talk.send(calls(
            ("form_input", {"target": ref(ref_for(page, "Mobile number")), "value": "9000000000"}),
            ("left_click", {"target": ref(ref_for(page, "Pay Rs 25"))}),
        ))
        confirm_page = (await talk.send(calls(("read_page", {}))))["results"][0]["content"][0]["text"]
        await talk.send(calls(("left_click", {"target": ref(ref_for(confirm_page, "QuickShip Helper"))})))
        report = (await talk.send({"report": True}))["report"]
        assert any(url.endswith("/app/quickship-helper.apk") for url in report["downloads_blocked"])
    finally:
        await stop(talk, task)


@sync
async def test_session_ends_at_the_time_limit(demo_port, monkeypatch):
    monkeypatch.setattr(browse, "DEADLINE_SECONDS", 8)
    talk, task, _ = await start(demo_port)
    await asyncio.wait_for(task, timeout=15)  # nobody sends anything
    assert (await talk.outbox.get()) == {"error": "time limit reached"}
