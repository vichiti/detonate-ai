"""Detonate AI API server."""

from urllib.parse import urlsplit

import httpx2
from fastapi import Depends, FastAPI, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator

from app.agents.bill import MAX_BYTES, UnsupportedFile, check_bill_file, claude_client
from app.agents.contract import UnsupportedContract, scan_contract
from app.checks.domain import DomainChecker, domain_checker
from app.guardian.rules import check_link
from app.sandbox_client import sandbox_client

app = FastAPI(title="Detonate AI")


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


@app.post("/detonate")
async def detonate(
    body: DetonateRequest,
    client: httpx2.AsyncClient = Depends(sandbox_client),
    checker: DomainChecker = Depends(domain_checker),
):
    """Open the link in the sandbox browser, check its domains, and give a verdict.

    The sandbox decides which addresses are reachable; callers can't change that.
    """
    first_host = checker.start(body.url)  # domain checks run while the sandbox works
    try:
        try:
            response = await client.post("/detonate", json={"url": body.url})
        except httpx2.TimeoutException:
            raise HTTPException(504, "sandbox did not answer in time")
        except httpx2.HTTPError:
            raise HTTPException(502, "sandbox is unavailable")

        if response.status_code == 200:
            report = response.json()
            report["domain_checks"] = await checker.finish(body.url, report, first_host)
            report["verdict"] = check_link(report).to_dict()  # rules.py has the final say
            return report
        if response.status_code == 400:
            raise HTTPException(422, response.json().get("error", "invalid url"))
        if response.status_code in (503, 504):
            raise HTTPException(response.status_code, response.json().get("error", "sandbox busy"))
        raise HTTPException(502, "sandbox run failed")
    finally:
        first_host.cancel()  # no-op if it already finished


@app.post("/check-bill")
async def check_bill_upload(file: UploadFile, client=Depends(claude_client)):
    """Upload a bill (PDF, PNG or JPEG) before paying it."""
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 10 MB")
    try:
        return await check_bill_file(data, file.content_type, client)
    except UnsupportedFile as exc:
        raise HTTPException(422, str(exc))


@app.post("/scan-contract")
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
