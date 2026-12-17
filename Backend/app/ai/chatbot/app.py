"""AI chatbot routes.

The same routes are exposed two ways:

- ``router`` is mounted by ``main.py`` at ``/ai``, so the running API serves
  ``GET /ai/health`` and ``POST /ai/chat``.
- ``app`` keeps the chatbot runnable on its own:
  ``uvicorn app.ai.chatbot.app:app``.
"""

import logging
import os

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.ai.planner import service as planner_service
from app.ai.rate_limit import ai_user_rate_limit
from app.ai.response_cache import response_cache
from app.authentication.security.rate_limit import RateLimitUnavailable

from . import chat_service, models

logger = logging.getLogger(__name__)
router = APIRouter(tags=["ai"])


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.post("/chat")
def chat(
    request: models.ChatRequest,
    user_id: int = Depends(ai_user_rate_limit),
) -> models.ChatResponse:
    # Always build authoritative planner context on the server; never accept
    # client-supplied context into the system prompt.
    context: str | None = None
    try:
        context = planner_service.build_context(user_id) or None
    except Exception as exc:
        logger.exception("Could not build planner context for user %s", user_id)
        raise HTTPException(
            status_code=503,
            detail="Could not load planner context. Please try again.",
        ) from exc

    key = response_cache.make_key(
        user_id,
        "planner",
        [
            {
                "role": message.role,
                "content": response_cache.normalize(message.content),
            }
            for message in request.messages
        ],
        response_cache.normalize(context or ""),
    )
    cached = response_cache.get(key)
    if cached is not None:
        return models.ChatResponse(reply=cached)

    try:
        reply = chat_service.get_reply(
            messages=request.messages,
            context=context,
            mode="planner",
        )
    except Exception as exc:
        logger.exception("AI chat completion failed for user %s", user_id)
        raise HTTPException(
            status_code=503,
            detail="The AI assistant is temporarily unavailable. Please try again.",
        ) from exc

    if reply:
        response_cache.set(key, reply)
    return models.ChatResponse(reply=reply)


app = FastAPI(
    title="AI Chatbot API",
    version="0.1.0",
    description="AI chatbot backend with server-side planner grounding.",
)


@app.exception_handler(RateLimitUnavailable)
async def rate_limit_unavailable_handler(_request, exc: RateLimitUnavailable):
    return JSONResponse(
        status_code=503,
        content={"error": str(exc), "detail": str(exc)},
    )

_CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip() and origin.strip() != "*"
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
)

app.include_router(router)
