"""Durable PostgreSQL background worker for document ingestion jobs.

Run as a Render Background Worker (`python worker.py`). Jobs are persisted in
PostgreSQL (`ingestion_jobs`) so queued work survives Redis/Key Value restarts,
processed with `FOR UPDATE SKIP LOCKED` for multi-worker safety, and retried
with exponential backoff on transient failures.
"""

from __future__ import annotations

import logging
import os
import signal
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

from app.ai.rag import chunking, cleaning, config, embeddings, extract, vector_store
from app.ai.rag.cleaning import boilerplate
from app.ai.rag.ingest import IngestError
from app.ai.rag.storage import ObjectStorage, get_object_storage
from app.authentication.settings.db import close_db_pool, database_connection

logger = logging.getLogger("focusflow.worker")
POLL_INTERVAL_SECONDS = max(0.5, float(os.getenv("WORKER_POLL_SECONDS", "2.0")))
STALE_LOCK_MINUTES = max(5, int(os.getenv("WORKER_STALE_LOCK_MINUTES", "15")))
_SAFE_ERROR = "Could not process the document."


def _connect():
    conn = database_connection()
    if conn is None:
        raise ConnectionError("Database connection failed.")
    return conn


def enqueue_ingestion_job(
    document_id: int,
    user_id: int,
    storage_key: str | None = None,
    *,
    max_attempts: int = 3,
) -> dict:
    """Insert a durable ingestion job row into PostgreSQL."""
    conn = _connect()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO ingestion_jobs
                    (document_id, user_id, storage_key, status, attempts, max_attempts)
                VALUES (%s, %s, %s, 'queued', 0, %s)
                RETURNING *
                """,
                (document_id, user_id, storage_key, max(1, max_attempts)),
            )
            row = cursor.fetchone()
        conn.commit()
        return dict(row)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def claim_next_job() -> dict | None:
    """Atomically claim one runnable job (expiring/reclaiming stale locks first)."""
    conn = _connect()
    expired_user_ids: list[int] = []
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, document_id, user_id
                FROM ingestion_jobs
                WHERE status = 'running'
                  AND locked_at < now() - make_interval(mins => %s)
                  AND attempts >= max_attempts
                ORDER BY id
                """,
                (STALE_LOCK_MINUTES,),
            )
            stale_candidates = cursor.fetchall() or []
            if stale_candidates:
                doc_ids = sorted({int(r["document_id"]) for r in stale_candidates})
                job_ids = sorted({int(r["id"]) for r in stale_candidates})
                # Acquire locks in canonical order (documents -> ingestion_jobs) to
                # prevent AB-BA deadlocks with vector_store.delete_document().
                cursor.execute(
                    "SELECT id FROM documents WHERE id = ANY(%s) ORDER BY id FOR UPDATE",
                    (doc_ids,),
                )
                cursor.execute(
                    """
                    WITH expired AS (
                        UPDATE ingestion_jobs
                        SET status = 'failed',
                            locked_at = NULL,
                            last_error = COALESCE(NULLIF(last_error, ''), %s),
                            updated_at = now()
                        WHERE id = ANY(%s)
                          AND status = 'running'
                          AND locked_at < now() - make_interval(mins => %s)
                          AND attempts >= max_attempts
                        RETURNING document_id, user_id, last_error
                    )
                    UPDATE documents d
                    SET status = 'failed',
                        error = COALESCE(NULLIF(expired.last_error, ''), %s),
                        updated_at = now()
                    FROM expired
                    WHERE d.id = expired.document_id
                      AND d.user_id = expired.user_id
                      AND d.status != 'ready'
                    RETURNING d.user_id
                    """,
                    (_SAFE_ERROR, job_ids, STALE_LOCK_MINUTES, _SAFE_ERROR),
                )
                expired_user_ids = [int(r["user_id"]) for r in (cursor.fetchall() or [])]

            cursor.execute(
                """
                UPDATE ingestion_jobs
                SET status = 'queued', locked_at = NULL, updated_at = now()
                WHERE status = 'running'
                  AND locked_at < now() - make_interval(mins => %s)
                  AND attempts < max_attempts
                """,
                (STALE_LOCK_MINUTES,),
            )
            cursor.execute(
                """
                WITH next_job AS (
                    SELECT id
                    FROM ingestion_jobs
                    WHERE status = 'queued' AND next_run_at <= now()
                    ORDER BY next_run_at ASC, id ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                UPDATE ingestion_jobs j
                SET status = 'running',
                    attempts = j.attempts + 1,
                    locked_at = now(),
                    updated_at = now()
                FROM next_job
                WHERE j.id = next_job.id
                RETURNING j.*
                """
            )
            row = cursor.fetchone()
        conn.commit()
        for uid in set(expired_user_ids):
            vector_store.invalidate_document_fingerprint(uid)
        return dict(row) if row else None
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _mark_job_succeeded(job_id: int) -> None:
    conn = _connect()
    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE ingestion_jobs "
                "SET status = 'succeeded', locked_at = NULL, last_error = NULL, updated_at = now() "
                "WHERE id = %s",
                (job_id,),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _mark_job_failed(job: dict, safe_message: str, *, retryable: bool) -> None:
    attempts = int(job["attempts"])
    max_attempts = int(job["max_attempts"])
    should_retry = retryable and attempts < max_attempts
    backoff_seconds = min(300, 15 * (2 ** max(0, attempts - 1)))
    next_run = datetime.now(timezone.utc) + timedelta(seconds=backoff_seconds)

    conn = _connect()
    try:
        with conn.cursor() as cursor:
            if should_retry:
                cursor.execute(
                    "UPDATE ingestion_jobs "
                    "SET status = 'queued', locked_at = NULL, next_run_at = %s, "
                    "last_error = %s, updated_at = now() WHERE id = %s",
                    (next_run, safe_message, job["id"]),
                )
            else:
                # Canonical lock order (documents -> ingestion_jobs) matches delete_document().
                cursor.execute(
                    "UPDATE documents "
                    "SET status = 'failed', error = %s, updated_at = now() "
                    "WHERE id = %s AND user_id = %s AND status != 'ready'",
                    (safe_message, int(job["document_id"]), int(job["user_id"])),
                )
                cursor.execute(
                    "UPDATE ingestion_jobs "
                    "SET status = 'failed', locked_at = NULL, last_error = %s, updated_at = now() "
                    "WHERE id = %s",
                    (safe_message, job["id"]),
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    if not should_retry:
        vector_store.invalidate_document_fingerprint(int(job["user_id"]))


def process_job(job: dict, storage: ObjectStorage | None = None) -> bool:
    """Process one claimed ingestion job idempotently."""
    store = storage or get_object_storage()
    doc_id = int(job["document_id"])
    user_id = int(job["user_id"])

    doc = vector_store.get_document(user_id, doc_id)
    if doc is None:
        logger.info(
            "Ingestion job %s aborted cleanly: document %s no longer exists",
            job["id"],
            doc_id,
        )
        _mark_job_failed(job, "Document no longer exists.", retryable=False)
        return False
    if doc.get("status") == "ready":
        # Idempotent: already processed.
        _mark_job_succeeded(int(job["id"]))
        return True

    try:
        storage_key = job.get("storage_key")
        if not storage_key:
            raise IngestError("Document source payload is missing.")
        raw_bytes = store.get_bytes(storage_key)
        raw_text = extract.extract_text(
            doc.get("filename"),
            doc.get("content_type"),
            raw_bytes,
        )
        text = cleaning.clean_text(raw_text)
        text = boilerplate.remove_boilerplate(text)
        if Path(doc.get("filename") or "").suffix.lower() in {".pdf", ".docx"}:
            text = cleaning.reconstruct_paragraphs(text)
        if not text:
            raise IngestError("The document has no extractable text.")
        if len(text) > config.MAX_EXTRACTED_CHARS:
            raise IngestError("Document text exceeds the maximum allowed size.")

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

        # Clear any partial chunks from an interrupted prior attempt before storing.
        conn = _connect()
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM document_chunks WHERE document_id = %s AND user_id = %s",
                    (doc_id, user_id),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        vector_store.store_document_chunks(doc_id, user_id, chunks)
        _mark_job_succeeded(int(job["id"]))
        return True
    except (IngestError, extract.UnsupportedDocument) as exc:
        safe_msg = exc.message if isinstance(exc, IngestError) else str(exc)
        _mark_job_failed(job, safe_msg, retryable=False)
        return False
    except psycopg2.IntegrityError as exc:
        if isinstance(exc, psycopg2.errors.ForeignKeyViolation) or getattr(exc, "pgcode", None) == "23503":
            logger.info(
                "Ingestion job %s aborted cleanly: document %s was deleted during processing",
                job["id"],
                doc_id,
            )
            _mark_job_failed(job, "Document was deleted while processing.", retryable=False)
            return False
        logger.exception("Ingestion job %s failed (attempt %s)", job["id"], job["attempts"])
        _mark_job_failed(job, _SAFE_ERROR, retryable=True)
        return False
    except Exception:
        logger.exception("Ingestion job %s failed (attempt %s)", job["id"], job["attempts"])
        _mark_job_failed(job, _SAFE_ERROR, retryable=True)
        return False


def run_once(storage: ObjectStorage | None = None) -> bool:
    """Claim and process a single queued job; return True if work was found."""
    job = claim_next_job()
    if job is None:
        return False
    process_job(job, storage=storage)
    return True


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    stop = False

    def _handle_signal(_signum, _frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    logger.info("FocusFlow background worker started (poll=%.1fs)", POLL_INTERVAL_SECONDS)
    try:
        while not stop:
            try:
                worked = run_once()
            except Exception:
                logger.exception("Worker poll iteration failed")
                worked = False
            if not worked:
                time.sleep(POLL_INTERVAL_SECONDS)
    finally:
        close_db_pool()
        logger.info("FocusFlow background worker stopped")


if __name__ == "__main__":
    main()
