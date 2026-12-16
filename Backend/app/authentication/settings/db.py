"""PostgreSQL connection pooling with DATABASE_URL and validated SSL settings."""

from __future__ import annotations

import logging
import os
import threading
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
_pool_lock = threading.Lock()


class _PooledConnection:
    """Transparent proxy returning a psycopg2 connection to the pool on close()."""

    def __init__(self, conn, owner_pool: pg_pool.ThreadedConnectionPool) -> None:
        self._conn = conn
        self._pool = owner_pool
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
            except Exception:
                broken = True
        try:
            self._pool.putconn(self._conn, close=broken)
        except Exception:
            try:
                self._conn.close()
            except Exception:
                pass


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


def _get_pool() -> pg_pool.ThreadedConnectionPool | None:
    global _pool
    if _pool is not None and not _pool.closed:
        return _pool

    kwargs = _connect_kwargs()
    if kwargs is None:
        return None

    with _pool_lock:
        if _pool is not None and not _pool.closed:
            return _pool
        try:
            _pool = pg_pool.ThreadedConnectionPool(
                minconn=DB_POOL_MIN,
                maxconn=DB_POOL_MAX,
                **kwargs,
            )
            return _pool
        except psycopg2.Error:
            logger.exception("Database pool initialization error")
            return None


def close_db_pool() -> None:
    """Close all pooled PostgreSQL connections on process shutdown."""
    global _pool
    with _pool_lock:
        if _pool is not None:
            try:
                _pool.closeall()
            except Exception:
                logger.exception("Error closing database connection pool")
            finally:
                _pool = None


def database_connection():
    """Checkout a pooled connection, or return ``None`` when DB is unreachable."""
    active_pool = _get_pool()
    if active_pool is None:
        return None

    try:
        conn = active_pool.getconn()
        if getattr(conn, "closed", 0):
            try:
                active_pool.putconn(conn, close=True)
            except Exception:
                pass
            conn = active_pool.getconn()
        return _PooledConnection(conn, active_pool)
    except (pg_pool.PoolError, psycopg2.Error):
        logger.exception("Database connection error")
        return None
