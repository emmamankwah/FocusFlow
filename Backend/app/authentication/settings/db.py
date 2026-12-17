"""PostgreSQL connection pooling with DATABASE_URL and validated SSL settings."""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

import psycopg2
from dotenv import load_dotenv
from psycopg2 import pool as pg_pool
from psycopg2.extras import RealDictCursor

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB_HOST = os.getenv("DB_HOST")
DB_NAME = os.getenv("DB_NAME")
DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_SSLMODE = os.getenv("DB_SSLMODE", "prefer")
DB_CONNECT_TIMEOUT_SECONDS = int(os.getenv("DB_CONNECT_TIMEOUT_SECONDS", "3"))
DB_POOL_MIN = max(1, int(os.getenv("DB_POOL_MIN", "1")))
DB_POOL_MAX = max(DB_POOL_MIN, int(os.getenv("DB_POOL_MAX", "12")))

logger = logging.getLogger(__name__)

_pool: pg_pool.ThreadedConnectionPool | None = None
_pool_sem: threading.Semaphore | None = None
_pool_lock = threading.Lock()


class _PooledConnection:
    """Transparent proxy returning a psycopg2 connection to the pool on close()."""

    def __init__(
        self,
        conn,
        owner_pool: pg_pool.ThreadedConnectionPool,
        sem: threading.Semaphore | None = None,
    ) -> None:
        self._conn = conn
        self._pool = owner_pool
        self._sem = sem
        self._released = False

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is not None:
            try:
                self._conn.rollback()
            except Exception:
                pass
        self.close()
        return False

    def close(self) -> None:
        if self._released:
            return
        self._released = True
        broken = bool(getattr(self._conn, "closed", 1))
        if not broken:
            try:
                # Reset any uncommitted transaction before returning to the pool.
                if self._conn.status != psycopg2.extensions.STATUS_READY:
                    self._conn.rollback()
                # Reset session-level settings (e.g. lock_timeout) so they
                # never leak to subsequent pool borrowers.
                with self._conn.cursor() as cur:
                    cur.execute("RESET ALL")
                if getattr(self._conn, "autocommit", False) is True:
                    self._conn.autocommit = False
                else:
                    self._conn.commit()
            except Exception:
                broken = True
        try:
            try:
                self._pool.putconn(self._conn, close=broken)
            except Exception:
                try:
                    self._conn.close()
                except Exception:
                    pass
        finally:
            if self._sem is not None:
                self._sem.release()


def _connect_kwargs() -> dict | None:
    if DATABASE_URL:
        kwargs: dict = {
            "dsn": DATABASE_URL,
            "cursor_factory": RealDictCursor,
            "connect_timeout": DB_CONNECT_TIMEOUT_SECONDS,
        }
        # Only pass sslmode when not already embedded in DATABASE_URL.
        if "sslmode=" not in DATABASE_URL and DB_SSLMODE:
            kwargs["sslmode"] = DB_SSLMODE
        return kwargs

    required = (
        ("DB_HOST", DB_HOST),
        ("DB_NAME", DB_NAME),
        ("DB_USER", DB_USER),
        ("DB_PASSWORD", DB_PASSWORD),
    )
    missing = [name for name, value in required if not value]
    if missing:
        logger.error("Missing database settings: %s", ", ".join(missing))
        return None

    return {
        "host": DB_HOST,
        "database": DB_NAME,
        "user": DB_USER,
        "password": DB_PASSWORD,
        "port": DB_PORT,
        "sslmode": DB_SSLMODE,
        "cursor_factory": RealDictCursor,
        "connect_timeout": DB_CONNECT_TIMEOUT_SECONDS,
    }


def _get_pool_and_sem() -> (
    tuple[pg_pool.ThreadedConnectionPool, threading.Semaphore] | tuple[None, None]
):
    global _pool, _pool_sem
    with _pool_lock:
        if _pool is not None and not getattr(_pool, "closed", 0):
            if _pool_sem is None:
                _pool_sem = threading.Semaphore(DB_POOL_MAX)
            return _pool, _pool_sem

        kwargs = _connect_kwargs()
        if kwargs is None:
            return None, None
        try:
            _pool = pg_pool.ThreadedConnectionPool(
                minconn=DB_POOL_MIN,
                maxconn=DB_POOL_MAX,
                **kwargs,
            )
            _pool_sem = threading.Semaphore(DB_POOL_MAX)
            return _pool, _pool_sem
        except psycopg2.Error:
            logger.exception("Database pool initialization error")
            _pool = None
            _pool_sem = None
            return None, None


def _get_pool() -> pg_pool.ThreadedConnectionPool | None:
    pool, _ = _get_pool_and_sem()
    return pool


def close_db_pool() -> None:
    """Close all pooled PostgreSQL connections on process shutdown."""
    global _pool, _pool_sem
    with _pool_lock:
        if _pool is not None:
            try:
                _pool.closeall()
            except Exception:
                logger.exception("Error closing database connection pool")
            finally:
                _pool = None
                _pool_sem = None
        else:
            _pool_sem = None


def _discard_pooled_conn(owner_pool, conn) -> None:
    try:
        owner_pool.putconn(conn, close=True)
    except Exception:
        try:
            conn.close()
        except Exception:
            pass


def _is_connection_alive(conn) -> bool:
    if getattr(conn, "closed", 1):
        return False
    try:
        if conn.status != psycopg2.extensions.STATUS_READY:
            conn.rollback()
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        if getattr(conn, "autocommit", False) is not True:
            conn.rollback()
        return True
    except Exception:
        return False


def _checkout_with_backoff(active_pool, deadline: float):
    backoff = 0.01
    while True:
        try:
            return active_pool.getconn()
        except pg_pool.PoolError:
            if getattr(active_pool, "closed", 0) or time.monotonic() >= deadline:
                raise
            remaining = deadline - time.monotonic()
            time.sleep(min(backoff, max(0.0, remaining)))
            backoff = min(backoff * 2, 0.1)


def database_connection():
    """Checkout a pooled connection, or return ``None`` when DB is unreachable."""
    active_pool, active_sem = _get_pool_and_sem()
    if active_pool is None or active_sem is None:
        return None

    timeout = max(0.1, float(DB_CONNECT_TIMEOUT_SECONDS))
    deadline = time.monotonic() + timeout
    if not active_sem.acquire(timeout=timeout):
        logger.warning(
            "Timed out after %.2fs waiting for a database connection from pool",
            timeout,
        )
        return None

    handed_off = False
    conn = None
    try:
        conn = _checkout_with_backoff(active_pool, deadline)
        if not _is_connection_alive(conn):
            _discard_pooled_conn(active_pool, conn)
            conn = None
            conn = _checkout_with_backoff(active_pool, deadline)
            if not _is_connection_alive(conn):
                _discard_pooled_conn(active_pool, conn)
                conn = None
                logger.error("Replacement database connection failed liveness check")
                return None

        pooled = _PooledConnection(conn, active_pool, active_sem)
        handed_off = True
        return pooled
    except (pg_pool.PoolError, psycopg2.Error):
        if conn is not None:
            _discard_pooled_conn(active_pool, conn)
        logger.exception("Database connection error")
        return None
    except Exception:
        if conn is not None:
            _discard_pooled_conn(active_pool, conn)
        logger.exception("Unexpected database connection checkout error")
        return None
    finally:
        if not handed_off:
            active_sem.release()
