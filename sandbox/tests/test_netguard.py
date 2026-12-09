import pytest

from netguard import block_reason, check_input_url, is_public, parse_allowlist

PUBLIC_IP = "93.184.215.14"


def fake_dns(table):
    return lambda host: table.get(host, [])


@pytest.mark.parametrize("ip", [
    "127.0.0.1", "10.1.2.3", "172.16.0.5", "192.168.1.1",
    "169.254.169.254",  # cloud metadata
    "100.64.0.1", "0.0.0.0", "::1", "fd00::1", "fe80::1", "::ffff:127.0.0.1", "224.0.0.1",
])
def test_non_public_addresses(ip):
    assert not is_public(ip)


def test_public_address():
    assert is_public(PUBLIC_IP)


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://10.0.0.1:8080/x", "http://[::1]/", "http://169.254.169.254/latest",
])
def test_private_ip_urls_are_blocked(url):
    assert block_reason(url, allow=set()) == "private_ip"


def test_hostname_pointing_at_private_ip_is_blocked():
    dns = fake_dns({"evil.example": [PUBLIC_IP, "10.0.0.5"]})
    assert block_reason("https://evil.example/", allow=set(), resolver=dns) == "private_ip"


def test_localhost_is_blocked():
    assert block_reason("http://localhost:9000/", allow=set()) == "private_ip"


def test_public_host_is_allowed():
    dns = fake_dns({"shop.example": [PUBLIC_IP]})
    assert block_reason("https://shop.example/", allow=set(), resolver=dns) is None


def test_unresolvable_host_is_blocked():
    assert block_reason("https://nope.invalid/", allow=set(), resolver=fake_dns({})) == "dns_failed"


def test_allowlist_needs_matching_host_and_port():
    allow = parse_allowlist(["demo-site:8090"])
    dns = fake_dns({"demo-site": ["172.18.0.4"]})
    assert block_reason("http://demo-site:8090/s/qs4821", allow, dns) is None
    assert block_reason("http://Demo-Site:8090/", allow, dns) is None
    assert block_reason("http://demo-site:8091/", allow, dns) == "private_ip"
    assert block_reason("http://demo-site/", allow, dns) == "private_ip"


def test_allowlist_entry_must_have_port():
    with pytest.raises(ValueError):
        parse_allowlist(["demo-site"])


def test_in_browser_schemes_are_not_network():
    assert block_reason("data:text/html,hi", allow=set()) is None


def test_other_schemes_are_blocked():
    assert block_reason("ftp://files.example/x", allow=set()) == "scheme_not_allowed"


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x.example/", "javascript:alert(1)", "", "http://"])
def test_bad_input_urls_are_rejected(url):
    assert check_input_url(url) is not None


def test_too_long_input_url_is_rejected():
    assert check_input_url("https://a.example/" + "x" * 2100) is not None


def test_good_input_url():
    assert check_input_url("https://quickship.example/s/qs4821") is None
