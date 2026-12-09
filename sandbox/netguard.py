"""Network rules for the sandbox browser.

Pure Python, no browser needed, so it is easy to test on its own.
- Only http/https links can be detonated.
- Any request to a non-public IP (loopback, LAN, link-local, cloud metadata...)
  is blocked, unless its exact host:port is on the allowlist.
"""

import ipaddress
import socket
from urllib.parse import urlsplit

ALLOWED_SCHEMES = {"http", "https"}
MAX_URL_LENGTH = 2048


def check_input_url(url):
    """Return an error message if this URL may not be detonated, else None."""
    if not isinstance(url, str) or not url:
        return "url is required"
    if len(url) > MAX_URL_LENGTH:
        return f"url is longer than {MAX_URL_LENGTH} characters"
    parts = urlsplit(url)
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        return "only http and https links can be checked"
    if not parts.hostname:
        return "url has no host"
    return None


def host_port(url):
    """'http://Demo-Site:8090/x' -> ('demo-site', 8090)."""
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return (parts.hostname or "").lower(), port


def parse_allowlist(entries):
    """['demo-site:8090', ...] -> {('demo-site', 8090), ...}. Port is required."""
    allow = set()
    for entry in entries:
        entry = entry.strip()
        if not entry:
            continue
        host, _, port = entry.rpartition(":")
        if not host or not port.isdigit():
            raise ValueError(f"allowlist entry must be host:port, got {entry!r}")
        allow.add((host.strip("[]").lower(), int(port)))
    return allow


def resolve(host):
    """All IP addresses a host name points to. Empty list if it doesn't resolve."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return []
    return sorted({info[4][0] for info in infos})


def is_public(ip):
    address = ipaddress.ip_address(ip.split("%")[0])  # drop IPv6 zone like fe80::1%eth0
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


def block_reason(url, allow, resolver=resolve):
    """Why the browser must not fetch this URL, or None if it may.

    Called for every request the page makes, not just the first one.
    """
    scheme = urlsplit(url).scheme.lower()
    if scheme in ("data", "blob", "about"):
        return None  # handled inside the browser, no network
    if scheme not in ALLOWED_SCHEMES:
        return "scheme_not_allowed"
    host, port = host_port(url)
    if (host, port) in allow:
        return None
    addresses = resolver(host)
    if not addresses:
        return "dns_failed"
    if not all(is_public(ip) for ip in addresses):
        return "private_ip"
    return None
