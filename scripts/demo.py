#!/usr/bin/env python3
"""Run the full demo against the API, or record it for the frontend's offline demo mode.

    python3 scripts/demo.py run --times 3                 # the "Done when" check
    python3 scripts/demo.py run --api https://api.example --code ACCESS_CODE
    python3 scripts/demo.py record                        # writes frontend/public/demo/

Each sample goes through POST /check and its live events (Server-Sent Events), like the browser.
A run passes when every sample gets one of its expected levels (server/app/demo_samples.toml).
Python standard library only.
"""

import argparse
import hashlib
import json
import sys
import time
import tomllib
import urllib.request
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SAMPLES = tomllib.loads((REPO / "server/app/demo_samples.toml").read_text())["sample"]
RECORDINGS = REPO / "frontend/public/demo"
TIMEOUT_SECONDS = 120


def sample_input(sample):
    """(raw bytes the browser would send, multipart field)."""
    raw = (REPO / sample["path"]).read_bytes()
    if sample["kind"] == "text":
        text = raw.decode().replace("\r\n", "\n").strip()
        return text.encode(), ("text", None, text.encode())
    return raw, ("file", Path(sample["path"]).name, raw)


def multipart(field):
    name, filename, data = field
    boundary = uuid.uuid4().hex
    head = f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
    if filename:
        head += f'; filename="{filename}"\r\nContent-Type: application/pdf'
    body = head.encode() + b"\r\n\r\n" + data + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def request(api, path, code, data=None, content_type=None):
    headers = {"Accept": "application/json"}
    if code:
        headers["X-Access-Code"] = code
    if content_type:
        headers["Content-Type"] = content_type
    return urllib.request.urlopen(urllib.request.Request(api + path, data=data, headers=headers),
                                  timeout=TIMEOUT_SECONDS)


def check(api, code, sample):
    """Start a check and follow its events. Returns [(event, data)]."""
    body, content_type = multipart(sample_input(sample)[1])
    with request(api, "/check", code, body, content_type) as response:
        job = json.load(response)
    events, name = [], None
    with request(api, job["events"], code) as stream:
        for line in stream:
            line = line.decode().rstrip("\n")
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                events.append((name, json.loads(line[6:])))
    return events


def run(api, code, times):
    failures = 0
    print(f"{'round':<6}{'sample':<26}{'level':<9}{'seconds':>8}  result")
    for round_number in range(1, times + 1):
        for sample in SAMPLES:
            started = time.monotonic()
            try:
                events = check(api, code, sample)
                name, data = events[-1]
                level = data.get("level", name)
                ok = name == "verdict" and level in sample["expected"]
                note = "cached" if data.get("cached") else "live"
            except Exception as error:  # network, HTTP error, timeout: all count as a failure
                level, ok, note = "-", False, f"{type(error).__name__}: {error}"
            failures += not ok
            print(f"{round_number:<6}{sample['name']:<26}{level:<9}{time.monotonic() - started:>8.1f}  "
                  f"{'ok' if ok else 'FAIL'} ({note})", flush=True)
    print(f"\n{times} round(s), {times * len(SAMPLES)} checks, {failures} failed")
    return failures


def record(api, code):
    """Save one good run of each sample for the frontend's offline demo mode."""
    RECORDINGS.mkdir(parents=True, exist_ok=True)
    manifest = []
    for sample in SAMPLES:
        events = check(api, code, sample)
        name, data = events[-1]
        if name != "verdict" or data.get("level") not in sample["expected"]:
            sys.exit(f"{sample['name']}: got {data.get('level', name)}, expected {sample['expected']}; not recorded")
        data.pop("id", None)
        data.pop("cached", None)
        (RECORDINGS / f"{sample['name']}.json").write_text(json.dumps(events, ensure_ascii=False) + "\n")
        raw = sample_input(sample)[0]
        manifest.append({"name": sample["name"], "kind": sample["kind"],
                         "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)})
        print(f"recorded {sample['name']}: {data['level']}, {len(events)} events")
    (RECORDINGS / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=["run", "record"])
    parser.add_argument("--api", default="http://localhost:8001", help="API address (default: local Docker)")
    parser.add_argument("--code", default="", help="access code, if the API has one")
    parser.add_argument("--times", type=int, default=1, help="rounds for run (default 1)")
    args = parser.parse_args()
    api = args.api.rstrip("/")
    if args.action == "record":
        record(api, args.code)
    else:
        sys.exit(1 if run(api, args.code, args.times) else 0)


if __name__ == "__main__":
    main()
