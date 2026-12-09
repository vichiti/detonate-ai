"""The Claude API client shared by the agents (a FastAPI dependency)."""

import anthropic

from app.checks.domain import api_key


async def claude_client():
    """None when no key is configured: the agents then fall back to the Python rules alone."""
    key = api_key("ANTHROPIC_API_KEY")
    if key is None:
        yield None
        return
    async with anthropic.AsyncAnthropic(api_key=key, timeout=120.0) as client:
        yield client
