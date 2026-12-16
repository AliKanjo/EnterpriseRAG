"""The whole application in one process: the API under /api and the built React app everywhere else.

    cd frontend && npm run build        # once, and after each frontend change
    cd backend && uvicorn app.web:app   # then open http://localhost:8000

`app.main:app` stays the plain API (used in development with the Vite dev server, and by the tests).
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.main import app as api
from app.main import lifespan as api_lifespan

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"

# The page may load only its own scripts and styles. Original documents are opened as blob: URLs,
# which inherit this policy, so blob: is allowed for frames and objects (Chrome shows PDFs as one).
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data: blob:; frame-src 'self' blob:; object-src 'self' blob:; "
    "base-uri 'self'; form-action 'self'; frame-ancestors {ancestors}"
)


def page_security_headers(frame_ancestors: str = "") -> dict[str, str]:
    """Headers for the web pages. No other site may show them in a frame, unless named in
    FRAME_ANCESTORS (a Hugging Face Space is shown inside a frame on huggingface.co)."""
    ancestors = " ".join(frame_ancestors.replace(",", " ").split())
    headers = {
        "Content-Security-Policy": CONTENT_SECURITY_POLICY.format(ancestors=ancestors or "'none'"),
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }
    if not ancestors:
        headers["X-Frame-Options"] = "DENY"  # for old browsers; it cannot name allowed sites
    return headers


def create_app(dist: Path = FRONTEND_DIST, frame_ancestors: str | None = None) -> FastAPI:
    if frame_ancestors is None:
        frame_ancestors = get_settings().frame_ancestors
    headers = page_security_headers(frame_ancestors)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        async with api_lifespan(api):  # a mounted app's own startup does not run by itself
            yield

    web = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    web.mount("/api", api)

    @web.middleware("http")
    async def page_headers(request: Request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith("/api"):
            for name, value in headers.items():
                response.headers.setdefault(name, value)
        return response

    index = dist / "index.html"
    if not index.exists():
        @web.get("/{path:path}", include_in_schema=False)
        def missing_build(path: str):
            raise HTTPException(503, "The web interface is not built. Run `npm run build` in frontend/.")
        return web

    web.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")
    root = dist.resolve()

    @web.get("/{path:path}", include_in_schema=False)
    def page(path: str):
        # Real files (favicon and so on) are served as they are; every other address is a page of
        # the React app, which reads the address itself.
        candidate = (root / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return web


app = create_app()
