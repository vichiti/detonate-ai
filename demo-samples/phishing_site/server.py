"""Fake "QuickShip Courier" SMS scam flow, for demos and tests only.

QuickShip Courier is a made-up brand. The server listens on 127.0.0.1 only,
and the form it serves stores and logs nothing.

    A  GET  /s/qs4821  -> 302 to /track?id=QS4821
    B  GET  /track     -> "locating parcel" page, JS redirect to /verify
    C  GET  /verify    -> fake fee + OTP form
       POST /verify    -> 303 to /confirm (submitted data is thrown away)
    D  GET  /confirm   -> the hidden step: asks for the UPI PIN, offers a fake "helper" app
       POST /confirm   -> "done" page
       GET  /app/quickship-helper.apk -> a few harmless bytes sent as an app download

Plain Playwright stops at C: it never types or clicks. Only something that fills in the form
(the optional Claude browser agent, with fake canary data) reaches D.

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
    "/confirm": "confirm.html",
}
APP = "/app/quickship-helper.apk"


class DemoHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == SHORT_LINK:
            self.send_response(302)
            self.send_header("Location", "/track?id=QS4821")
            self.end_headers()
        elif path in ROUTES:
            self._send_page(ROUTES[path])
        elif path == APP:  # not a real app: the sandbox blocks the download anyway
            body = b"demo file, not an app"
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.android.package-archive")
            self.send_header("Content-Disposition", 'attachment; filename="quickship-helper.apk"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/verify", "/confirm"):
            self.send_error(404)
            return
        # Read the body so the connection stays clean, then throw it away.
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        if path == "/verify":
            self.send_response(303)
            self.send_header("Location", "/confirm?id=QS4821")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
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
