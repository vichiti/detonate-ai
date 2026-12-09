"""What is this domain? Age, TLS certificate, blocklists, look-alikes, punycode, shorteners.

Every check returns {"status": "ok" | "skipped" | "error", ...} and never raises,
so a slow or missing service can't break /detonate. Results feed rules.py.

Privacy: Safe Browsing and VirusTotal are only *asked* about a URL.
We never submit URLs to VirusTotal (that would make the user's link public).
"""

import asyncio
import base64
import ipaddress
import os
import socket
import ssl
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx2
import tldextract
from cryptography import x509
from rapidfuzz import fuzz

TIMEOUT_SECONDS = 5
MAX_HOSTS = 5
LOOK_ALIKE_THRESHOLD = 85

RDAP_URL = "https://rdap.org/domain/{}"
SAFE_BROWSING_URL = "https://safebrowsing.googleapis.com/v4/threatMatches:find"
VIRUSTOTAL_URL = "https://www.virustotal.com/api/v3/urls/{}"

CONFIG = tomllib.loads((Path(__file__).parent / "brands.toml").read_text())
# Bundled public-suffix list only: no download at runtime, no cache files.
EXTRACT = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)

# Characters scammers swap in to look like real letters.
LOOK_ALIKE_CHARS = str.maketrans({
    "0": "o", "1": "l", "3": "e", "4": "a", "5": "s", "7": "t", "8": "b",
    # Cyrillic and Greek letters that look Latin
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i",
    "ј": "j", "ѕ": "s", "ԁ": "d", "ο": "o", "α": "a", "ν": "v", "ι": "i", "κ": "k", "τ": "t",
})


def ok(**fields):
    return {"status": "ok", **fields}


def skipped(reason):
    return {"status": "skipped", "reason": reason}


def error(reason):
    return {"status": "error", "reason": reason}


def now_utc():
    return datetime.now(UTC)


# ---------------------------------------------------------------- domain names


def host_of(url):
    return (urlsplit(url).hostname or "").lower()


def registered_domain(host):
    """'login.quickshlp.top' -> 'quickshlp.top'; None for 'demo-site' or an IP address."""
    parts = EXTRACT(host)
    return parts.top_domain_under_public_suffix or None


def to_unicode(host):
    try:
        return host.encode("ascii").decode("idna")
    except (UnicodeError, ValueError):
        return host


def punycode_check(host):
    is_punycode = any(label.startswith("xn--") for label in host.split("."))
    return ok(is_punycode=is_punycode, unicode=to_unicode(host) if is_punycode else host)


def shortener_check(host, shorteners=None):
    shorteners = set(shorteners if shorteners is not None else CONFIG["shorteners"]["domains"])
    domain = registered_domain(host) or host
    return ok(is_shortener=domain in shorteners or host in shorteners)


def normalise(label):
    """'qu1ck-shіp' (with a Cyrillic і) -> 'quickship'."""
    text = to_unicode(label).lower().translate(LOOK_ALIKE_CHARS)
    text = text.replace("rn", "m").replace("vv", "w")
    return "".join(ch for ch in text if ch.isalnum())


def look_alike_check(host, brands=None):
    brands = brands if brands is not None else CONFIG["brands"]
    domain = registered_domain(host)
    label = EXTRACT(host).domain if domain else host.split(".")[0]
    name = normalise(label)
    matches = []
    for brand in brands:
        official = {d.lower() for d in brand["official_domains"]}
        if host in official or domain in official:
            continue  # the real thing
        for keyword in brand["keywords"]:
            keyword = normalise(keyword)
            if keyword in name:
                score = 100.0
            else:
                score = fuzz.ratio(name, keyword)
                if len(keyword) >= 5:
                    score = max(score, fuzz.partial_ratio(keyword, name))
            if score >= LOOK_ALIKE_THRESHOLD:
                matches.append({"brand": brand["name"], "official_domain": sorted(official)[0],
                                "score": round(score)})
                break
    return ok(matches=matches)


