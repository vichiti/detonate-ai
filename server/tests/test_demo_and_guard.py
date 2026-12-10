"""Feature 14: the demo-sample cache, the access code and the rate limits."""

import hashlib
import json
import tomllib
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient

from app import demo_cache, guard
from app.main import app
from tests.test_orchestrator import (SMS, SMS_LINK, check_text, classifier, client, no_claude,  # noqa: F401
                                     read_events, use_claude, use_sandbox)

REPO = Path(__file__).parents[2]


@pytest.fixture
def cache_on(monkeypatch):
    monkeypatch.setenv("DEMO_CACHE", "1")
    monkeypatch.setattr(demo_cache, "GAP_SECONDS", 0)


def quickship_claude():
    return use_claude(haiku=classifier("sms_text", "safe", urls=[SMS_LINK]))


# ---------------------------------------------------------------- the demo samples list


def test_sample_hashes_match_the_files():
    samples = tomllib.loads((REPO / "server/app/demo_samples.toml").read_text())["sample"]
    assert len(samples) == 5
    for sample in samples:
        raw = (REPO / sample["path"]).read_bytes()
        if sample["kind"] == "text":
            raw = demo_cache.normalise(raw.decode()).encode()
        assert hashlib.sha256(raw).hexdigest() == sample["sha256"], sample["name"]


def test_text_is_matched_after_normalising(monkeypatch):
    monkeypatch.setenv("DEMO_CACHE", "1")
    assert demo_cache.sample_for(text="  " + SMS.replace("\n", "\r\n") + "\n")["name"] == "sms_quickship"
    assert demo_cache.sample_for(text=SMS + " please") is None
    monkeypatch.setenv("DEMO_CACHE", "0")
    assert demo_cache.sample_for(text=SMS) is None


# ---------------------------------------------------------------- the cache


def test_second_run_of_a_demo_sample_is_replayed(client, cache_on, quiet_guard):
    sent = quickship_claude()
    first = check_text(client, SMS)
    calls_after_first = len(sent)
    assert first["level"] == "danger" and "cached" not in first

    job = client.post("/check", data={"text": SMS}).json()
    with client.stream("GET", job["events"]) as response:
        response.read()
    events = read_events(response)
    assert len(sent) == calls_after_first  # no Claude, no sandbox the second time
    names = [name for name, _ in events]
    assert names[0] == "step" and "hop" in names and names[-1] == "verdict"
    replayed = events[-1][1]
    assert replayed["id"] == job["id"] and replayed["cached"] is True
    assert {k: v for k, v in replayed.items() if k not in ("id", "cached")} == \
        {k: v for k, v in first.items() if k != "id"}


def test_a_degraded_run_is_not_kept(client, cache_on, quiet_guard):
    no_claude()
    use_sandbox(lambda request: httpx2.Response(503, json={"error": "sandbox is busy, try again"}))
    assert check_text(client, SMS)["level"] == "danger"  # still red, but only partly checked
    assert not any(key.startswith("demo:") for key in quiet_guard.items)


def test_a_run_with_an_unexpected_level_is_not_kept():
    sample = demo_cache.BY_HASH[demo_cache.fingerprint(text=SMS)]
    assert not demo_cache.good_run(sample, [("verdict", {"level": "safe"})])
    assert not demo_cache.good_run(sample, [("error", {"error": "the check failed"})])
    assert demo_cache.good_run(sample, [("step", {"ai": "ok"}), ("verdict", {"level": "danger"})])


def test_other_inputs_are_never_stored(client, cache_on, quiet_guard):
    quickship_claude()
    check_text(client, SMS + " Reply STOP to opt out.")
    assert not any(key.startswith("demo:") for key in quiet_guard.items)


# ---------------------------------------------------------------- access code


def test_no_code_needed_when_unset(client):
    quickship_claude()
    assert client.post("/check", data={"text": "hello"}).status_code == 202


def test_access_code(client, monkeypatch):
    quickship_claude()
    monkeypatch.setenv("ACCESS_CODE", "sunrise-2026")
    assert client.post("/check", data={"text": "hello"}).status_code == 401
    assert client.post("/check", data={"text": "hello"}, headers={"X-Access-Code": "wrong"}).status_code == 401
    assert client.post("/detonate", json={"url": SMS_LINK}).status_code == 401
    assert client.post("/mcp", json={}).status_code == 401
    assert client.get("/health").status_code == 200

    job = client.post("/check", data={"text": "hello"}, headers={"X-Access-Code": "sunrise-2026"})
    assert job.status_code == 202
    # Following the check needs no code (EventSource can't send headers; the id is the secret).
    with client.stream("GET", job.json()["events"]) as response:
        response.read()
    assert read_events(response)[-1][0] == "verdict"
    assert client.get(job.json()["result"]).status_code == 200


# ---------------------------------------------------------------- rate limits


def test_per_visitor_limit(client, monkeypatch):
    quickship_claude()
    monkeypatch.setenv("RATE_PER_MINUTE", "3")
    statuses = [client.post("/check", data={"text": "hello"}).status_code for _ in range(4)]
    assert statuses == [202, 202, 202, 429]
    limited = client.post("/check", data={"text": "hello"})
    assert limited.headers["retry-after"] == "60"


def test_cached_demo_samples_are_not_rate_limited(client, cache_on, monkeypatch):
    quickship_claude()
    monkeypatch.setenv("RATE_PER_MINUTE", "1")
    check_text(client, SMS)  # live
    assert all(check_text(client, SMS)["cached"] for _ in range(5))  # a presenter repeating the demo
    assert client.post("/check", data={"text": "hello"}).status_code == 429  # a second live check
    monkeypatch.setenv("FLOOD_PER_MINUTE", "7")  # 7 requests so far
    assert client.post("/check", data={"text": SMS}).status_code == 429  # but floods are still stopped


def test_daily_cap_counts_live_checks_only(client, cache_on, monkeypatch):
    quickship_claude()
    monkeypatch.setenv("DAILY_LIVE_CHECKS", "1")
    check_text(client, SMS)  # live: uses the one live check of the day
    assert client.post("/check", data={"text": "hello"}).status_code == 429
    assert check_text(client, SMS)["cached"] is True  # the demo sample still works, from the cache


def test_store_down_fails_open(client, monkeypatch):
    quickship_claude()

    class DownStore:
        async def incr(self, key, ttl):
            return 0  # what RedisStore returns when Redis is unreachable

    monkeypatch.setattr(guard, "store", DownStore())
    monkeypatch.setenv("RATE_PER_MINUTE", "1")
    assert [client.post("/check", data={"text": "hi"}).status_code for _ in range(3)] == [202, 202, 202]


def test_redis_errors_become_misses():
    import asyncio

    from app.store import RedisStore
    unreachable = RedisStore("redis://127.0.0.1:1/0")
    assert asyncio.run(unreachable.get("x")) is None
    assert asyncio.run(unreachable.incr("x", 60)) == 0


# ---------------------------------------------------------------- CORS


def test_cors_is_off_by_default(client):
    response = client.options("/check", headers={"Origin": "https://evil.example",
                                                 "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in response.headers


def test_cors_origins_setting(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://detonate-ai.pages.dev/, http://localhost:4173")
    assert guard.cors_origins() == ["https://detonate-ai.pages.dev", "http://localhost:4173"]
