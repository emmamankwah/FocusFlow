"""Configuration for the retrieval-augmented generation (RAG) layer."""

import os
from pathlib import Path

from dotenv import load_dotenv

# Backend/.env (parents: rag -> ai -> app -> Backend).
load_dotenv(Path(__file__).resolve().parents[3] / ".env")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _is_production() -> bool:
    env = os.getenv("ENVIRONMENT", "").strip().lower()
    return env in {"prod", "production"} or _bool("RENDER", False)


def uploads_enabled() -> bool:
    """Whether document uploads / inline ingestion are enabled.

    Disabled by default in production until durable S3-compatible object storage
    and background workers are configured (per PLAN.md). Enabled by default in
    local development unless explicitly disabled via RAG_UPLOADS_ENABLED=false.
    """
    return _bool("RAG_UPLOADS_ENABLED", default=not _is_production())


EMBEDDING_MODEL = os.getenv(
    "RAG_EMBEDDING_MODEL",
    "sentence-transformers/all-MiniLM-L6-v2",
)
EMBEDDING_DIM = _int("RAG_EMBEDDING_DIM", 384)
EMBEDDING_BATCH = _int("RAG_EMBEDDING_BATCH", 32)
EMBEDDING_CACHE = os.getenv(
    "RAG_EMBEDDING_CACHE",
    str(Path(__file__).resolve().parents[3] / ".cache" / "fastembed"),
)
WARMUP = _bool("RAG_WARMUP", False)

CHUNK_CHARS = _int("RAG_CHUNK_CHARS", 1500)
CHUNK_OVERLAP = _int("RAG_CHUNK_OVERLAP", 200)

TOP_K = _int("RAG_TOP_K", 5)
MAX_UPLOAD_MB = _int("RAG_MAX_UPLOAD_MB", 10)
MAX_CONTEXT_CHARS = _int("RAG_MAX_CONTEXT_CHARS", 4000)

# Safety bounds against memory/CPU DoS and zip/PDF/image bombs.
MAX_INLINE_TEXT_BYTES = _int("RAG_MAX_INLINE_TEXT_BYTES", 200_000)
MAX_EXTRACTED_CHARS = _int("RAG_MAX_EXTRACTED_CHARS", 500_000)
MAX_CHUNKS_PER_DOCUMENT = _int("RAG_MAX_CHUNKS_PER_DOCUMENT", 500)
MAX_PDF_PAGES = _int("RAG_MAX_PDF_PAGES", 200)
MAX_DOCX_ENTRIES = _int("RAG_MAX_DOCX_ENTRIES", 500)
MAX_DOCX_UNCOMPRESSED_BYTES = _int("RAG_MAX_DOCX_UNCOMPRESSED_BYTES", 25 * 1024 * 1024)
MAX_IMAGE_PIXELS = _int("RAG_MAX_IMAGE_PIXELS", 25_000_000)
OCR_TIMEOUT_SECONDS = _int("RAG_OCR_TIMEOUT_SECONDS", 30)
