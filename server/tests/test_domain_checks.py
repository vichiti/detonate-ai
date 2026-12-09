"""Domain checks with every outside service mocked. No network needed."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.checks import domain
from app.checks.domain import (
    DomainChecker, domain_age, look_alike_check, punycode_check, registered_domain, safe_browsing,
    shortener_check, tls_certificate, virustotal, virustotal_id,
)

NOW = datetime(2026, 12, 9, tzinfo=UTC)
PUBLIC_IP = "93.184.215.14"


def run(coro):
    return asyncio.run(coro)


def client_with(handler):
    """An httpx2 client whose requests go to `handler` instead of the internet."""
    seen = []

    def recording(request):
        seen.append(request)
        return handler(request)

    return httpx2.AsyncClient(transport=httpx2.MockTransport(recording)), seen


def rdap(created):
    return {"objectClassName": "domain", "events": [
        {"eventAction": "registration", "eventDate": created},
        {"eventAction": "expiration", "eventDate": "2030-01-01T00:00:00Z"},
    ]}


# ---------------------------------------------------------------- domain age (RDAP)


def test_new_domain_age():
    client, seen = client_with(lambda r: httpx2.Response(200, json=rdap("2026-11-27T10:00:00Z")))
    result = run(domain_age(client, "quickshlp.top", NOW))
    assert result == {"status": "ok", "created": "2026-11-27", "age_days": 11}
    assert str(seen[0].url) == "https://rdap.org/domain/quickshlp.top"


def test_old_domain_age():
    client, _ = client_with(lambda r: httpx2.Response(200, json=rdap("1995-08-14T04:00:00Z")))
    assert run(domain_age(client, "example.com", NOW))["age_days"] > 11000


def test_rdap_follows_redirect_to_registry():
    def handler(request):
        if request.url.host == "rdap.org":
            return httpx2.Response(302, headers={"Location": "https://rdap.registry.example/domain/x.top"})
        return httpx2.Response(200, json=rdap("2026-12-01T00:00:00Z"))

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler), follow_redirects=True)
    assert run(domain_age(client, "x.top", NOW))["age_days"] == 8


@pytest.mark.parametrize("response, reason", [
    (httpx2.Response(404), "no_rdap_record"),
    (httpx2.Response(500), "http_500"),
    (httpx2.Response(200, json={"events": []}), "no_registration_date"),
])
def test_domain_age_problems(response, reason):
    client, _ = client_with(lambda r: response)
    assert run(domain_age(client, "x.top", NOW)) == {"status": "error", "reason": reason}


def test_domain_age_timeout():
    def slow(request):
        raise httpx2.ReadTimeout("slow", request=request)

    client, _ = client_with(slow)
    assert run(domain_age(client, "x.top", NOW)) == {"status": "error", "reason": "timeout"}


def test_no_public_domain_is_skipped_without_a_request():
    client, seen = client_with(lambda r: httpx2.Response(200))
    assert run(domain_age(client, None, NOW)) == {"status": "skipped", "reason": "not_public_domain"}
    assert seen == []


# ---------------------------------------------------------------- TLS certificate


def self_signed_cert(issued):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "quickshlp.top")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(issued).not_valid_after(issued + timedelta(days=90))
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.DER)


def test_fresh_self_signed_certificate():
    der = self_signed_cert(NOW - timedelta(days=2))
    result = run(tls_certificate("https://quickshlp.top/", resolver=lambda h: [PUBLIC_IP],
                                 cert_fetcher=lambda ip, h: (der, "self-signed certificate"), now=NOW))
    assert result["status"] == "ok"
    assert result["cert_age_days"] == 2
    assert result["issued"] == "2026-12-07"
    assert result["valid"] is False
    assert result["error"] == "self-signed certificate"
    assert "quickshlp.top" in result["issuer"]


def test_certificate_fetch_connects_to_checked_ip():
    calls = []

    def fetcher(ip, host):
        calls.append((ip, host))
        return self_signed_cert(NOW - timedelta(days=400)), None

    result = run(tls_certificate("https://shop.example.com/", lambda h: [PUBLIC_IP], fetcher, NOW))
    assert result["valid"] is True
    assert calls == [(PUBLIC_IP, "shop.example.com")]


@pytest.mark.parametrize("ips", [["127.0.0.1"], ["10.0.0.4"], [PUBLIC_IP, "169.254.169.254"]])
def test_private_address_is_never_contacted(ips):
    def fetcher(ip, host):
        raise AssertionError("must not connect")

    result = run(tls_certificate("https://evil.example.com/", lambda h: ips, fetcher, NOW))
    assert result == {"status": "error", "reason": "private_address"}


def test_http_link_has_no_certificate():
    assert run(tls_certificate("http://demo-site:8090/", now=NOW)) == {"status": "skipped", "reason": "not_https"}


def test_tls_connection_failure():
    def fetcher(ip, host):
        raise ConnectionRefusedError()

    result = run(tls_certificate("https://down.example.com/", lambda h: [PUBLIC_IP], fetcher, NOW))
    assert result == {"status": "error", "reason": "tls_failed"}


# ---------------------------------------------------------------- Safe Browsing


def test_safe_browsing_match():
    def handler(request):
        assert request.headers["X-Goog-Api-Key"] == "test-key"
        assert "key=" not in str(request.url)  # key stays out of the URL
        urls = [e["url"] for e in json.loads(request.content)["threatInfo"]["threatEntries"]]
        assert urls == ["https://quickshlp.top/pay"]
        return httpx2.Response(200, json={"matches": [{
            "threatType": "SOCIAL_ENGINEERING", "platformType": "ANY_PLATFORM",
            "threat": {"url": "https://quickshlp.top/pay"}}]})

    client, _ = client_with(handler)
    result = run(safe_browsing(client, ["https://quickshlp.top/pay"], "test-key"))
    assert result == {"status": "ok", "matches": [
        {"url": "https://quickshlp.top/pay", "threat_type": "SOCIAL_ENGINEERING"}]}


def test_safe_browsing_clean():
    client, _ = client_with(lambda r: httpx2.Response(200, json={}))
    assert run(safe_browsing(client, ["https://example.com/"], "test-key")) == {"status": "ok", "matches": []}


def test_safe_browsing_without_key_sends_nothing():
    client, seen = client_with(lambda r: httpx2.Response(200, json={}))
    assert run(safe_browsing(client, ["https://example.com/"], None)) == {"status": "skipped", "reason": "no_api_key"}
    assert seen == []


def test_safe_browsing_bad_key():
    client, _ = client_with(lambda r: httpx2.Response(400))
    assert run(safe_browsing(client, ["https://example.com/"], "bad"))["status"] == "error"


# ---------------------------------------------------------------- VirusTotal


def vt_report(malicious, suspicious=0, harmless=60):
    return {"data": {"attributes": {"last_analysis_stats": {
        "malicious": malicious, "suspicious": suspicious, "harmless": harmless, "undetected": 10}}}}


def test_virustotal_malicious_and_unknown():
    def handler(request):
        assert request.method == "GET"  # never submit
        assert request.headers["x-apikey"] == "vt-key"
        if request.url.path.endswith(virustotal_id("https://quickshlp.top/")):
            return httpx2.Response(200, json=vt_report(malicious=5, suspicious=1))
        return httpx2.Response(404, json={"error": {"code": "NotFoundError"}})

    client, seen = client_with(handler)
    result = run(virustotal(client, ["https://quickshlp.top/", "https://quickshlp.top/pay"], "vt-key"))
    assert result == {"status": "ok", "urls": [
        {"url": "https://quickshlp.top/", "known": True, "malicious": 5, "suspicious": 1, "harmless": 60},
        {"url": "https://quickshlp.top/pay", "known": False},
    ]}
    assert all(r.method == "GET" for r in seen)


def test_virustotal_rate_limit():
    client, _ = client_with(lambda r: httpx2.Response(429))
    assert run(virustotal(client, ["https://x.top/"], "vt-key")) == {"status": "error", "reason": "rate_limited"}


def test_virustotal_without_key_sends_nothing():
    client, seen = client_with(lambda r: httpx2.Response(200))
    assert run(virustotal(client, ["https://x.top/"], None)) == {"status": "skipped", "reason": "no_api_key"}
    assert seen == []


def test_virustotal_id_is_unpadded_base64url():
    assert virustotal_id("http://a.b/?q=1") == "aHR0cDovL2EuYi8_cT0x"


# ---------------------------------------------------------------- look-alikes, punycode, shorteners


@pytest.mark.parametrize("host", [
    "quickshlp.top",             # l instead of i
    "qu1ckship.in",              # 1 instead of i
    "quickship-refund.xyz",      # brand inside a longer name
    "login.quickshlp-courier.top",
    "quickshіp.in".encode("idna").decode(),  # Cyrillic і, written as punycode
    "sunrise-traders.shop",
])
def test_look_alikes_are_caught(host):
    assert look_alike_check(host)["matches"], host


@pytest.mark.parametrize("host", ["quickship.example", "sunrisetraders.example", "sunrise-bakery.example",
                                  "example.com", "demo-site"])
def test_real_and_unrelated_domains_are_not_look_alikes(host):
    assert look_alike_check(host)["matches"] == []


def test_look_alike_names_the_brand():
    match = look_alike_check("quickshlp.top")["matches"][0]
    assert match["brand"] == "QuickShip Courier"
    assert match["official_domain"] == "quickship.example"
    assert match["score"] >= 85


def test_punycode():
    host = "quickshіp.in".encode("idna").decode()
    result = punycode_check(host)
    assert result["is_punycode"] is True
    assert result["unicode"] == "quickshіp.in"
    assert punycode_check("quickship.in")["is_punycode"] is False


@pytest.mark.parametrize("host, expected", [("bit.ly", True), ("www.tinyurl.com", True), ("t.co", True),
                                            ("quickship.example", False), ("bitly.example.com", False)])
def test_shorteners(host, expected):
    assert shortener_check(host)["is_shortener"] is expected


def test_registered_domain():
    assert registered_domain("login.quickshlp.top") == "quickshlp.top"
    assert registered_domain("a.b.co.uk") == "b.co.uk"
    assert registered_domain("demo-site") is None
    assert registered_domain("127.0.0.1") is None


# ---------------------------------------------------------------- everything together


def fake_internet(request):
    if request.url.host == "rdap.org":
        return httpx2.Response(200, json=rdap("2026-12-01T00:00:00Z"))
    if request.url.host == "safebrowsing.googleapis.com":
        return httpx2.Response(200, json={})
    if request.url.host == "www.virustotal.com":
        return httpx2.Response(404)
    raise AssertionError(f"unexpected request {request.url}")


def checker(client, **kwargs):
    der = self_signed_cert(NOW - timedelta(days=1))
    return DomainChecker(client, resolver=lambda h: [PUBLIC_IP], cert_fetcher=lambda ip, h: (der, None),
                         now=lambda: NOW, **kwargs)


def test_checker_covers_every_visited_host():
    report = {"final_url": "https://quickshlp.top/pay", "hops": [
        {"url": "https://bit.ly/abc"}, {"url": "https://quickshlp.top/pay"}]}

    async def go():
        client, seen = client_with(fake_internet)
        check = checker(client, safe_browsing_key="k", virustotal_key="v")
        return await check.finish("https://bit.ly/abc", report, check.start("https://bit.ly/abc")), seen

    result, seen = run(go())
    hosts = {h["host"]: h for h in result["hosts"]}
    assert set(hosts) == {"bit.ly", "quickshlp.top"}
    assert hosts["bit.ly"]["shortener"]["is_shortener"] is True
    assert hosts["quickshlp.top"]["look_alike"]["matches"][0]["brand"] == "QuickShip Courier"
    assert hosts["quickshlp.top"]["age"]["age_days"] == 8
    assert hosts["quickshlp.top"]["tls"]["cert_age_days"] == 1
    assert result["safe_browsing"] == {"status": "ok", "matches": []}
    assert [u["url"] for u in result["virustotal"]["urls"]] == ["https://bit.ly/abc", "https://quickshlp.top/pay"]
    assert not any(r.method == "POST" and r.url.host == "www.virustotal.com" for r in seen)


def test_checker_without_keys_for_demo_site():
    report = {"final_url": "http://demo-site:8090/verify?id=QS4821",
              "hops": [{"url": "http://demo-site:8090/s/qs4821"}, {"url": "http://demo-site:8090/verify?id=QS4821"}]}

    async def go():
        client, seen = client_with(fake_internet)
        check = checker(client)
        url = "http://demo-site:8090/s/qs4821"
        return await check.finish(url, report, check.start(url)), seen

    result, seen = run(go())
    assert seen == []  # nothing to look up: no public domain, no keys
    [host] = result["hosts"]
    assert host["age"] == {"status": "skipped", "reason": "not_public_domain"}
    assert host["tls"] == {"status": "skipped", "reason": "not_https"}
    assert result["safe_browsing"]["reason"] == result["virustotal"]["reason"] == "no_api_key"


def test_at_most_five_hosts():
    hops = [{"url": f"https://site{i}.example.com/"} for i in range(9)]

    async def go():
        client, _ = client_with(fake_internet)
        check = checker(client)
        return await check.finish("https://start.example.com/", {"hops": hops}, check.start("https://start.example.com/"))

    assert len(run(go())["hosts"]) == domain.MAX_HOSTS


@pytest.mark.parametrize("value, expected", [
    ("", None), ("your_google_safe_browsing_key_here", None), ("  ", None), ("AIza-real", "AIza-real")])
def test_api_key_ignores_placeholders(monkeypatch, value, expected):
    monkeypatch.setenv("SAFE_BROWSING_KEY", value)
    assert domain.api_key("SAFE_BROWSING_KEY") == expected
