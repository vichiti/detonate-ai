"""Talks to the sandbox service (sandbox/service.py) over the internal Docker network."""

import os

import httpx2

SANDBOX_URL = os.environ.get("SANDBOX_URL", "http://sandbox:9000")
TIMEOUT_SECONDS = 40  # sandbox gives up at 30 s and kills runs at 35 s


async def sandbox_client():
    """FastAPI dependency: an HTTP client pointed at the sandbox. Tests replace it."""
    async with httpx2.AsyncClient(base_url=SANDBOX_URL, timeout=TIMEOUT_SECONDS) as client:
        yield client
