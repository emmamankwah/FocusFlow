"""Signing and reading login tokens."""

import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from jose import JWTError, jwt

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

JWT_ALGORITHM = "HS256"
JWT_SECRET = os.getenv("JWT_SECRET", "")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "15"))
JWT_MIN_SECRET_LENGTH = 32

TOKEN_TYPE = "access"

_PLACEHOLDER_SECRETS = {
    "replace-with-a-long-random-secret",
    "changeme",
    "secret",
    "your-secret-key",
}


def _require_jwt_secret() -> str:
    """Refuse to sign or accept tokens when JWT_SECRET is missing or weak."""
    secret = JWT_SECRET.strip() if isinstance(JWT_SECRET, str) else ""
    if (
        len(secret) < JWT_MIN_SECRET_LENGTH
        or secret.lower() in _PLACEHOLDER_SECRETS
    ):
        raise RuntimeError(
            "JWT_SECRET must be set to a strong secret of at least "
            f"{JWT_MIN_SECRET_LENGTH} characters."
        )
    return secret


def create_access_token(subject: str, token_version: int = 0) -> str:
    """Return a signed, short-lived access token for ``subject``."""
    if not isinstance(subject, str) or not subject:
        raise ValueError("Token subject cannot be empty.")
    if (
        isinstance(token_version, bool)
        or not isinstance(token_version, int)
        or token_version < 0
    ):
        raise ValueError("Token version must be a non-negative integer.")

    secret = _require_jwt_secret()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "ver": token_version,
        "token_type": TOKEN_TYPE,
        "jti": secrets.token_urlsafe(16),
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=JWT_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any] | None:
    """Return the claims, or ``None`` if the token is invalid or expired."""
    if not isinstance(token, str) or not token:
        return None

    secret = _require_jwt_secret()
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            options={
                "require_exp": True,
                "require_iat": True,
                "require_sub": True,
            },
        )
    except JWTError:
        return None

    if claims.get("token_type") != TOKEN_TYPE:
        return None
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        return None
    version = claims.get("ver")
    if isinstance(version, bool) or not isinstance(version, int) or version < 0:
        return None
    return claims
