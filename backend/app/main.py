"""FastAPI entry point."""

from fastapi import FastAPI

from app.api import chat, documents
from app.config import get_settings

settings = get_settings()

app = FastAPI(title=settings.app_name)
app.include_router(documents.router)
app.include_router(chat.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check used by Docker, monitoring and tests."""
    return {"status": "ok", "environment": settings.environment}
