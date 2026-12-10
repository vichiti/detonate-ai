"""Internal HTTP API for the sandbox. Only the server can reach it (Docker network).

    POST /detonate  {"url": "..."}  -> detonate.py JSON report
    POST /detonate?stream=1          -> one JSON line per hop as it happens, then
                                        {"event": "report", ...} or {"event": "error", ...}
    GET  /health                     -> {"status": "ok"}

Browser agent sessions (optional; the server relays Claude's browser tool calls):
    POST   /sessions {"url": "..."}        -> {"session": id, "page": ..., "browser_state": ...}
    POST   /sessions/<id>/actions {"calls"} -> {"results": [...]}, one per call
    GET    /sessions/<id>/report            -> {"report": {...}} (hops, forms, blocked downloads)
    DELETE /sessions/<id>

Each request or session runs in a fresh process with a fresh browser,
killed hard if it outlives KILL_AFTER_SECONDS.
"""

import json
import os
import subprocess
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from netguard import check_input_url, parse_allowlist

PORT = int(os.environ.get("SANDBOX_PORT", "9000"))
KILL_AFTER_SECONDS = 35
MAX_PARALLEL = 2
DETONATE = Path(__file__).parent / "detonate.py"
BROWSE = Path(__file__).parent / "browse.py"

# Private addresses the browser may still reach. Set by config only, never by callers.
ALLOW_PRIVATE = [e for e in os.environ.get("SANDBOX_ALLOW_PRIVATE", "").split(",") if e.strip()]
parse_allowlist(ALLOW_PRIVATE)  # fail at startup if the config is malformed

slots = threading.BoundedSemaphore(MAX_PARALLEL)


def detonate_command(url, *extra, script=DETONATE):
    command = [sys.executable, str(script), url, *extra]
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


class BrowseSession:
    """One browse.py process: the browser stays open between Claude's turns, until the time limit."""

    def __init__(self, url):
        self.process = subprocess.Popen(detonate_command(url, script=BROWSE), stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.lock = threading.Lock()
        self.closing, self.closed = threading.Lock(), False
        self.killer = threading.Timer(KILL_AFTER_SECONDS, self.close)
        self.killer.start()

    def ask(self, command=None):
        """Send one command (or none, for the first message) and return browse.py's answer."""
        with self.lock:
            if self.process.poll() is not None:
                return {"error": "session ended (time limit)"}
            try:
                if command is not None:
                    self.process.stdin.write(json.dumps(command) + "\n")
                    self.process.stdin.flush()
                line = self.process.stdout.readline()
            except (BrokenPipeError, ValueError):
                line = ""
            return json.loads(line) if line else {"error": "session ended (time limit)"}

    def close(self):
        """Stop the browser and free the slot. Safe to call twice (time limit, then DELETE)."""
        with self.closing:
            if self.closed:
                return
            self.closed = True
        self.killer.cancel()
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        slots.release()


sessions = {}


def open_session(url):
    """Returns (http_status, body)."""
    session = BrowseSession(url)
    first = session.ask()
    if "opened" not in first:
        session.close()
        return 502, {"error": first.get("error", "sandbox run failed")}
    session_id = uuid.uuid4().hex
    sessions[session_id] = session
    return 200, {"session": session_id, **first["opened"]}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parts = self.path.strip("/").split("/")
        if self.path == "/health":
            self.send_json(200, {"status": "ok"})
        elif len(parts) == 3 and parts[0] == "sessions" and parts[2] == "report":
            self.session_answer(parts[1], {"report": True})
        else:
            self.send_json(404, {"error": "not found"})

    def do_DELETE(self):
        parts = self.path.strip("/").split("/")
        session = sessions.pop(parts[1], None) if len(parts) == 2 and parts[0] == "sessions" else None
        if session is None:
            self.send_json(404, {"error": "no such session"})
            return
        session.close()
        self.send_json(200, {"closed": True})

    def session_answer(self, session_id, command):
        session = sessions.get(session_id)
        if session is None:
            self.send_json(404, {"error": "no such session"})
            return
        answer = session.ask(command)
        self.send_json(410 if "error" in answer else 200, answer)

    def read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(body, dict):
            raise ValueError("body must be a JSON object")
        return body

    def do_POST(self):
        path, _, query = self.path.partition("?")
        parts = path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "sessions" and parts[2] == "actions":
            try:
                calls = self.read_body().get("calls")
            except ValueError:
                calls = None
            if not isinstance(calls, list):
                self.send_json(400, {"error": "body must be JSON like {\"calls\": [...]}"})
                return
            self.session_answer(parts[1], {"calls": calls})
            return
        if path not in ("/detonate", "/sessions"):
            self.send_json(404, {"error": "not found"})
            return
        try:
            url = self.read_body().get("url")
        except ValueError:
            self.send_json(400, {"error": "body must be JSON like {\"url\": \"...\"}"})
            return
        problem = check_input_url(url)
        if problem:
            self.send_json(400, {"error": problem})
            return
        if not slots.acquire(blocking=False):
            self.send_json(503, {"error": "sandbox is busy, try again"})
            return
        if path == "/sessions":  # the slot is released when the session closes
            self.send_json(*open_session(url))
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
