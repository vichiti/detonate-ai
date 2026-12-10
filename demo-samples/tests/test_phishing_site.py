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


def test_fee_form_leads_to_the_hidden_step(port):
    status, location, _ = request(port, "POST", "/verify", body="mobile=9000000000&otp=123456")
    assert status == 303
    assert location == "/confirm?id=QS4821"


def test_hidden_step_asks_for_upi_pin_and_offers_an_app(port):
    status, _, html = request(port, "GET", "/confirm?id=QS4821")
    assert status == 200
    assert 'name="upi_pin"' in html
    assert 'href="/app/quickship-helper.apk"' in html


def test_app_link_is_a_harmless_download(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", "/app/quickship-helper.apk")
    response = conn.getresponse()
    assert response.getheader("Content-Disposition").startswith("attachment")
    assert response.read() == b"demo file, not an app"


def test_hidden_step_submit_shows_done_page(port):
    status, _, html = request(port, "POST", "/confirm", body="upi_pin=0000")
    assert status == 200
    assert "Payment received" in html


def test_unknown_path_is_404(port):
    status, _, _ = request(port, "GET", "/admin")
    assert status == 404
