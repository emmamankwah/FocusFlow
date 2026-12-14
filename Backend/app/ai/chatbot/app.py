"""AI chatbot routes.

The same routes are exposed two ways:

- ``router`` is mounted by ``main.py`` at ``/ai``, so the running API serves
  ``GET /ai/health`` and ``POST /ai/chat``.
- ``app`` keeps the chatbot runnable on its own:
  ``uvicorn app.ai.chatbot.app:app``.
"""

import os

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ai.response_cache import response_cache
from app.ai.rate_limit import ai_user_rate_limit
from app.ai.planner import service as planner_service

from . import chat_service, models

router = APIRouter(tags=["ai"])


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.post("/chat")
def chat(
    request: models.ChatRequest,
    user_id: int = Depends(ai_user_rate_limit),
) -> models.ChatResponse:
    context = request.context
    try:
        context = planner_service.build_context(user_id) or context
    except Exception:
        # The assistant still answers without grounding when the database is
        # unavailable; the client-supplied context remains a safe fallback.
        pass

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

    reply = chat_service.get_reply(
        messages=request.messages,
        context=context,
        mode="planner",
    )
    if reply:
        response_cache.set(key, reply)
    return models.ChatResponse(reply=reply)


app = FastAPI(
    title="AI Chatbot API",
    version="0.1.0",
    description="AI chatbot backend with optional grounding in document context.",
)

_CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
