import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agent.graph import warm_model
from app.migrate import upgrade_db
from app import errors
from app.api import conversations, datasets, files, health
from app.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)

settings = get_settings()
settings.data_path.mkdir(parents=True, exist_ok=True)


class StripApiPrefix:
    """The UI calls the API under /api/... (the same paths the Vite dev proxy uses).
    Strip the prefix so the routers keep their plain paths, and mark the request as an
    API call so an unknown /api path gets a JSON 404 instead of the web page."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope["path"]
            if path == "/api" or path.startswith("/api/"):
                scope = dict(scope)
                scope["path"] = path[4:] or "/"
                scope["raw_path"] = scope["path"].encode()
                scope["ka_api"] = True
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Bring the database schema up to date before serving anything (new tables and columns
    # after an update). If this fails the server doesn't start, rather than run on a schema
    # that doesn't match the code.
    try:
        upgrade_db()
    except Exception:
        log.exception("The database schema couldn't be updated")
        raise
    # Load the default model in the background, so the first chat message doesn't wait
    # 20+ s for it. The server is usable right away; a message sent meanwhile just waits.
    if settings.ollama_warmup:
        threading.Thread(target=warm_model, args=(settings.ollama_model,), daemon=True).start()
    yield


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(StripApiPrefix)

errors.install(app)
app.include_router(health.router)
app.include_router(datasets.router)
app.include_router(files.router)
app.include_router(conversations.router)


def _mount_frontend(app: FastAPI) -> None:
    """Serve the built React app, with every non-file path falling back to index.html
    (client-side routes such as /chat/<id> and /drive/<id>). Registered last, so API
    routes and /docs always win."""
    dist = settings.frontend_path.resolve()
    index = dist / "index.html"
    if not settings.serve_frontend:
        return
    if not index.is_file():
        log.info("Frontend not served: %s not found (run `npm run build` in frontend/)", index)
        return

    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str, request: Request) -> FileResponse:
        if request.scope.get("ka_api"):
            raise HTTPException(404, "Not Found")
        if full_path:
            candidate = (dist / full_path).resolve()
            if candidate.is_file() and candidate.is_relative_to(dist):
                return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    log.info("Serving frontend from %s", dist)


_mount_frontend(app)
