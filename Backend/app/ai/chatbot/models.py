from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field


def _strip_text(value):
    return value.strip() if isinstance(value, str) else value


StrippedMessage = Annotated[str, BeforeValidator(_strip_text)]


class ChatMessage(BaseModel):
    role: str = Field(..., pattern="^(user|assistant)$")
    content: StrippedMessage = Field(..., min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    # Client-supplied planner context is intentionally not accepted; the server
    # always builds authoritative planner context for the authenticated user.
    messages: list[ChatMessage] = Field(..., min_length=1, max_length=30)


class ChatResponse(BaseModel):
    reply: str
