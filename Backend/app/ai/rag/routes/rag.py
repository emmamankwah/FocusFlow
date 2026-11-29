"""RAG routes: document management and grounded querying."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.ai.rate_limit import ai_user_rate_limit

from .. import config, ingest, pipeline, vector_store
from ..schemas import InlineDocument, RagQuery

router = APIRouter(prefix="/ai", tags=["rag"])
logger = logging.getLogger(__name__)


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


@router.post("/documents")
def upload_document(
    file: UploadFile = File(...),
    title: str | None = Form(None),
    user_id: int = Depends(ai_user_rate_limit),
):
    # Sync def: Starlette runs it in a threadpool, so the CPU-bound embedding
    # call does not block the event loop.
    limit = ingest.max_upload_bytes()
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(
            status_code=413,
            detail=f"File is larger than {config.MAX_UPLOAD_MB} MB.",
        )
    filename = file.filename or "document"
    resolved_title = (title or Path(filename).stem or "Untitled document").strip()[:200]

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
    except ConnectionError as exc:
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
    title = payload.title.strip()[:200]
    try:
        row = ingest.ingest_text(
            user_id,
            title,
            payload.content,
            content_type="text/plain",
            size_bytes=len(payload.content.encode("utf-8")),
        )
    except ingest.IngestError as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc
    except ConnectionError as exc:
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
    except ConnectionError as exc:
        raise HTTPException(
            status_code=503,
            detail="Database connection failed.",
        ) from exc
    return {"documents": [_document_json(row) for row in rows]}


@router.get("/documents/{document_id}")
def get_document(
    document_id: int,
    user_id: int = Depends(ai_user_rate_limit),
):
    try:
        row = vector_store.get_document(user_id, document_id)
    except ConnectionError as exc:
        raise HTTPException(
            status_code=503,
            detail="Database connection failed.",
        ) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return _document_json(row)


@router.delete("/documents/{document_id}")
def delete_document(
    document_id: int,
    user_id: int = Depends(ai_user_rate_limit),
):
    try:
        deleted = vector_store.delete_document(user_id, document_id)
    except ConnectionError as exc:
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
    except ConnectionError as exc:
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