# ---------------------------------------------------------------- domain age (RDAP)


async def domain_age(client, domain, now=None):
    """Registration date from RDAP, the JSON successor to WHOIS."""
    if not domain:
        return skipped("not_public_domain")
    try:
        response = await client.get(RDAP_URL.format(domain), timeout=TIMEOUT_SECONDS)
    except httpx2.TimeoutException:
        return error("timeout")
    except httpx2.HTTPError:
        return error("unreachable")
    if response.status_code == 404:
        return error("no_rdap_record")
    if response.status_code != 200:
        return error(f"http_{response.status_code}")
    try:
        events = response.json().get("events", [])
        created = next(e["eventDate"] for e in events if e.get("eventAction") == "registration")
        created_at = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except (ValueError, KeyError, StopIteration, AttributeError):
        return error("no_registration_date")
    age = ((now or now_utc()) - created_at).days
    return ok(created=created_at.date().isoformat(), age_days=age)


# ---------------------------------------------------------------- TLS certificate


def is_public(ip):
    address = ipaddress.ip_address(ip.split("%")[0])
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


def resolve(host):
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
    except socket.gaierror:
        return []


def fetch_cert(ip, host):
    """Return (DER certificate bytes, verification error or None). Connects to exactly `ip`."""
    def grab(context):
        with socket.create_connection((ip, 443), timeout=TIMEOUT_SECONDS) as sock:
            with context.wrap_socket(sock, server_hostname=host) as tls:
                return tls.getpeercert(binary_form=True)

    try:
        return grab(ssl.create_default_context()), None
    except ssl.SSLCertVerificationError as exc:
        loose = ssl.create_default_context()
        loose.check_hostname = False
        loose.verify_mode = ssl.CERT_NONE
        return grab(loose), exc.verify_message or "verification failed"


async def tls_certificate(url, resolver=resolve, cert_fetcher=fetch_cert, now=None):
    if urlsplit(url).scheme != "https":
        return skipped("not_https")
    host = host_of(url)
    ips = await asyncio.to_thread(resolver, host)
    if not ips:
        return error("dns_failed")
    if not all(is_public(ip) for ip in ips):
        return error("private_address")  # never probe our own network
    try:
        der, verify_error = await asyncio.wait_for(
            asyncio.to_thread(cert_fetcher, ips[0], host), TIMEOUT_SECONDS + 1)
    except (OSError, TimeoutError, ssl.SSLError):
        return error("tls_failed")
    cert = x509.load_der_x509_certificate(der)
    issued = cert.not_valid_before_utc
    return ok(
        issued=issued.date().isoformat(),
        expires=cert.not_valid_after_utc.date().isoformat(),
        cert_age_days=((now or now_utc()) - issued).days,
        issuer=cert.issuer.rfc4514_string(),
        valid=verify_error is None,
        error=verify_error,
    )


# ---------------------------------------------------------------- Safe Browsing and VirusTotal


async def safe_browsing(client, urls, key):
    if not key:
        return skipped("no_api_key")
    body = {
        "client": {"clientId": "detonate-ai", "clientVersion": "0.1"},
        "threatInfo": {
            "threatTypes": ["MALWARE", "SOCIAL_ENGINEERING", "UNWANTED_SOFTWARE",
                            "POTENTIALLY_HARMFUL_APPLICATION"],
            "platformTypes": ["ANY_PLATFORM"],
            "threatEntryTypes": ["URL"],
            "threatEntries": [{"url": url} for url in urls],
        },
    }
    try:
        # Key goes in a header, not the URL, so it doesn't end up in logs.
        response = await client.post(SAFE_BROWSING_URL, json=body, timeout=TIMEOUT_SECONDS,
                                      headers={"X-Goog-Api-Key": key})
    except httpx2.TimeoutException:
        return error("timeout")
    except httpx2.HTTPError:
        return error("unreachable")
    if response.status_code != 200:
        return error(f"http_{response.status_code}")
    matches = [{"url": m["threat"]["url"], "threat_type": m["threatType"]}
               for m in response.json().get("matches", [])]
    return ok(matches=matches)


