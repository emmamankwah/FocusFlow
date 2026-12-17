import logging
import os
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
import psycopg2

# Load environment variables before importing application modules that read os.getenv().
load_dotenv(Path(__file__).resolve().parent / ".env")

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.admin.router import router as admin_router
from app.ai.chatbot.app import router as ai_router
from app.ai.planner.router import router as planner_router
from app.ai.rag import config as rag_config
from app.ai.rag import embeddings as rag_embeddings
from app.ai.rag.routes.rag import router as rag_router
from app.authentication.routes.auth.auth_user import router as auth_router
from app.authentication.security.rate_limit import (
    RateLimitUnavailable,
    close_rate_limiters,
)
from app.authentication.security.sessions import cookie_secure, is_production_env
from app.authentication.settings.db import close_db_pool

logger = logging.getLogger(__name__)

MAX_REQUEST_BODY_BYTES = max(
    1024 * 1024,
    int(os.getenv("MAX_REQUEST_BODY_BYTES", str(12 * 1024 * 1024))),
)


def _watch_session(launcher_pid: int) -> None:
    while True:
        time.sleep(0.5)
        try:
            os.kill(launcher_pid, 0)
        except OSError:
            logger.warning("Session process %s exited; shutting down.", launcher_pid)
            os._exit(0)


_launcher_pid = os.getenv("FOCUSFLOW_LAUNCHER_PID")
if _launcher_pid and _launcher_pid.isdigit():
    threading.Thread(
        target=_watch_session,
        args=(int(_launcher_pid),),
        name="focusflow-session-watch",
        daemon=True,
    ).start()


def _start_local_redis() -> None:
    enabled = os.getenv("LOCAL_START_REDIS", "").strip().lower()
    if enabled not in {"1", "true", "yes", "on"}:
        return

    compose_file = Path(__file__).resolve().parent / "compose.redis.yml"
    try:
        subprocess.run(
            ["docker", "compose", "-f", str(compose_file), "up", "-d", "--wait", "redis"],
            check=True,
            timeout=90,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            "LOCAL_START_REDIS is enabled, but Docker is not installed or available on PATH."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Timed out while starting local Redis with Docker Compose.") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            "Could not start local Redis. Make sure Docker Desktop is running."
        ) from exc

    logger.info("Local Redis is running.")


def _payload_too_large_response() -> JSONResponse:
    return JSONResponse(
        {"detail": "Request body is too large."},
        status_code=413,
    )


class MaxBodySizeMiddleware:
    """Reject oversized HTTP request bodies early (before multipart spooling)."""

    def __init__(self, app_asgi, max_bytes: int = MAX_REQUEST_BODY_BYTES) -> None:
        self.app = app_asgi
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        raw_cl = headers.get(b"content-length")
        if raw_cl:
            try:
                if int(raw_cl) > self.max_bytes:
                    response = _payload_too_large_response()
                    await response(scope, receive, send)
                    return
            except ValueError:
                pass

        received = 0
        exceeded = False
        response_started = False

        async def limited_receive():
            nonlocal received, exceeded
            message = await receive()
            if message.get("type") == "http.request":
                body = message.get("body", b"")
                received += len(body)
                if received > self.max_bytes:
                    exceeded = True
                    raise _PayloadTooLarge()
            return message

        async def guarded_send(message):
            nonlocal response_started
            if exceeded and not response_started:
                return
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _PayloadTooLarge:
            pass

        if exceeded and not response_started:
            response = _payload_too_large_response()
            await response(scope, receive, send)


class _PayloadTooLarge(Exception):
    pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _start_local_redis()
    if rag_config.WARMUP:
        try:
            rag_embeddings.warmup()
        except Exception:
            logger.exception("RAG embedding warm-up failed")
    try:
        yield
    finally:
        logger.info("FocusFlow API is shutting down")
        close_rate_limiters()
        close_db_pool()


APP_NAME = os.getenv("APP_NAME", "FocusFlow")
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip() and origin.strip() != "*"
]

def _api_docs_disabled() -> bool:
    raw = os.getenv("DISABLE_API_DOCS")
    if raw is None or not raw.strip():
        return is_production_env()
    return raw.strip().lower() in {"1", "true", "yes", "on"}


_HIDE_DOCS = _api_docs_disabled()
app = FastAPI(
    title=APP_NAME,
    lifespan=lifespan,
    docs_url=None if _HIDE_DOCS else "/docs",
    redoc_url=None if _HIDE_DOCS else "/redoc",
    openapi_url=None if _HIDE_DOCS else "/openapi.json",
)


@app.exception_handler(RateLimitUnavailable)
async def rate_limit_unavailable_handler(_request, exc: RateLimitUnavailable):
    return JSONResponse(
        status_code=503,
        content={"error": str(exc), "detail": str(exc)},
    )


@app.exception_handler(ConnectionError)
@app.exception_handler(psycopg2.OperationalError)
@app.exception_handler(psycopg2.InterfaceError)
async def database_unavailable_handler(_request, exc: Exception):
    logger.warning("Service dependency unavailable: %s", type(exc).__name__)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database service is temporarily unavailable."},
    )


app.add_middleware(MaxBodySizeMiddleware, max_bytes=MAX_REQUEST_BODY_BYTES)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Requested-With"],
    expose_headers=["X-CSRF-Token"],
)


@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Permissions-Policy",
        "camera=(), microphone=(), geolocation=()",
    )
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-site")
    if request.url.path not in {"/docs", "/redoc"}:
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; frame-ancestors 'none'",
        )
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").lower()
    if cookie_secure() or proto == "https":
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )
    if (
        request.url.path.startswith("/auth")
        or request.url.path.startswith("/ai")
        or request.url.path.startswith("/api/admin")
    ):
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("Pragma", "no-cache")
    return response


app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(ai_router, prefix="/ai")
app.include_router(rag_router)
app.include_router(planner_router, prefix="/ai/planner")


@app.get("/")
def home():
    return {"message": "FocusFlow API is running"}


@app.get("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
        reload=False,
    )
