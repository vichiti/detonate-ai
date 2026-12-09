import http.client
import threading

import pytest

from phishing_site.server import make_server


@pytest.fixture(scope="module")
def port():
    server = make_server(port=0)  # free port on 127.0.0.1
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def request(port, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": "application/x-www-form-urlencoded"} if body else {}
    conn.request(method, path, body=body, headers=headers)
    response = conn.getresponse()
    return response.status, response.getheader("Location"), response.read().decode()


def test_server_binds_to_localhost_only(port):
    server = make_server(port=0)
    assert server.server_address[0] == "127.0.0.1"
    server.server_close()


def test_page_a_is_a_302_to_page_b(port):
    status, location, _ = request(port, "GET", "/s/qs4821")
    assert status == 302
    assert location == "/track?id=QS4821"


def test_page_b_redirects_with_javascript_to_page_c(port):
    status, _, html = request(port, "GET", "/track?id=QS4821")
    assert status == 200
    assert "location.href = '/verify?id=QS4821'" in html


def test_page_c_has_otp_form(port):
    status, _, html = request(port, "GET", "/verify?id=QS4821")
    assert status == 200
    assert "QuickShip Courier" in html
    assert '<form method="post" action="/verify">' in html
    assert 'name="otp"' in html


def test_form_submit_shows_done_page(port):
    status, _, html = request(port, "POST", "/verify", body="mobile=9999999999&otp=123456")
    assert status == 200
    assert "Payment received" in html


def test_unknown_path_is_404(port):
    status, _, _ = request(port, "GET", "/admin")
    assert status == 404
