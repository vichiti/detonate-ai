"""Running checks and their progress events, kept in memory for a few minutes.

One server process keeps them; a Redis-backed store can replace this for several workers.
Events are kept from the start, so a subscriber who connects late still sees every step.
"""

import asyncio
import time
import uuid

KEEP_SECONDS = 600


class Job:
    def __init__(self):
        self.id = uuid.uuid4().hex
        self.created = time.monotonic()
        self.events = []          # (name, data), in order
        self.result = None
        self.done = False
        self.task = None          # keeps the background task alive
        self.changed = asyncio.Condition()

    async def publish(self, name, data):
        async with self.changed:
            self.events.append((name, data))
            self.changed.notify_all()

    async def finish(self, name, data):
        async with self.changed:
            self.result = data if name == "verdict" else None
            self.events.append((name, data))
            self.done = True
            self.changed.notify_all()

    async def follow(self):
        """Every event so far, then new ones as they happen, until the job is done."""
        seen = 0
        while True:
            async with self.changed:
                await self.changed.wait_for(lambda: len(self.events) > seen or self.done)
                new, done = self.events[seen:], self.done
            for event in new:
                yield event
            seen += len(new)
            if done and seen == len(self.events):
                return


class Jobs:
    def __init__(self):
        self.items = {}

    def create(self):
        now = time.monotonic()
        for job_id in [i for i, job in self.items.items() if job.done and now - job.created > KEEP_SECONDS]:
            del self.items[job_id]
        job = Job()
        self.items[job.id] = job
        return job

    def get(self, job_id):
        return self.items.get(job_id)


jobs = Jobs()
