"""FastAPI entrypoint. T01 replaces this skeleton with an app factory and settings."""

from fastapi import FastAPI

app = FastAPI(title="Assay API", version="0.1.0")


@app.get("/health", tags=["health"])
async def health() -> dict[str, str]:
    """Liveness probe: returns 200 while the process is up."""
    return {"status": "ok"}
