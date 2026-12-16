"""Document ingestion: extract text, chunk it, embed it, persist it."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from . import chunking, cleaning, config, embeddings, extract, vector_store
from .cleaning import boilerplate

logger = logging.getLogger(__name__)

_SAFE_FAILURE_MESSAGE = "Could not process the document."
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


class IngestError(Exception):
    """A user-facing ingestion failure."""

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


def sanitize_filename(filename: str | None) -> str | None:
    if not filename:
        return None
    cleaned = _CONTROL_CHARS_RE.sub("", str(filename)).replace("\\", "/")
    base = Path(cleaned).name.strip()
    if not base or base in {".", ".."}:
        return "document"
    return base[:255]


def max_upload_bytes() -> int:
    return config.MAX_UPLOAD_MB * 1024 * 1024


def ingest_file(
    user_id: int,
    title: str,
    filename: str | None,
    content_type: str | None,
    data: bytes,
) -> dict:
    size = len(data)
    limit = max_upload_bytes()
    if size > limit:
        raise IngestError(f"File is larger than {config.MAX_UPLOAD_MB} MB.")

    safe_filename = sanitize_filename(filename)

    try:
        text = extract.extract_text(safe_filename, content_type, data)
    except extract.UnsupportedDocument as exc:
        raise IngestError(str(exc)) from exc

    return ingest_text(
        user_id,
        title,
        text,
        filename=safe_filename,
        content_type=content_type,
        size_bytes=size,
        reconstruct=Path(safe_filename or "").suffix.lower() in {".pdf", ".docx"},
    )


def ingest_text(
    user_id: int,
    title: str,
    text: str,
    filename: str | None = None,
    content_type: str | None = None,
    size_bytes: int | None = None,
    reconstruct: bool = False,
) -> dict:
    if len(text or "") > config.MAX_EXTRACTED_CHARS:
        raise IngestError("Document text exceeds the maximum allowed size.")

    text = cleaning.clean_text(text)
    text = boilerplate.remove_boilerplate(text)
    if reconstruct:
        text = cleaning.reconstruct_paragraphs(text)
    if not text:
        raise IngestError("The document has no extractable text.")
    if len(text) > config.MAX_EXTRACTED_CHARS:
        raise IngestError("Document text exceeds the maximum allowed size.")

    safe_filename = sanitize_filename(filename)
    document = vector_store.create_document(
        user_id=user_id,
        title=title,
        filename=safe_filename,
        content_type=content_type,
        size_bytes=size_bytes,
    )

    try:
        pieces = chunking.chunk_text(text)
        if not pieces:
            raise IngestError("The document has no extractable text.")
        if len(pieces) > config.MAX_CHUNKS_PER_DOCUMENT:
            raise IngestError(
                f"Document produces more than {config.MAX_CHUNKS_PER_DOCUMENT} chunks."
            )

        vectors = embeddings.embed_texts(pieces)
        chunks = [
            {
                "chunkIndex": index,
                "content": piece,
                "tokenCount": chunking.approximate_token_count(piece),
                "embedding": embeddings.vector_to_sql(vector),
            }
            for index, (piece, vector) in enumerate(zip(pieces, vectors))
        ]

        vector_store.store_document_chunks(document["id"], user_id, chunks)
    except Exception as exc:
        safe_error = exc.message if isinstance(exc, IngestError) else _SAFE_FAILURE_MESSAGE
        if not isinstance(exc, IngestError):
            logger.exception(
                "Document ingestion failed for document %s (user %s)",
                document["id"],
                user_id,
            )
        try:
            vector_store.set_document_status(
                document["id"],
                user_id,
                "failed",
                safe_error,
            )
        except Exception:
            # Preserve the original failure; the status update is best-effort.
            pass
        raise

    document["status"] = "ready"
    document["chunk_count"] = len(chunks)
    return document
