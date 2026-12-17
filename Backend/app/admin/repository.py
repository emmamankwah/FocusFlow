"""PostgreSQL read-only analytics aggregations for the Admin dashboard."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import redis
from psycopg2.extras import RealDictCursor

from app.ai.rag import config as rag_config
from app.ai.response_cache import response_cache
from app.authentication.repository.authentication.user_repo import (
    _admin_emails,
    resolve_effective_role,
)
from app.authentication.settings.db import database_connection

UTC = timezone.utc


def _connect():
    conn = database_connection()
    if conn is None:
        raise ConnectionError("Database connection failed.")
    return conn


def _check_redis_health() -> str:
    import os

    url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    try:
        client = redis.Redis.from_url(
            url,
            socket_connect_timeout=1,
            socket_timeout=1,
        )
        try:
            return "ok" if client.ping() else "degraded"
        finally:
            client.close()
    except Exception:
        return "unavailable"


def get_platform_analytics(days: int = 14) -> dict:
    """Aggregate live platform-wide user, planner, RAG, worker, and health stats."""
    safe_days = max(7, min(90, int(days)))
    now = datetime.now(UTC)
    today = now.date()
    start_day = today - timedelta(days=safe_days - 1)
    since_trend = datetime.combine(start_day, datetime.min.time(), tzinfo=UTC)
    since_7d = now - timedelta(days=7)
    since_30d = now - timedelta(days=30)

    admin_emails = sorted(_admin_emails())
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # --- User & session KPIs ---
            cur.execute(
                """
                SELECT
                    COUNT(*)::int AS total_users,
                    COUNT(*) FILTER (
                        WHERE LOWER(TRIM(COALESCE(role, 'user'))) = 'admin'
                           OR LOWER(TRIM(email)) = ANY(%s::text[])
                    )::int AS admin_count,
                    COUNT(*) FILTER (WHERE created_at >= %s)::int AS new_users_7d,
                    COUNT(*) FILTER (WHERE created_at >= %s)::int AS new_users_30d
                FROM users
                """,
                (admin_emails, since_7d, since_30d),
            )
            user_stats = dict(cur.fetchone() or {})

            cur.execute(
                """
                SELECT COUNT(*)::int AS pending_registrations
                FROM pending_users
                WHERE created_at > now() - interval '30 minutes'
                """
            )
            pending_count = int((cur.fetchone() or {}).get("pending_registrations") or 0)

            cur.execute(
                """
                SELECT COUNT(*)::int AS active_sessions
                FROM auth_sessions
                WHERE revoked_at IS NULL AND expires_at > now()
                """
            )
            active_sessions = int((cur.fetchone() or {}).get("active_sessions") or 0)

            cur.execute(
                """
                SELECT COALESCE(user_type, 'other') AS user_type, COUNT(*)::int AS count
                FROM users
                GROUP BY COALESCE(user_type, 'other')
                ORDER BY count DESC
                """
            )
            users_by_type = [
                {"userType": r["user_type"], "count": int(r["count"])}
                for r in cur.fetchall()
            ]

            # --- Planner KPIs ---
            cur.execute(
                """
                SELECT
                    COUNT(*)::int AS total_tasks,
                    COUNT(*) FILTER (WHERE status = 'done')::int AS completed_tasks
                FROM tasks
                """
            )
            task_stats = dict(cur.fetchone() or {})

            cur.execute(
                """
                SELECT status, COUNT(*)::int AS count
                FROM tasks
                GROUP BY status
                ORDER BY count DESC
                """
            )
            tasks_by_status = [
                {"status": r["status"], "count": int(r["count"])}
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT
                    COUNT(*)::int AS total_blocks,
                    COUNT(*) FILTER (WHERE status = 'completed')::int AS completed_blocks,
                    COUNT(*) FILTER (WHERE status = 'planned')::int AS planned_blocks,
                    COUNT(*) FILTER (WHERE status = 'skipped')::int AS skipped_blocks
                FROM schedule_blocks
                """
            )
            block_stats = dict(cur.fetchone() or {})

            cur.execute(
                """
                SELECT kind, COUNT(*)::int AS count
                FROM schedule_blocks
                GROUP BY kind
                ORDER BY count DESC
                """
            )
            blocks_by_kind = [
                {"kind": r["kind"], "count": int(r["count"])}
                for r in cur.fetchall()
            ]

            cur.execute(
                """
                SELECT
                    COALESCE(SUM(minutes), 0)::int AS total_minutes,
                    COALESCE(SUM(minutes) FILTER (WHERE created_at >= %s), 0)::int AS minutes_7d
                FROM completion_history
                """,
                (since_7d,),
            )
            completion_stats = dict(cur.fetchone() or {})

            # --- RAG & Ingestion Worker KPIs ---
            cur.execute(
                """
                SELECT
                    COUNT(*)::int AS total_documents,
                    COUNT(*) FILTER (WHERE status = 'ready')::int AS ready_documents,
                    COUNT(*) FILTER (WHERE status = 'processing')::int AS processing_documents,
                    COUNT(*) FILTER (WHERE status = 'failed')::int AS failed_documents,
                    COALESCE(SUM(size_bytes), 0)::bigint AS total_bytes
                FROM documents
                """
            )
            doc_stats = dict(cur.fetchone() or {})

            cur.execute("SELECT COUNT(*)::int AS total_chunks FROM document_chunks")
            total_chunks = int((cur.fetchone() or {}).get("total_chunks") or 0)

            cur.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE status = 'queued')::int AS queued,
                    COUNT(*) FILTER (WHERE status = 'running')::int AS running,
                    COUNT(*) FILTER (WHERE status = 'succeeded')::int AS succeeded,
                    COUNT(*) FILTER (WHERE status = 'failed')::int AS failed
                FROM ingestion_jobs
                """
            )
            job_stats = dict(cur.fetchone() or {})

            # --- Daily trend (signups, focus hours, completed blocks) ---
            cur.execute(
                """
                SELECT DATE(created_at AT TIME ZONE 'UTC') AS day, COUNT(*)::int AS count
                FROM users
                WHERE created_at >= %s
                GROUP BY day
                """,
                (since_trend,),
            )
            signups_by_day = {r["day"].isoformat(): int(r["count"]) for r in cur.fetchall()}

            cur.execute(
                """
                SELECT DATE(created_at AT TIME ZONE 'UTC') AS day, COALESCE(SUM(minutes), 0)::int AS mins
                FROM completion_history
                WHERE created_at >= %s
                GROUP BY day
                """,
                (since_trend,),
            )
            focus_by_day = {r["day"].isoformat(): int(r["mins"]) for r in cur.fetchall()}

            cur.execute(
                """
                SELECT DATE(updated_at AT TIME ZONE 'UTC') AS day, COUNT(*)::int AS count
                FROM schedule_blocks
                WHERE status = 'completed' AND updated_at >= %s
                GROUP BY day
                """,
                (since_trend,),
            )
            completed_blocks_by_day = {r["day"].isoformat(): int(r["count"]) for r in cur.fetchall()}

            daily_trend = []
            for offset in range(safe_days - 1, -1, -1):
                day_str = (today - timedelta(days=offset)).isoformat()
                daily_trend.append(
                    {
                        "date": day_str,
                        "signups": signups_by_day.get(day_str, 0),
                        "focusHours": round(focus_by_day.get(day_str, 0) / 60.0, 2),
                        "completedBlocks": completed_blocks_by_day.get(day_str, 0),
                    }
                )

            # --- Recent users overview (never exposes password hashes) ---
            cur.execute(
                """
                SELECT
                    u.id,
                    u.first_name,
                    u.last_name,
                    u.username,
                    u.email,
                    COALESCE(u.user_type, 'other') AS user_type,
                    COALESCE(u.role, 'user') AS role,
                    u.created_at,
                    COALESCE(t.task_count, 0)::int AS task_count,
                    COALESCE(t.done_count, 0)::int AS completed_task_count,
                    COALESCE(d.doc_count, 0)::int AS document_count,
                    COALESCE(s.session_count, 0)::int AS active_sessions
                FROM users u
                LEFT JOIN (
                    SELECT
                        user_id,
                        COUNT(*) AS task_count,
                        COUNT(*) FILTER (WHERE status = 'done') AS done_count
                    FROM tasks
                    GROUP BY user_id
                ) t ON t.user_id = u.id
                LEFT JOIN (
                    SELECT user_id, COUNT(*) AS doc_count
                    FROM documents
                    GROUP BY user_id
                ) d ON d.user_id = u.id
                LEFT JOIN (
                    SELECT user_id, COUNT(*) AS session_count
                    FROM auth_sessions
                    WHERE revoked_at IS NULL AND expires_at > now()
                    GROUP BY user_id
                ) s ON s.user_id = u.id
                ORDER BY u.created_at DESC, u.id DESC
                LIMIT 25
                """
            )
            recent_users = []
            for row in cur.fetchall():
                item = dict(row)
                recent_users.append(
                    {
                        "id": int(item["id"]),
                        "firstName": item["first_name"],
                        "lastName": item["last_name"],
                        "username": item["username"],
                        "email": item["email"],
                        "userType": item["user_type"],
                        "role": resolve_effective_role(item),
                        "createdAt": item["created_at"].isoformat() if item.get("created_at") else None,
                        "taskCount": int(item["task_count"]),
                        "completedTaskCount": int(item["completed_task_count"]),
                        "documentCount": int(item["document_count"]),
                        "activeSessions": int(item["active_sessions"]),
                    }
                )
    finally:
        conn.close()

    total_tasks = int(task_stats.get("total_tasks") or 0)
    completed_tasks = int(task_stats.get("completed_tasks") or 0)
    completion_rate = round((completed_tasks / total_tasks) * 100, 1) if total_tasks > 0 else 0.0
    cache_stats = response_cache.stats()

    return {
        "generatedAt": now.isoformat(),
        "windowDays": safe_days,
        "overview": {
            "totalUsers": int(user_stats.get("total_users") or 0),
            "adminCount": int(user_stats.get("admin_count") or 0),
            "pendingRegistrations": pending_count,
            "activeSessions": active_sessions,
            "newUsersLast7d": int(user_stats.get("new_users_7d") or 0),
            "newUsersLast30d": int(user_stats.get("new_users_30d") or 0),
            "totalTasks": total_tasks,
            "completedTasks": completed_tasks,
            "taskCompletionRate": completion_rate,
            "totalBlocks": int(block_stats.get("total_blocks") or 0),
            "completedBlocks": int(block_stats.get("completed_blocks") or 0),
            "plannedBlocks": int(block_stats.get("planned_blocks") or 0),
            "skippedBlocks": int(block_stats.get("skipped_blocks") or 0),
            "totalFocusHours": round(int(completion_stats.get("total_minutes") or 0) / 60.0, 1),
            "focusHoursLast7d": round(int(completion_stats.get("minutes_7d") or 0) / 60.0, 1),
            "totalDocuments": int(doc_stats.get("total_documents") or 0),
            "readyDocuments": int(doc_stats.get("ready_documents") or 0),
            "processingDocuments": int(doc_stats.get("processing_documents") or 0),
            "failedDocuments": int(doc_stats.get("failed_documents") or 0),
            "totalChunks": total_chunks,
            "totalDocumentBytes": int(doc_stats.get("total_bytes") or 0),
            "uploadsEnabled": rag_config.uploads_enabled(),
        },
        "usersByType": users_by_type,
        "tasksByStatus": tasks_by_status,
        "blocksByKind": blocks_by_kind,
        "ingestionJobs": {
            "queued": int(job_stats.get("queued") or 0),
            "running": int(job_stats.get("running") or 0),
            "succeeded": int(job_stats.get("succeeded") or 0),
            "failed": int(job_stats.get("failed") or 0),
        },
        "dailyTrend": daily_trend,
        "recentUsers": recent_users,
        "systemHealth": {
            "postgres": "ok",
            "redis": _check_redis_health(),
            "uploadsEnabled": rag_config.uploads_enabled(),
            "cacheEntries": int(cache_stats.get("entries", 0)),
            "cacheHits": int(cache_stats.get("hits", 0)),
            "cacheMisses": int(cache_stats.get("misses", 0)),
        },
    }
