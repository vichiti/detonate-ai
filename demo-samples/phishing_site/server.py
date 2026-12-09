"""Fake "QuickShip Courier" SMS scam flow, for demos and tests only.

QuickShip Courier is a made-up brand. The server listens on 127.0.0.1 only,
and the form it serves stores and logs nothing.

    A  GET  /s/qs4821  -> 302 to /track?id=QS4821
    B  GET  /track     -> "locating parcel" page, JS redirect to /verify
    C  GET  /verify    -> fake fee + OTP form
       POST /verify    -> "done" page (submitted data is thrown away)

Run:  python phishing_site/server.py   (then open http://127.0.0.1:8090/s/qs4821)
"""

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

# Local only by default. docker-compose sets DEMO_HOST=0.0.0.0 so the sandbox
# container can reach it on the private Docker network.
HOST = os.environ.get("DEMO_HOST", "127.0.0.1")
PORT = 8090
PAGES = Path(__file__).parent / "pages"

SHORT_LINK = "/s/qs4821"
ROUTES = {
    "/track": "track.html",
    "/verify": "verify.html",
}


class DemoHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == SHORT_LINK:
            self.send_response(302)
            self.send_header("Location", "/track?id=QS4821")
            self.end_headers()
        elif path in ROUTES:
            self._send_page(ROUTES[path])
        else:
            self.send_error(404)

    def do_POST(self):
        if urlsplit(self.path).path != "/verify":
            self.send_error(404)
            return
        # Read the body so the connection stays clean, then throw it away.
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        self._send_page("done.html")

    def _send_page(self, name):
        body = (PAGES / name).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass  # log nothing


def make_server(port=PORT):
    """Create the server on 127.0.0.1. Port 0 picks a free port (used by tests)."""
    return ThreadingHTTPServer((HOST, port), DemoHandler)


if __name__ == "__main__":
    server = make_server()
    print(f"QuickShip demo running: http://{HOST}:{PORT}{SHORT_LINK}")
    server.serve_forever()
