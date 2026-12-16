"""Rotating refresh-token session and double-submit CSRF cookie helpers."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from fastapi import Request, Response

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

REFRESH_COOKIE_NAME = os.getenv("REFRESH_COOKIE_NAME", "focusflow_refresh")
CSRF_COOKIE_NAME = os.getenv("CSRF_COOKIE_NAME", "focusflow_csrf")
CSRF_HEADER_NAME = "X-CSRF-Token"

REFRESH_TOKEN_EXPIRE_DAYS = max(
    1,
    int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "14")),
)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def is_production_env() -> bool:
    env = os.getenv("ENVIRONMENT", "").strip().lower()
    return env in {"prod", "production"} or _env_bool("RENDER", False)


def cookie_secure() -> bool:
    return _env_bool("COOKIE_SECURE", is_production_env())


def cookie_samesite() -> str:
    raw = os.getenv("COOKIE_SAMESITE", "").strip().lower()
    if raw not in {"lax", "strict", "none"}:
        raw = "lax"
    # Browsers reject SameSite=None cookies unless Secure is also set.
    if raw == "none" and not cookie_secure():
        return "lax"
    return raw


def cookie_domain() -> str | None:
    domain = os.getenv("COOKIE_DOMAIN", "").strip()
    return domain or None


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def generate_family_id() -> str:
    return secrets.token_hex(16)


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def refresh_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)


def set_session_cookies(
    response: Response,
    raw_refresh_token: str,
    csrf_token: str | None = None,
) -> str:
    """Attach the HttpOnly refresh cookie and readable double-submit CSRF cookie."""
    csrf = csrf_token or generate_csrf_token()
    max_age = REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60
    secure = cookie_secure()
    samesite = cookie_samesite()
    domain = cookie_domain()

    common: dict = {
        "max_age": max_age,
        "secure": secure,
        "samesite": samesite,
    }
    if domain:
        common["domain"] = domain

    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_refresh_token,
        httponly=True,
        path="/auth",
        **common,
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf,
        httponly=False,
        path="/",
        **common,
    )
    return csrf


def clear_session_cookies(response: Response) -> None:
    """Expire both session cookies on the client."""
    secure = cookie_secure()
    samesite = cookie_samesite()
    domain = cookie_domain()

    common: dict = {
        "secure": secure,
        "samesite": samesite,
    }
    if domain:
        common["domain"] = domain

    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/auth", httponly=True, **common)
    response.delete_cookie(key=CSRF_COOKIE_NAME, path="/", httponly=False, **common)


def _normalize_origin(raw: str | None) -> str | None:
    if not raw:
        return None
    parsed = urlparse(raw.strip())
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def allowed_csrf_origins() -> set[str]:
    raw = os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173",
    )
    origins: set[str] = set()
    for part in raw.split(","):
        norm = _normalize_origin(part)
        if norm:
            origins.add(norm)
    return origins


def validate_csrf(request: Request) -> bool:
    """Verify Origin/Referer (when present) and double-submit CSRF cookie/header."""
    allowed = allowed_csrf_origins()
    # Allow same-origin requests matching the Host header (e.g. Vite proxy / tests).
    host = (request.headers.get("host") or "").strip().lower()
    if host:
        scheme = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip().lower()
        allowed.add(f"{scheme}://{host}")

    origin_hdr = request.headers.get("origin")
    referer_hdr = request.headers.get("referer")
    if origin_hdr:
        origin = _normalize_origin(origin_hdr)
        if not origin or origin not in allowed:
            return False
    elif referer_hdr:
        referer = _normalize_origin(referer_hdr)
        if not referer or referer not in allowed:
            return False

    cookie_token = (request.cookies.get(CSRF_COOKIE_NAME) or "").strip()
    header_token = (request.headers.get(CSRF_HEADER_NAME) or "").strip()
    if not cookie_token or not header_token:
        return False
    return hmac.compare_digest(cookie_token, header_token)
