"""Pydantic models for the RAG endpoints."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field


def _strip_text(value):
    return value.strip() if isinstance(value, str) else value


StrippedTitle = Annotated[str, BeforeValidator(_strip_text)]
PositiveDocId = Annotated[int, Field(ge=1, le=2_147_483_647)]


class Source(BaseModel):
    documentId: int
    title: str
    chunkIndex: int
    snippet: str
    score: float


class RagQuery(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    topK: int | None = Field(default=None, ge=1, le=20)
    documentIds: list[PositiveDocId] | None = Field(default=None, max_length=50)


class RagResponse(BaseModel):
    reply: str
    sources: list[Source] = Field(default_factory=list)


class InlineDocument(BaseModel):
    title: StrippedTitle = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=500_000)


class DocumentPublic(BaseModel):
    id: int
    title: str
    filename: str | None = None
    contentType: str | None = None
    sizeBytes: int | None = None
    status: str
    error: str | None = None
    chunkCount: int | None = None
    createdAt: datetime | None = None
    updatedAt: datetime | None = None
