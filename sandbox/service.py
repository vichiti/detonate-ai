"""Internal HTTP API for the sandbox. Only the server can reach it (Docker network).

    POST /detonate  {"url": "..."}  -> detonate.py JSON report
    POST /detonate?stream=1          -> one JSON line per hop as it happens, then
                                        {"event": "report", ...} or {"event": "error", ...}
    GET  /health                     -> {"status": "ok"}

Each request runs detonate.py in a fresh process with a fresh browser,
killed hard if it outlives KILL_AFTER_SECONDS.
"""

import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from netguard import check_input_url, parse_allowlist

PORT = int(os.environ.get("SANDBOX_PORT", "9000"))
KILL_AFTER_SECONDS = 35
MAX_PARALLEL = 2
DETONATE = Path(__file__).parent / "detonate.py"

# Private addresses the browser may still reach. Set by config only, never by callers.
ALLOW_PRIVATE = [e for e in os.environ.get("SANDBOX_ALLOW_PRIVATE", "").split(",") if e.strip()]
parse_allowlist(ALLOW_PRIVATE)  # fail at startup if the config is malformed

slots = threading.BoundedSemaphore(MAX_PARALLEL)


def detonate_command(url, *extra):
    command = [sys.executable, str(DETONATE), url, *extra]
    for entry in ALLOW_PRIVATE:
        command += ["--allow-private", entry]
    return command


def run_detonation(url):
    """Returns (http_status, body_dict)."""
    command = detonate_command(url)
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=KILL_AFTER_SECONDS)
    except subprocess.TimeoutExpired:
        return 504, {"error": "sandbox run was killed after the time limit"}
    if done.returncode != 0:
        return 502, {"error": "sandbox run failed"}
    return 200, json.loads(done.stdout)


def stream_detonation(url, write_line):
    """Pass detonate.py's live JSON lines on as they come; always end with a report or error line."""
    process = subprocess.Popen(detonate_command(url, "--events"), stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True)
    killer = threading.Timer(KILL_AFTER_SECONDS, process.kill)
    killer.start()
    last = None
    try:
        for line in process.stdout:
            last = json.loads(line)
            write_line(last)
        process.wait()
    finally:
        killer.cancel()
        if process.poll() is None:  # the caller went away: stop the browser too
            process.kill()
    if process.returncode != 0 or not last or last.get("event") != "report":
        killed = process.returncode is not None and process.returncode < 0
        write_line({"event": "error", "error": "sandbox run was killed after the time limit"
                    if killed else "sandbox run failed"})


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self.send_json(200, {"status": "ok"})
        else:
            self.send_json(404, {"error": "not found"})

    def do_POST(self):
        path, _, query = self.path.partition("?")
        if path != "/detonate":
            self.send_json(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            url = json.loads(self.rfile.read(length) or b"{}").get("url")
        except (ValueError, AttributeError):
            self.send_json(400, {"error": "body must be JSON like {\"url\": \"...\"}"})
            return
        problem = check_input_url(url)
        if problem:
            self.send_json(400, {"error": problem})
            return
        if not slots.acquire(blocking=False):
            self.send_json(503, {"error": "sandbox is busy, try again"})
            return
        try:
            if query == "stream=1":
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.end_headers()  # HTTP/1.0: the body ends when we close the connection
                stream_detonation(url, self.write_line)
            else:
                status, body = run_detonation(url)
                self.send_json(status, body)
        finally:
            slots.release()

    def write_line(self, item):
        self.wfile.write(json.dumps(item).encode() + b"\n")
        self.wfile.flush()

    def send_json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):
        pass  # don't log URLs people check


if __name__ == "__main__":
    print(f"sandbox listening on :{PORT}, private allowlist: {ALLOW_PRIVATE or 'none'}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
