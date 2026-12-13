"""FastAPI entry point."""

from fastapi import FastAPI

from app.api import documents
from app.config import get_settings

settings = get_settings()

app = FastAPI(title=settings.app_name)
app.include_router(documents.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check used by Docker, monitoring and tests."""
    return {"status": "ok", "environment": settings.environment}
