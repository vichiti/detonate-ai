"""Shared test setup: a fresh in-memory store, no limits and no demo cache unless a test turns them on."""

import pytest

from app.store import MemoryStore


@pytest.fixture(autouse=True)
def quiet_guard(monkeypatch):
    fresh = MemoryStore()
    for module in ("app.store", "app.demo_cache", "app.guard"):
        monkeypatch.setattr(f"{module}.store", fresh)
    monkeypatch.setenv("RATE_PER_MINUTE", "100000")
    monkeypatch.setenv("DAILY_LIVE_CHECKS", "100000")
    monkeypatch.setenv("FLOOD_PER_MINUTE", "100000")
    monkeypatch.setenv("DEMO_CACHE", "0")
    monkeypatch.delenv("ACCESS_CODE", raising=False)
    return fresh
