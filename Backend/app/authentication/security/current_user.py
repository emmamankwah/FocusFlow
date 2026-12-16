"""Read the signed-in user from the Bearer token."""

import psycopg2
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.authentication.repository.authentication.user_repo import (
    get_token_version,
    is_user_admin,
)
from app.authentication.security.token import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> int:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Not authenticated.")

    try:
        claims = decode_access_token(credentials.credentials)
    except RuntimeError:
        raise HTTPException(status_code=503, detail="Authentication unavailable.")
    if claims is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")

    try:
        user_id = int(claims["sub"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid token subject.")
    if user_id <= 0:
        raise HTTPException(status_code=401, detail="Invalid token subject.")

    raw_version = claims.get("ver")
    if isinstance(raw_version, bool) or not isinstance(raw_version, int) or raw_version < 0:
        raise HTTPException(status_code=401, detail="Invalid token version.")
    token_version = raw_version

    try:
        current_version = get_token_version(user_id)
    except (ConnectionError, psycopg2.Error):
        raise HTTPException(status_code=503, detail="Authentication unavailable.")

    if current_version is None:
        raise HTTPException(status_code=401, detail="User no longer exists.")
    if current_version != token_version:
        raise HTTPException(
            status_code=401,
            detail="Token has been invalidated. Please log in again.",
        )

    return user_id


def require_admin_user_id(user_id: int = Depends(get_current_user_id)) -> int:
    """Require an authenticated user with admin privileges."""
    try:
        allowed = is_user_admin(user_id)
    except (ConnectionError, psycopg2.Error):
        raise HTTPException(status_code=503, detail="Authentication unavailable.")

    if not allowed:
        raise HTTPException(status_code=403, detail="Admin access required.")
    return user_id
