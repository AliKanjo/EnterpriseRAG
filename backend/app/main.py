"""FastAPI entry point."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin, auth, chat, documents, users
from app.config import get_settings
from app.security.tokens import _secret

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    _secret()  # fail at startup, not at first login, if JWT_SECRET is missing outside development
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cache-Control", "no-store")
    return response


for module in (auth, users, documents, chat, admin):
    app.include_router(module.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check used by Docker, monitoring and tests."""
    return {"status": "ok", "environment": settings.environment}
