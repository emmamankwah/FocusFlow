"""RAG routes: document management and grounded querying."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Annotated

import psycopg2
from fastapi import APIRouter, Depends, File, Form, HTTPException, Path as ApiPath, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.ai.rate_limit import ai_user_rate_limit
from app.authentication.security.current_user import get_current_user_id

from .. import config, ingest, pipeline, vector_store
from ..schemas import InlineDocument, RagQuery
from ..storage import ObjectStorageUnavailable, get_object_storage

router = APIRouter(prefix="/ai", tags=["rag"])
logger = logging.getLogger(__name__)


def _require_uploads_enabled() -> None:
    if not config.uploads_enabled():
        raise HTTPException(
            status_code=503,
            detail="Document uploads are currently disabled.",
        )


def _reject_title_nul_bytes(title: str | None) -> None:
    if title and "\x00" in title:
        raise HTTPException(
            status_code=400,
            detail="Document title cannot contain NUL bytes.",
        )


def _cleanup_failed_async_upload(
    storage,
    storage_key: str | None,
    user_id: int,
    doc_id: int | None,
) -> None:
    """Best-effort compensation when an async upload fails mid-flight."""
    if storage_key:
        try:
            storage.delete(storage_key)
        except Exception:
            logger.warning(
                "Failed to delete orphaned object %s after async upload failure",
                storage_key,
                exc_info=True,
            )
    if doc_id is not None:
        try:
            vector_store.delete_document(user_id, doc_id)
        except Exception:
            logger.warning(
                "Failed to delete orphaned document %s after async upload failure",
                doc_id,
                exc_info=True,
            )


def _document_json(row: dict) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "filename": row.get("filename"),
        "contentType": row.get("content_type"),
        "sizeBytes": row.get("size_bytes"),
        "status": row["status"],
        "error": row.get("error"),
        "chunkCount": row.get("chunk_count"),
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at"),
    }


@router.get("/documents/config")
def documents_config(_user_id: int = Depends(get_current_user_id)):
    return {
        "uploadsEnabled": config.uploads_enabled(),
        "maxUploadMb": config.MAX_UPLOAD_MB,
        "maxInlineTextBytes": config.MAX_INLINE_TEXT_BYTES,
    }


@router.post("/documents")
def upload_document(
    file: UploadFile = File(...),
    title: str | None = Form(None),
    user_id: int = Depends(ai_user_rate_limit),
):
    _require_uploads_enabled()
    # Sync def: Starlette runs it in a threadpool, so the CPU-bound embedding
    # call does not block the event loop.
    limit = ingest.max_upload_bytes()
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(
            status_code=413,
            detail=f"File is larger than {config.MAX_UPLOAD_MB} MB.",
        )
    filename = ingest.sanitize_filename(file.filename) or "document"
    _reject_title_nul_bytes(title)
    resolved_title = (title or Path(filename).stem or "Untitled document").strip()[:200]
    _reject_title_nul_bytes(resolved_title)
    if not resolved_title:
        resolved_title = "Untitled document"

    storage = get_object_storage()
    if storage.enabled:
        storage_key = f"users/{user_id}/uploads/{uuid.uuid4().hex}-{filename}"
        uploaded_to_storage = False
        doc_id: int | None = None
        try:
            storage.put_bytes(
                storage_key,
                data,
                content_type=file.content_type or "application/octet-stream",
            )
            uploaded_to_storage = True
            created = vector_store.create_document(
                user_id,
                resolved_title,
                filename=filename,
                content_type=file.content_type,
                size_bytes=len(data),
                status="processing",
            )
            doc_id = int(created["id"] if isinstance(created, dict) else created)
            import worker as ingestion_worker

            ingestion_worker.enqueue_ingestion_job(doc_id, user_id, storage_key)
            row = vector_store.get_document(user_id, doc_id)
        except (ObjectStorageUnavailable, ConnectionError, psycopg2.Error) as exc:
            _cleanup_failed_async_upload(
                storage,
                storage_key if uploaded_to_storage else None,
                user_id,
                doc_id,
            )
            logger.exception("Async RAG upload enqueue failed for user %s", user_id)
            raise HTTPException(
                status_code=503,
                detail="Document upload queue is temporarily unavailable.",
            ) from exc
        except Exception as exc:
            _cleanup_failed_async_upload(
                storage,
                storage_key if uploaded_to_storage else None,
                user_id,
                doc_id,
            )
            logger.exception("Async RAG upload failed for user %s", user_id)
            raise HTTPException(
                status_code=500,
                detail="Could not queue the document.",
            ) from exc
        if row is None:
            _cleanup_failed_async_upload(
                storage,
                storage_key if uploaded_to_storage else None,
                user_id,
                doc_id,
            )
            raise HTTPException(
                status_code=500,
                detail="Could not queue the document.",
            )
        return JSONResponse(status_code=202, content=jsonable_encoder(_document_json(row)))

    try:
        row = ingest.ingest_file(
            user_id,
            resolved_title,
            filename,
            file.content_type,
            data,
        )
    except ingest.IngestError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    except (ConnectionError, psycopg2.Error) as exc:
        logger.exception("RAG upload database error for user %s", user_id)
        raise HTTPException(
            status_code=503,
            detail="Database connection failed.",
        ) from exc
    except Exception as exc:
        logger.exception("RAG upload failed for user %s", user_id)
        raise HTTPException(
            status_code=500,
            detail="Could not process the document.",
        ) from exc

    return _document_json(row)


@router.post("/documents/text")
def create_text_document(
    payload: InlineDocument,
    user_id: int = Depends(ai_user_rate_limit),
):
    _require_uploads_enabled()
    content_bytes = payload.content.encode("utf-8")
    if len(content_bytes) > config.MAX_INLINE_TEXT_BYTES:
        raise HTTPException(
            status_code=413,
            detail=(
                "Inline note exceeds the maximum allowed size "
                f"({config.MAX_INLINE_TEXT_BYTES // 1000} KB)."
            ),
        )

    _reject_title_nul_bytes(payload.title)

    title = payload.title.strip()[:200]
    try:
        row = ingest.ingest_text(
            user_id,
            title,
            payload.content,
            content_type="text/plain",
            size_bytes=len(content_bytes),
        )
    except ingest.IngestError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    except (ConnectionError, psycopg2.Error) as exc:
        logger.exception("RAG text ingest database error for user %s", user_id)
        raise HTTPException(
            status_code=503,
            detail="Database connection failed.",
        ) from exc
    except Exception as exc:
        logger.exception("RAG text ingest failed for user %s", user_id)
        raise HTTPException(
            status_code=500,
            detail="Could not process the document.",
        ) from exc

    return _document_json(row)


@router.get("/documents")
def list_documents(user_id: int = Depends(ai_user_rate_limit)):
    try:
        rows = vector_store.list_documents(user_id)
    except (ConnectionError, psycopg2.Error) as exc:
        logger.exception("RAG list_documents database error for user %s", user_id)
        raise HTTPException(
            status_code=503,
            detail="Database connection failed.",
        ) from exc
    return {
        "documents": [_document_json(row) for row in rows],
        "uploadsEnabled": config.uploads_enabled(),
    }


@router.get("/documents/{document_id}")
def get_document(
    document_id: Annotated[int, ApiPath(ge=1, le=2_147_483_647)],
    user_id: int = Depends(ai_user_rate_limit),
):
    try:
        row = vector_store.get_document(user_id, document_id)
    except (ConnectionError, psycopg2.Error) as exc:
        logger.exception("RAG get_document database error for user %s", user_id)
        raise HTTPException(
            status_code=503,
            detail="Database connection failed.",
        ) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return _document_json(row)


@router.delete("/documents/{document_id}")
def delete_document(
    document_id: Annotated[int, ApiPath(ge=1, le=2_147_483_647)],
    user_id: int = Depends(ai_user_rate_limit),
):
    try:
        deleted = vector_store.delete_document(user_id, document_id)
    except (ConnectionError, psycopg2.Error) as exc:
        logger.exception("RAG delete_document database error for user %s", user_id)
        raise HTTPException(
            status_code=503,
            detail="Database connection failed.",
        ) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found.")
    return {"message": "Document deleted."}


@router.post("/rag/query")
def rag_query(
    payload: RagQuery,
    user_id: int = Depends(ai_user_rate_limit),
):
    query = payload.query.strip()
    if not query:
        raise HTTPException(
            status_code=400,
            detail="Ask a question about your documents.",
        )

    try:
        return pipeline.answer(
            user_id,
            query,
            top_k=payload.topK,
            document_ids=payload.documentIds,
        )
    except (ConnectionError, psycopg2.Error) as exc:
        logger.exception("RAG query database error for user %s", user_id)
        raise HTTPException(
            status_code=503,
            detail="Database connection failed.",
        ) from exc
    except Exception as exc:
        logger.exception("RAG query failed for user %s", user_id)
        raise HTTPException(
            status_code=500,
            detail="Could not answer from your documents.",
        ) from exc
