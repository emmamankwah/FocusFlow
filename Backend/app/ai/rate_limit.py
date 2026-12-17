"""Per-caller rate limiting for AI, RAG, and planner endpoints."""

from __future__ import annotations

import math
import os

from fastapi import Depends, HTTPException, Request

from app.authentication.security.current_user import get_current_user_id
from app.authentication.security.rate_limit import (
    RedisSlidingWindowLimiter,
    extract_client_ip,
)


def _int_env(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
        return value if value >= 1 else default
    except (TypeError, ValueError):
        return default


# Expensive model and embedding calls: allow a small burst, then throttle.
AI_REQUEST_LIMIT = _int_env("AI_RATE_LIMIT", 30)
AI_REQUEST_WINDOW_SECONDS = _int_env("AI_RATE_WINDOW_SECONDS", 60)

# Planner CRUD & recalculation mutations: higher ceiling than LLM calls,
# still bounded to prevent recalculation DoS.
PLANNER_MUTATION_LIMIT = _int_env("PLANNER_RATE_LIMIT", 60)
PLANNER_MUTATION_WINDOW_SECONDS = _int_env("PLANNER_RATE_WINDOW_SECONDS", 60)

ai_request_limiter = RedisSlidingWindowLimiter(
    "ai-requests",
    ((AI_REQUEST_LIMIT, AI_REQUEST_WINDOW_SECONDS),),
)

planner_mutation_limiter = RedisSlidingWindowLimiter(
    "planner-mutations",
    ((PLANNER_MUTATION_LIMIT, PLANNER_MUTATION_WINDOW_SECONDS),),
)


def _wait_text(seconds: float) -> str:
    whole = max(1, math.ceil(seconds))
    if whole < 60:
        return f"{whole} second{'s' if whole != 1 else ''}"
    minutes = (whole + 59) // 60
    return f"{minutes} minute{'s' if minutes != 1 else ''}"


def _enforce(identity: str, limiter: RedisSlidingWindowLimiter | None = None) -> None:
    active = limiter or ai_request_limiter
    wait = active.hit(identity)
    if wait <= 0:
        return

    retry_after = max(1, math.ceil(wait))
    raise HTTPException(
        status_code=429,
        detail=f"Too many AI requests. Try again in {_wait_text(wait)}.",
        headers={"Retry-After": str(retry_after)},
    )


def ai_user_rate_limit(user_id: int = Depends(get_current_user_id)) -> int:
    """Authenticate the caller and enforce the shared AI request budget."""
    _enforce(f"user:{user_id}", ai_request_limiter)
    return user_id


def planner_user_rate_limit(user_id: int = Depends(get_current_user_id)) -> int:
    """Authenticate the caller and enforce the planner mutation budget."""
    _enforce(f"user:{user_id}", planner_mutation_limiter)
    return user_id


def ai_client_rate_limit(request: Request) -> None:
    """Rate-limit an unauthenticated AI route by client address."""
    peer = request.client.host if request.client else None
    host = extract_client_ip(peer, request.headers.get("x-forwarded-for"))
    _enforce(f"ip:{host}", ai_request_limiter)
