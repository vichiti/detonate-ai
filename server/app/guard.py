"""Who may use the API, and how often. Plain Python, no framework.

- Access code: if ACCESS_CODE is set, every POST and /mcp needs the header X-Access-Code.
  Reading a check's result or events stays open: EventSource can't send headers, and job ids
  are random 128-bit values that only the person who started the check knows.
- Rate limits, so nobody can run up our Claude bill: RATE_PER_MINUTE live checks a minute per
  visitor and DAILY_LIVE_CHECKS live checks a day in total. Cached demo samples cost nothing and
  don't count (a presenter may run all five twice in a minute); every request still counts
  towards FLOOD_PER_MINUTE.
  Visitors are counted by a salted hash of their IP, kept for one minute; the IP itself is never stored.
"""

import hashlib
import hmac
import os
import secrets
import time

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from app.store import store

SALT = secrets.token_bytes(16)  # new on each start, so the hashes can't be linked over time


def setting(name, default):
    return int(os.environ.get(name) or default)


def access_code():
    return os.environ.get("ACCESS_CODE", "").strip()


def needs_code(request):
    return request.method == "POST" or request.url.path.startswith("/mcp")


def code_ok(given):
    expected = access_code()
    return not expected or hmac.compare_digest((given or "").encode(), expected.encode())


async def access_middleware(request: Request, call_next):
    if request.method != "OPTIONS" and needs_code(request) and not code_ok(request.headers.get("x-access-code")):
        return JSONResponse({"detail": "access code needed"}, status_code=401)
    return await call_next(request)


def visitor(request):
    ip = request.client.host if request.client else "unknown"
    return hashlib.sha256(SALT + ip.encode()).hexdigest()[:16]


async def per_minute(request, kind, limit):
    minute = int(time.time() // 60)
    if await store.incr(f"{kind}:{visitor(request)}:{minute}", 120) > limit:
        raise HTTPException(429, "Too many checks. Please wait a minute.", headers={"Retry-After": "60"})


async def flood_guard(request: Request):
    """FastAPI dependency for every endpoint that starts a check, cached or not."""
    await per_minute(request, "any", setting("FLOOD_PER_MINUTE", 60))


async def count_live_check(request: Request):
    """Before a check that will use Claude or the sandbox (not a cached demo sample)."""
    await per_minute(request, "live", setting("RATE_PER_MINUTE", 10))
    day = time.strftime("%Y-%m-%d", time.gmtime())
    if await store.incr(f"live:{day}", 2 * 24 * 3600) > setting("DAILY_LIVE_CHECKS", 200):
        raise HTTPException(429, "The daily limit of checks is reached. Please try again tomorrow.",
                            headers={"Retry-After": "3600"})


def cors_origins():
    return [o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