def virustotal_id(url):
    return base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")


async def virustotal(client, urls, key):
    """Look up only. Never POST: submitting would publish the user's link."""
    if not key:
        return skipped("no_api_key")
    results = []
    for url in urls:
        try:
            response = await client.get(VIRUSTOTAL_URL.format(virustotal_id(url)),
                                        headers={"x-apikey": key}, timeout=TIMEOUT_SECONDS)
        except httpx2.TimeoutException:
            return error("timeout")
        except httpx2.HTTPError:
            return error("unreachable")
        if response.status_code == 404:
            results.append({"url": url, "known": False})
            continue
        if response.status_code == 429:
            return error("rate_limited")
        if response.status_code != 200:
            return error(f"http_{response.status_code}")
        stats = response.json()["data"]["attributes"].get("last_analysis_stats", {})
        results.append({"url": url, "known": True, "malicious": stats.get("malicious", 0),
                        "suspicious": stats.get("suspicious", 0), "harmless": stats.get("harmless", 0)})
    return ok(urls=results)


# ---------------------------------------------------------------- putting it together


class DomainChecker:
    """Runs every check. Tests pass fakes for the network parts."""

    def __init__(self, client, safe_browsing_key=None, virustotal_key=None,
                 resolver=resolve, cert_fetcher=fetch_cert, now=now_utc):
        self.client = client
        self.safe_browsing_key = safe_browsing_key
        self.virustotal_key = virustotal_key
        self.resolver = resolver
        self.cert_fetcher = cert_fetcher
        self.now = now

    async def check_host(self, url):
        host = host_of(url)
        domain = registered_domain(host)
        age, tls = await asyncio.gather(
            domain_age(self.client, domain, self.now()),
            tls_certificate(url, self.resolver, self.cert_fetcher, self.now()),
        )
        return {
            "host": host,
            "registered_domain": domain,
            "age": age,
            "tls": tls,
            "look_alike": look_alike_check(host),
            "punycode": punycode_check(host),
            "shortener": shortener_check(host),
        }

    def start(self, input_url):
        """Start checking the link's own host right away (runs while the sandbox works)."""
        return asyncio.create_task(self.check_host(input_url))

    async def finish(self, input_url, report, first_host_task):
        """Check the other hosts the sandbox visited, plus the blocklists."""
        visited = [h["url"] for h in report.get("hops", []) if h.get("url", "").startswith("http")]
        urls_by_host = {}
        for url in [input_url, *visited]:
            urls_by_host.setdefault(host_of(url), url)
        other_urls = [u for h, u in list(urls_by_host.items())[1:MAX_HOSTS]]

        final_url = report.get("final_url") or input_url
        lookup_urls = list(dict.fromkeys([input_url, final_url] if final_url.startswith("http") else [input_url]))

        first, others, sb, vt = await asyncio.gather(
            first_host_task,
            asyncio.gather(*(self.check_host(u) for u in other_urls)),
            safe_browsing(self.client, list(dict.fromkeys([input_url, *visited])), self.safe_browsing_key),
            virustotal(self.client, lookup_urls, self.virustotal_key),
        )
        return {"hosts": [first, *others], "safe_browsing": sb, "virustotal": vt}


def api_key(name):
    """A key from the environment, or None if unset or still the .env.example placeholder."""
    value = os.environ.get(name, "").strip()
    return None if not value or value.startswith("your_") else value


async def domain_checker():
    """FastAPI dependency. Keys are optional; checks without a key are skipped."""
    async with httpx2.AsyncClient(follow_redirects=True, timeout=TIMEOUT_SECONDS) as client:
        yield DomainChecker(
            client,
            safe_browsing_key=api_key("SAFE_BROWSING_KEY"),
            virustotal_key=api_key("VIRUSTOTAL_KEY"),
        )
