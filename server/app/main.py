"""Detonate AI API server."""

from urllib.parse import urlsplit

import httpx2
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field, field_validator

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
async def detonate(body: DetonateRequest, client: httpx2.AsyncClient = Depends(sandbox_client)):
    """Open the link in the sandbox browser and return what it did.

    The sandbox decides which addresses are reachable; callers can't change that.
    """
    try:
        response = await client.post("/detonate", json={"url": body.url})
    except httpx2.TimeoutException:
        raise HTTPException(504, "sandbox did not answer in time")
    except httpx2.HTTPError:
        raise HTTPException(502, "sandbox is unavailable")

    if response.status_code == 200:
        report = response.json()
        report["verdict"] = check_link(report).to_dict()  # rules.py has the final say
        return report
    if response.status_code == 400:
        raise HTTPException(422, response.json().get("error", "invalid url"))
    if response.status_code in (503, 504):
        raise HTTPException(response.status_code, response.json().get("error", "sandbox busy"))
    raise HTTPException(502, "sandbox run failed")
