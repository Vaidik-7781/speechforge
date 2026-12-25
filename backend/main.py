"""SpeechForge API: who said what, and when."""

from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

import config
from db import Recording, SessionLocal, User, init_db, now
from routes import auth, library, recordings, system, voices
from search import index
from utils.errors import SpeechForgeError
from utils.logger import get_logger
from worker import remove_files, worker

logger = get_logger("api")


def purge_expired() -> None:
    """Delete recordings that are older than their owner chose to keep them."""
    with SessionLocal() as db:
        for user in db.query(User):
            days = (user.settings or {}).get("keep_days") or 0
            if days:
                old = db.query(Recording).filter(Recording.user_id == user.id, Recording.created_at < now() - timedelta(days=days),
                                                 Recording.status.in_(["done", "failed"])).all()
                ids = [r.id for r in old]
                for r in old:
                    db.delete(r)
                db.commit()
                for i in ids:
                    index.refresh(i)
                    remove_files(i)
                if ids:
                    logger.info(f"Removed {len(ids)} recording(s) past their retention period")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    worker.start()
    threading.Thread(target=index.warm, daemon=True).start()
    stop = threading.Event()

    def janitor():
        while True:
            try:
                purge_expired()
            except Exception:
                logger.exception("Retention clean-up failed")
            if stop.wait(3600):
                return
    threading.Thread(target=janitor, daemon=True).start()
    logger.info("SpeechForge is ready")
    yield
    stop.set()
    worker.stop()


app = FastAPI(title="SpeechForge", version="2.1.0", lifespan=lifespan, docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json",
              description="Speech recognition, speaker diarization and word timestamps, running entirely on your own machine.")


class SelectiveGZip(GZipMiddleware):
    """Compress JSON and scripts. Audio is already compressed and must keep its byte ranges."""

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].endswith("/audio"):
            return await self.app(scope, receive, send)
        return await super().__call__(scope, receive, send)


app.add_middleware(SelectiveGZip, minimum_size=1500)


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.exception_handler(SpeechForgeError)
async def known_error(_: Request, exc: SpeechForgeError):
    return JSONResponse({"detail": str(exc)}, 422)


@app.exception_handler(RequestValidationError)
async def invalid(_: Request, exc: RequestValidationError):
    first = exc.errors()[0]
    field = str(first["loc"][-1]).replace("_", " ")
    message = first["msg"].removeprefix("Value error, ")
    if first["type"] == "string_too_short":
        message = f"needs at least {first['ctx']['min_length']} character(s)"
    return JSONResponse({"detail": message if first["type"] == "value_error" else f"{field.capitalize()}: {message}"}, 422)


@app.exception_handler(Exception)
async def unexpected(request: Request, exc: Exception):
    logger.error(f"{request.method} {request.url.path} failed", exc_info=exc)
    return JSONResponse({"detail": "Something unexpected went wrong. The details are in the server log."}, 500)


for r in (auth, recordings, voices, library, system):
    app.include_router(r.router)


@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE"], include_in_schema=False)
def unknown_api(rest: str):
    raise HTTPException(404, "There is no such endpoint.")


@app.get("/{path:path}", include_in_schema=False)
def web(path: str):
    """Serve the built frontend. Unknown paths get index.html, because routing happens in the browser."""
    root = config.WEB_DIR
    target = (root / path).resolve()
    if path and target.is_file() and target.is_relative_to(root):
        cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
        return FileResponse(target, headers={"Cache-Control": cache})
    index = root / "index.html"
    if not index.exists():
        raise StarletteHTTPException(404, "The web app is not built yet. Run: cd frontend && npm install && npm run build")
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
