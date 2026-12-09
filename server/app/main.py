"""Detonate AI API server."""

from fastapi import FastAPI

app = FastAPI(title="Detonate AI")


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check: returns ok when the server is up."""
    return {"status": "ok"}
