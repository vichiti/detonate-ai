"""Detonate AI API server."""

import asyncio
import json
from contextlib import AsyncExitStack, asynccontextmanager
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx2
from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator

from app.agents.bill import MAX_BYTES, UnsupportedFile, check_bill_file, claude_client
from app.agents.contract import UnsupportedContract, scan_contract
from app import demo_cache, guard
from app.checks.domain import DomainChecker, domain_checker
from app.jobs import jobs
from app.mcp_server import McpEndpoint, http_app, mcp
from app.orchestrator import FILE_TYPES, run_check
from app.agents.link import SandboxProblem, check_link_url
from app.sandbox_client import sandbox_client

@asynccontextmanager
async def lifespan(app):
    """The MCP server at /mcp needs its session manager running for the life of the API.

    A session manager runs only once, so each start (tests start the app many times) gets a fresh one.
    """
    mcp_endpoint.app = http_app()
    async with mcp.session_manager.run():
        yield


mcp_endpoint = McpEndpoint()
app = FastAPI(title="Detonate AI", lifespan=lifespan)
app.middleware("http")(guard.access_middleware)
if guard.cors_origins():  # the frontend on Cloudflare Pages calls the API on another host
    app.add_middleware(CORSMiddleware, allow_origins=guard.cors_origins(), allow_methods=["GET", "POST"],
                       allow_headers=["Content-Type", "X-Access-Code"], max_age=600)
STARTS_A_CHECK = [Depends(guard.flood_guard)]
LIVE_CHECK = [Depends(guard.flood_guard), Depends(guard.count_live_check)]


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check: returns ok when the server is up."""
    return {"status": "ok"}


class DetonateRequest(BaseModel):
    url: str = Field(max_length=2048)

    @field_validator("url")
    @classmethod
    def must_be_web_link(cls, url: str) -> str:
        parts = urlsplit(url)
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
            raise ValueError("only http and https links can be checked")
        return url


@app.post("/detonate", dependencies=LIVE_CHECK)
async def detonate(
    body: DetonateRequest,
    client: httpx2.AsyncClient = Depends(sandbox_client),
    checker: DomainChecker = Depends(domain_checker),
):
    """Open the link in the sandbox browser, check its domains, and give a verdict.

    The sandbox decides which addresses are reachable; callers can't change that.
    """
    try:
        return await check_link_url(body.url, client, checker)
    except SandboxProblem as problem:
        raise HTTPException(problem.status, str(problem))


@app.post("/check-bill", dependencies=LIVE_CHECK)
async def check_bill_upload(file: UploadFile, client=Depends(claude_client)):
    """Upload a bill (PDF, PNG or JPEG) before paying it."""
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 10 MB")
    try:
        return await check_bill_file(data, file.content_type, client)
    except UnsupportedFile as exc:
        raise HTTPException(422, str(exc))


@app.post("/scan-contract", dependencies=LIVE_CHECK)
async def scan_contract_upload(file: UploadFile, client=Depends(claude_client)):
    """Upload an agreement (PDF) before signing it. Returns trap clauses with their page boxes."""
    if file.content_type != "application/pdf":
        raise HTTPException(422, "Upload the agreement as a PDF")
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 10 MB")
    try:
        return await scan_contract(data, client)
    except UnsupportedContract as exc:
        raise HTTPException(422, str(exc))


# ---------------------------------------------------------------- one entry point for everything

MAX_TEXT = 5000


@asynccontextmanager
async def job_tools():
    """Fresh clients for one background check (the request that started it may be long gone).

    Uses the same dependencies as the endpoints above, so tests can swap them the same way.
    """
    async with AsyncExitStack() as stack:
        def open_dependency(dependency):
            provider = app.dependency_overrides.get(dependency, dependency)
            return stack.enter_async_context(asynccontextmanager(provider)())
        yield SimpleNamespace(sandbox=await open_dependency(sandbox_client),
                              checker=await open_dependency(domain_checker),
                              claude=await open_dependency(claude_client))


async def run_job(job, sample=None, **inputs):
    try:
        async with job_tools() as tools:
            verdict = await run_check(tools, job.publish, **inputs)
        await job.finish("verdict", {"id": job.id, **verdict})
        if sample:  # one of the demo samples: keep this run for next time (if it's a good one)
            await demo_cache.remember(sample, job.events)
    except Exception:  # never leave a subscriber waiting forever
        await job.finish("error", {"id": job.id, "error": "the check failed, please try again"})
        raise


@app.post("/check", status_code=202, dependencies=STARTS_A_CHECK)
async def check(request: Request, text: str | None = Form(None, max_length=MAX_TEXT),
                file: UploadFile | None = None, wait: bool = False):
    """Paste a message or link (text), or upload a bill or agreement (file). One verdict for all of it.

    Returns at once with the job id and where to follow its progress (Server-Sent Events).
    With ?wait=true it returns the final verdict instead.
    """
    if (text is None or not text.strip()) == (file is None):
        raise HTTPException(422, "Send either text or a file")
    if file is not None:
        if file.content_type not in FILE_TYPES:
            raise HTTPException(422, "Upload a PDF, PNG or JPEG")
        data = await file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "File is larger than 10 MB")
        inputs = {"data": data, "content_type": file.content_type}
    else:
        inputs = {"text": text}

    sample = demo_cache.sample_for(**inputs)
    recording = await demo_cache.recorded(sample) if sample else None
    if recording is None:
        await guard.count_live_check(request)
    job = jobs.create()
    job.task = asyncio.create_task(demo_cache.replay(job, recording) if recording
                                   else run_job(job, sample=sample, **inputs))
    if wait:
        await asyncio.wait([job.task])
        name, data = job.events[-1]
        return JSONResponse(data, status_code=200 if name == "verdict" else 500)
    return {"id": job.id, "events": f"/check/{job.id}/events", "result": f"/check/{job.id}"}


def find_job(job_id):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "No such check (they are kept for 10 minutes)")
    return job


@app.get("/check/{job_id}")
async def check_result(job_id: str):
    job = find_job(job_id)
    return {"id": job.id, "status": "done" if job.done else "running", "verdict": job.result}


@app.get("/check/{job_id}/events")
async def check_events(job_id: str):
    """Live progress as Server-Sent Events: step, hop, then verdict (or error). Replays from the start."""
    job = find_job(job_id)

    async def stream():
        number = 0
        async for name, data in job.follow():
            number += 1
            yield f"id: {number}\nevent: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------- MCP: the same checks for Claude

# Mounted last, so every route above wins. Serves POST/GET /mcp for local clients only.
app.mount("/", mcp_endpoint)
