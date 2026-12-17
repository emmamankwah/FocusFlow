"""Admin-only analytics and role management endpoints."""

from __future__ import annotations

import logging
from typing import Annotated, Literal

import psycopg2
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict

from app.authentication.repository.authentication.user_repo import (
    resolve_effective_role,
    set_user_role,
)
from app.authentication.security.current_user import require_admin_user_id

from . import repository as admin_repo

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin"])


class RoleUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "admin"]


@router.get("/analytics")
def platform_analytics(
    days: int = Query(default=14, ge=7, le=90),
    _admin_id: int = Depends(require_admin_user_id),
):
    try:
        return admin_repo.get_platform_analytics(days=days)
    except (ConnectionError, psycopg2.Error) as exc:
        logger.exception("Admin analytics database error")
        raise HTTPException(
            status_code=503,
            detail="Could not load platform analytics.",
        ) from exc


@router.patch("/users/{target_user_id}/role")
def update_user_role(
    target_user_id: Annotated[int, Path(ge=1, le=2_147_483_647)],
    payload: RoleUpdateIn,
    admin_id: int = Depends(require_admin_user_id),
):
    if target_user_id == admin_id and payload.role != "admin":
        raise HTTPException(
            status_code=400,
            detail="You cannot remove your own admin role.",
        )
    try:
        updated = set_user_role(target_user_id, payload.role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (ConnectionError, psycopg2.Error) as exc:
        logger.exception("Admin role update database error")
        raise HTTPException(status_code=503, detail="Database error.") from exc

    if updated is None:
        raise HTTPException(status_code=404, detail="User not found.")

    return {
        "id": updated["id"],
        "username": updated["username"],
        "email": updated["email"],
        "role": resolve_effective_role(updated),
    }
