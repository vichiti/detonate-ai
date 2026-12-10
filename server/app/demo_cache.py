"""Cache for the 5 demo samples, so the demo is fast and doesn't depend on a live run each time.

Only inputs listed in demo_samples.toml (by sha256) are ever cached; anything a real user sends
is never stored. A run is stored only if its level is one the sample is expected to get, so a
degraded run (sandbox down, Claude unavailable) can never replace a good recording.
A cached run is replayed event by event, so the live screen still shows each helper working.
"""

import asyncio
import hashlib
import json
import os
import tomllib
from pathlib import Path

from app.agents.browse import enabled as browser_agent_enabled
from app.store import store

SAMPLES = tomllib.loads((Path(__file__).parent / "demo_samples.toml").read_text())["sample"]
BY_HASH = {sample["sha256"]: sample for sample in SAMPLES}
KEEP_SECONDS = 7 * 24 * 3600
GAP_SECONDS = 0.25      # between replayed events
MAX_REPLAY_SECONDS = 4  # however many events there are


def normalise(text):
    return text.replace("\r\n", "\n").strip()


def fingerprint(text=None, data=None):
    raw = normalise(text).encode() if text is not None else data
    return hashlib.sha256(raw).hexdigest()


def enabled():
    return os.environ.get("DEMO_CACHE", "1").strip() != "0"


def sample_for(text=None, data=None, **_):
    """The demo sample this input is, or None (then nothing about it is ever stored)."""
    if not enabled():
        return None
    return BY_HASH.get(fingerprint(text, data))


def key(sample):
    return f"demo:v1:{sample['sha256']}:{int(browser_agent_enabled())}"


async def recorded(sample):
    raw = await store.get(key(sample))
    return json.loads(raw) if raw else None


# Signs that part of the check didn't run (sandbox or Claude unavailable): such runs are never kept.
DEGRADED = ('"error: ', "no ANTHROPIC_API_KEY", "link.not_checked_fully", "doc.not_fully_checked")


def good_run(sample, events):
    name, data = events[-1]
    text = json.dumps(events, ensure_ascii=False)
    return name == "verdict" and data.get("level") in sample["expected"] and not any(s in text for s in DEGRADED)


async def remember(sample, events):
    """Store a finished run, but only a complete one with a verdict the sample is expected to get."""
    if not good_run(sample, events):
        return False
    await store.set(key(sample), json.dumps(events, ensure_ascii=False), KEEP_SECONDS)
    return True


async def replay(job, events):
    """Publish a recorded run as if it were happening now (with this job's id)."""
    gap = min(GAP_SECONDS, MAX_REPLAY_SECONDS / max(len(events), 1))
    for name, data in events[:-1]:
        await job.publish(name, data)
        await asyncio.sleep(gap)
    name, data = events[-1]
    await job.finish(name, {**data, "id": job.id, "cached": True})
