"""POST /detonate with a fake sandbox (no browser, no Docker)."""

import asyncio
import json
import time
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.checks.domain import domain_checker
from app.main import app
from app.sandbox_client import sandbox_client

REPORT = {"input_url": "https://quickship.example/s/qs4821", "hops": [], "timed_out": False}


def use_fake_sandbox(handler):
    """Point the endpoint at a fake sandbox; returns the list of URLs it was asked for."""
    seen = []

    def recording(request):
        seen.append(request)
        return handler(request)

    async def fake_client():
        transport = httpx2.MockTransport(recording)
        async with httpx2.AsyncClient(transport=transport, base_url="http://sandbox") as client:
            yield client

    app.dependency_overrides[sandbox_client] = fake_client
    return seen


class FakeChecker:
    """Stands in for DomainChecker: no internet, records timing."""

    RESULT = {"hosts": [], "safe_browsing": {"status": "skipped", "reason": "no_api_key"},
              "virustotal": {"status": "skipped", "reason": "no_api_key"}}

    def __init__(self, delay=0.0):
        self.delay = delay
        self.first_host_done_at = None

    def start(self, url):
        async def first_host():
            await asyncio.sleep(self.delay)
            self.first_host_done_at = time.monotonic()
            return {"host": "x"}
        return asyncio.create_task(first_host())

    async def finish(self, url, report, first_host_task):
        await first_host_task
        return self.RESULT


def use_fake_checker(checker):
    async def provide():
        yield checker
    app.dependency_overrides[domain_checker] = provide


@pytest.fixture
def client():
    use_fake_checker(FakeChecker())
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_returns_sandbox_report_with_verdict(client):
    seen = use_fake_sandbox(lambda request: httpx2.Response(200, json=REPORT))
    response = client.post("/detonate", json={"url": "https://quickship.example/s/qs4821"})
    assert response.status_code == 200
    body = response.json()
    verdict = body.pop("verdict")
    assert body.pop("domain_checks") == FakeChecker.RESULT
    assert body == REPORT
    assert verdict["level"] == "caution"  # no hops = not checked fully, never safe
    assert seen[0].url.path == "/detonate"
    assert seen[0].read() == b'{"url":"https://quickship.example/s/qs4821"}'


def test_demo_sample_1_verdict_is_danger(client):
    report = json.loads((Path(__file__).parent / "fixtures" / "quickship_report.json").read_text())
    use_fake_sandbox(lambda request: httpx2.Response(200, json=report))
    verdict = client.post("/detonate", json={"url": "http://demo-site:8090/s/qs4821"}).json()["verdict"]
    assert verdict["level"] == "danger"
    assert "link.card_and_otp_together" in {r["code"] for r in verdict["reasons"]}


@pytest.mark.parametrize("body", [
    {},
    {"url": "ftp://files.example/x"},
    {"url": "file:///etc/passwd"},
    {"url": "javascript:alert(1)"},
    {"url": "https://a.example/" + "x" * 2100},
])
def test_rejects_bad_urls_without_calling_sandbox(client, body):
    seen = use_fake_sandbox(lambda request: httpx2.Response(200, json=REPORT))
    assert client.post("/detonate", json=body).status_code == 422
    assert seen == []


def test_caller_cannot_send_extra_options_to_sandbox(client):
    seen = use_fake_sandbox(lambda request: httpx2.Response(200, json=REPORT))
    client.post("/detonate", json={"url": "https://a.example/", "allow_private": ["redis:6379"]})
    assert seen[0].read() == b'{"url":"https://a.example/"}'


def test_sandbox_timeout_gives_504(client):
    def slow(request):
        raise httpx2.ReadTimeout("too slow", request=request)

    use_fake_sandbox(slow)
    assert client.post("/detonate", json={"url": "https://a.example/"}).status_code == 504


def test_sandbox_down_gives_502(client):
    def down(request):
        raise httpx2.ConnectError("refused", request=request)

    use_fake_sandbox(down)
    assert client.post("/detonate", json={"url": "https://a.example/"}).status_code == 502


def test_sandbox_crash_gives_502(client):
    use_fake_sandbox(lambda request: httpx2.Response(502, json={"error": "sandbox run failed"}))
    assert client.post("/detonate", json={"url": "https://a.example/"}).status_code == 502


def test_sandbox_busy_gives_503(client):
    use_fake_sandbox(lambda request: httpx2.Response(503, json={"error": "sandbox is busy, try again"}))
    response = client.post("/detonate", json={"url": "https://a.example/"})
    assert response.status_code == 503
    assert response.json()["detail"] == "sandbox is busy, try again"


def test_domain_checks_run_while_the_sandbox_works(client):
    checker = FakeChecker(delay=0.3)
    use_fake_checker(checker)
    sandbox_called_at = []

    def sandbox(request):
        sandbox_called_at.append(time.monotonic())
        return httpx2.Response(200, json=REPORT)

    use_fake_sandbox(sandbox)
    assert client.post("/detonate", json={"url": "https://a.example/"}).status_code == 200
    assert sandbox_called_at[0] < checker.first_host_done_at  # sandbox didn't wait for the checks


def test_domain_check_results_reach_the_verdict(client):
    checker = FakeChecker()
    checker.RESULT = {**FakeChecker.RESULT, "safe_browsing": {"status": "ok", "matches": [
        {"url": "https://a.example/", "threat_type": "SOCIAL_ENGINEERING"}]}}
    use_fake_checker(checker)
    report = {**REPORT, "hops": [{"index": 0, "url": "https://a.example/", "status": 200,
                                  "arrived_by": "initial", "screenshot": "x", "forms": []}]}
    use_fake_sandbox(lambda request: httpx2.Response(200, json=report))
    verdict = client.post("/detonate", json={"url": "https://a.example/"}).json()["verdict"]
    assert verdict["level"] == "block"
    assert {r["code"] for r in verdict["reasons"]} == {"domain.on_blocklist"}
