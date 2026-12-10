"""A tiny key-value store for the demo cache and the rate limits: Redis, or memory without REDIS_URL.

Every method fails open: if Redis is down, get returns None and incr returns 0, with a warning.
The demo must not die because the cache is unavailable.
"""

import logging
import os
import time

import redis.asyncio as redis

log = logging.getLogger("detonate.store")


class MemoryStore:
    """Used by tests and plain local runs (no Redis)."""

    def __init__(self):
        self.items = {}  # key -> (value, expires_at)

    def alive(self, key):
        item = self.items.get(key)
        if item and item[1] < time.monotonic():
            del self.items[key]
            return None
        return item

    async def get(self, key):
        item = self.alive(key)
        return item[0] if item else None

    async def set(self, key, value, ttl):
        self.items[key] = (value, time.monotonic() + ttl)

    async def incr(self, key, ttl):
        item = self.alive(key)
        count = (int(item[0]) if item else 0) + 1
        self.items[key] = (str(count), item[1] if item else time.monotonic() + ttl)
        return count


class RedisStore:
    def __init__(self, url):
        self.redis = redis.from_url(url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)

    async def get(self, key):
        try:
            return await self.redis.get(key)
        except redis.RedisError as error:
            log.warning("store unavailable, treating as empty: %s", error)
            return None

    async def set(self, key, value, ttl):
        try:
            await self.redis.set(key, value, ex=ttl)
        except redis.RedisError as error:
            log.warning("store unavailable, not saved: %s", error)

    async def incr(self, key, ttl):
        try:
            async with self.redis.pipeline() as pipe:
                count, _ = await pipe.incr(key).expire(key, ttl, nx=True).execute()
            return count
        except redis.RedisError as error:
            log.warning("store unavailable, not counting: %s", error)
            return 0


def make_store():
    url = os.environ.get("REDIS_URL")
    return RedisStore(url) if url else MemoryStore()


store = make_store()
