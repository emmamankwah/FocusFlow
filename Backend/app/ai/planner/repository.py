"""PostgreSQL access for planner data.

Every query is scoped by ``user_id`` so one account can never read or mutate
another account's plan. Connection handling mirrors ``vector_store.py``.
"""

from __future__ import annotations

import contextvars
import logging
from contextlib import contextmanager
from datetime import datetime, time, timedelta

import psycopg2

from app.authentication.settings.db import database_connection

logger = logging.getLogger(__name__)

LOCK_NAMESPACE = 1179530583

DEFAULT_AVAILABILITY = [
    (0, time(18, 0), time(22, 0)),
    (1, time(18, 0), time(22, 0)),
    (2, time(18, 0), time(22, 0)),
    (3, time(18, 0), time(22, 0)),
    (4, time(18, 0), time(22, 0)),
    (5, time(10, 0), time(18, 0)),
    (6, time(10, 0), time(18, 0)),
]

SETTINGS_FIELDS = (
    "timezone",
    "horizon_days",
    "max_block_minutes",
    "min_block_minutes",
    "break_minutes",
    "daily_goal_minutes",
    "weekly_goal_minutes",
)

TASK_FIELDS = (
    "title",
    "course",
    "due_at",
    "estimated_minutes",
    "remaining_minutes",
    "priority",
    "status",
)


class OverlapError(ValueError):
    """Raised when a manual block would overlap an existing block."""


class ConflictError(ValueError):
    """Raised when a state transition conflicts with the current record state."""


class NotFoundError(LookupError):
    """Raised when a referenced user-owned resource does not exist."""


_active_lock_conn: contextvars.ContextVar[tuple[int, object] | None] = (
    contextvars.ContextVar("planner_active_lock_conn", default=None)
)


class _NonClosingConnection:
    """Proxy reusing an active locked connection without closing it early."""

    def __init__(self, conn) -> None:
        self._conn = conn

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
        return False

    def close(self) -> None:
        # Lifecycle is owned by the outer planner_lock() context manager.
        return None


def _connect():
    active = _active_lock_conn.get()
    if active is not None:
        return _NonClosingConnection(active[1])
    connection = database_connection()
    if connection is None:
        raise ConnectionError("Database connection failed.")
    return connection


@contextmanager
def planner_lock(user_id: int):
    """Serialize recalculation and manual block mutations per user."""
    active = _active_lock_conn.get()
    if active is not None:
        active_user_id, _ = active
        if active_user_id == user_id:
            yield
            return
        raise RuntimeError("Cannot nest planner_lock for a different user.")

    connection = _connect()
    locked = False
    token = None
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '5s'")
            cursor.execute(
                "SELECT pg_advisory_lock(%s, %s)",
                (LOCK_NAMESPACE, user_id),
            )
        connection.commit()
        locked = True
        token = _active_lock_conn.set((user_id, connection))
        yield
    finally:
        if token is not None:
            _active_lock_conn.reset(token)
        if locked:
            try:
                status = getattr(
                    connection, "status", psycopg2.extensions.STATUS_READY
                )
                if status != psycopg2.extensions.STATUS_READY:
                    connection.rollback()
                with connection.cursor() as cursor:
                    cursor.execute("RESET lock_timeout")
                    cursor.execute(
                        "SELECT pg_advisory_unlock(%s, %s)",
                        (LOCK_NAMESPACE, user_id),
                    )
                connection.commit()
            except Exception:
                logger.warning(
                    "Failed to explicitly unlock planner advisory lock for user %s",
                    user_id,
                )
                try:
                    connection.rollback()
                except Exception:
                    pass
                # Never return a connection that may still hold a session-level
                # advisory lock back to the pool.
                raw_conn = getattr(connection, "_conn", None)
                if raw_conn is not None:
                    try:
                        raw_conn.close()
                    except Exception:
                        pass
        else:
            try:
                connection.rollback()
            except Exception:
                pass
        connection.close()


def _fetch_one(query: str, params: tuple):
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchone()
    finally:
        connection.close()


def _fetch_all(query: str, params: tuple):
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()
    finally:
        connection.close()


def _execute(query: str, params: tuple):
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(query, params)
            row = cursor.fetchone() if cursor.description else None
        connection.commit()
        return row
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _delete_planned_blocks_for_task(
    cursor,
    user_id: int,
    task_id: int,
    exclude_block_id: int | None = None,
) -> None:
    """Delete remaining planned blocks attached to a done or archived task."""
    query = (
        "DELETE FROM schedule_blocks "
        "WHERE user_id = %s AND task_id = %s AND status = 'planned'"
    )
    params: list = [user_id, task_id]
    if exclude_block_id is not None:
        query += " AND id <> %s"
        params.append(exclude_block_id)
    cursor.execute(query, tuple(params))


def _require_active_task_for_block(cursor, user_id: int, task_id: int) -> None:
    """Lock and ensure the referenced task exists and is neither done nor archived."""
    cursor.execute(
        "SELECT status FROM tasks WHERE id = %s AND user_id = %s FOR UPDATE",
        (task_id, user_id),
    )
    task = cursor.fetchone()
    if task is None:
        raise NotFoundError("Task not found.")
    if task["status"] in ("done", "archived"):
        raise ConflictError(
            "Cannot attach a planned block to a completed or archived task."
        )


def get_settings(user_id: int) -> dict:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO planner_settings (user_id) VALUES (%s) "
                "ON CONFLICT (user_id) DO NOTHING",
                (user_id,),
            )
            cursor.execute(
                "SELECT * FROM planner_settings WHERE user_id = %s",
                (user_id,),
            )
            row = cursor.fetchone()
        connection.commit()
        return dict(row)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_settings(user_id: int, values: dict) -> dict:
    fields = [name for name in SETTINGS_FIELDS if name in values]
    if not fields:
        return get_settings(user_id)

    assignments = ", ".join(f"{name} = %s" for name in fields)
    params = [values[name] for name in fields]
    params.append(user_id)

    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO planner_settings (user_id) VALUES (%s) "
                "ON CONFLICT (user_id) DO NOTHING",
                (user_id,),
            )
            cursor.execute(
                f"UPDATE planner_settings SET {assignments}, updated_at = now() "
                "WHERE user_id = %s RETURNING *",
                tuple(params),
            )
            row = cursor.fetchone()
        connection.commit()
        return dict(row)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def list_tasks(user_id: int, include_archived: bool = False) -> list[dict]:
    query = "SELECT * FROM tasks WHERE user_id = %s"
    if not include_archived:
        query += " AND status <> 'archived'"
    query += " ORDER BY due_at NULLS LAST, priority DESC, id"
    return [dict(row) for row in _fetch_all(query, (user_id,))]


def get_task(user_id: int, task_id: int) -> dict | None:
    row = _fetch_one(
        "SELECT * FROM tasks WHERE user_id = %s AND id = %s",
        (user_id, task_id),
    )
    return dict(row) if row else None


def create_task(user_id: int, values: dict) -> dict:
    estimated = values["estimated_minutes"]
    row = _execute(
        "INSERT INTO tasks "
        "(user_id, title, course, due_at, estimated_minutes, remaining_minutes, priority) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (
            user_id,
            values["title"],
            values.get("course"),
            values.get("due_at"),
            estimated,
            estimated,
            values.get("priority", 3),
        ),
    )
    return dict(row)


def update_task(user_id: int, task_id: int, values: dict) -> dict | None:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM tasks WHERE user_id = %s AND id = %s FOR UPDATE",
                (user_id, task_id),
            )
            current = cursor.fetchone()
            if current is None:
                connection.rollback()
                return None

            merged = dict(values)
            if "estimated_minutes" in merged:
                completed = max(
                    0,
                    int(current["estimated_minutes"]) - int(current["remaining_minutes"]),
                )
                remaining = max(0, int(merged["estimated_minutes"]) - completed)
                merged["remaining_minutes"] = remaining
                if "status" not in merged:
                    if remaining == 0:
                        merged["status"] = "done"
                    elif current["status"] == "done" and remaining > 0:
                        merged["status"] = "in_progress" if completed > 0 else "open"

            fields = [name for name in TASK_FIELDS if name in merged]
            if not fields:
                connection.rollback()
                return dict(current)

            assignments = ", ".join(f"{name} = %s" for name in fields)
            params = [merged[name] for name in fields]
            params.extend([user_id, task_id])
            cursor.execute(
                f"UPDATE tasks SET {assignments}, updated_at = now() "
                "WHERE user_id = %s AND id = %s RETURNING *",
                tuple(params),
            )
            row = cursor.fetchone()
            if row is not None and row["status"] in ("done", "archived"):
                _delete_planned_blocks_for_task(cursor, user_id, task_id)
        connection.commit()
        return dict(row) if row else None
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def delete_task(user_id: int, task_id: int) -> bool:
    row = _execute(
        "DELETE FROM tasks WHERE user_id = %s AND id = %s RETURNING id",
        (user_id, task_id),
    )
    return row is not None


def complete_task(
    user_id: int,
    task_id: int,
    minutes: int | None,
    outcome: str,
) -> dict | None:
    if outcome == "completed" and minutes is not None and minutes < 1:
        raise ValueError("minutes must be at least 1 when outcome is 'completed'.")
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM tasks WHERE user_id = %s AND id = %s FOR UPDATE",
                (user_id, task_id),
            )
            task = cursor.fetchone()
            if task is None:
                connection.rollback()
                return None

            if task["status"] in ("done", "archived"):
                raise ConflictError("Task is already completed or archived.")

            if outcome == "skipped":
                done = 0
                remaining = int(task["remaining_minutes"])
                status = task["status"]
            else:
                done = (
                    int(task["remaining_minutes"])
                    if minutes is None
                    else min(minutes, int(task["remaining_minutes"]))
                )
                remaining = max(0, int(task["remaining_minutes"]) - done)
                status = "done" if remaining == 0 else "in_progress"

            cursor.execute(
                "UPDATE tasks SET remaining_minutes = %s, status = %s, "
                "updated_at = now() WHERE user_id = %s AND id = %s RETURNING *",
                (remaining, status, user_id, task_id),
            )
            updated = cursor.fetchone()
            cursor.execute(
                "INSERT INTO completion_history "
                "(user_id, task_id, block_id, minutes, outcome) "
                "VALUES (%s, %s, NULL, %s, %s)",
                (user_id, task_id, done, outcome),
            )
            if updated["status"] in ("done", "archived"):
                _delete_planned_blocks_for_task(cursor, user_id, task_id)
        connection.commit()
        return dict(updated)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_availability(user_id: int) -> list[dict]:
    rows = _fetch_all(
        "SELECT * FROM availability_windows WHERE user_id = %s "
        "ORDER BY weekday, start_time",
        (user_id,),
    )
    if rows:
        return [dict(row) for row in rows]
    return [
        {"id": None, "weekday": weekday, "start_time": start, "end_time": end}
        for weekday, start, end in DEFAULT_AVAILABILITY
    ]


def replace_availability(user_id: int, windows: list[dict]) -> list[dict]:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM availability_windows WHERE user_id = %s",
                (user_id,),
            )
            for window in windows:
                cursor.execute(
                    "INSERT INTO availability_windows "
                    "(user_id, weekday, start_time, end_time) "
                    "VALUES (%s, %s, %s, %s)",
                    (
                        user_id,
                        window["weekday"],
                        window["start_time"],
                        window["end_time"],
                    ),
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return get_availability(user_id)


def list_events(user_id: int) -> list[dict]:
    return [
        dict(row)
        for row in _fetch_all(
            "SELECT * FROM fixed_events WHERE user_id = %s ORDER BY id",
            (user_id,),
        )
    ]


def get_event(user_id: int, event_id: int) -> dict | None:
    row = _fetch_one(
        "SELECT * FROM fixed_events WHERE user_id = %s AND id = %s",
        (user_id, event_id),
    )
    return dict(row) if row else None


def create_event(user_id: int, values: dict) -> dict:
    recurrence = values.get("recurrence", "none")
    start_at = None if recurrence == "weekly" else values.get("start_at")
    end_at = None if recurrence == "weekly" else values.get("end_at")
    weekday = values.get("weekday") if recurrence == "weekly" else None
    start_time = values.get("start_time") if recurrence == "weekly" else None
    end_time = values.get("end_time") if recurrence == "weekly" else None
    row = _execute(
        "INSERT INTO fixed_events "
        "(user_id, title, recurrence, start_at, end_at, weekday, start_time, end_time) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (
            user_id,
            values["title"],
            recurrence,
            start_at,
            end_at,
            weekday,
            start_time,
            end_time,
        ),
    )
    return dict(row)


def update_event(user_id: int, event_id: int, values: dict) -> dict | None:
    fields = (
        "title",
        "recurrence",
        "start_at",
        "end_at",
        "weekday",
        "start_time",
        "end_time",
    )
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM fixed_events WHERE user_id = %s AND id = %s FOR UPDATE",
                (user_id, event_id),
            )
            current = cursor.fetchone()
            if current is None:
                connection.rollback()
                return None

            merged = {name: current[name] for name in fields}
            for name in fields:
                if name in values:
                    merged[name] = values[name]

            if merged["recurrence"] == "none":
                if merged["start_at"] is None or merged["end_at"] is None:
                    raise ValueError("One-off events need startAt and endAt.")
                if merged["end_at"] <= merged["start_at"]:
                    raise ValueError("endAt must be after startAt.")
                merged["weekday"] = None
                merged["start_time"] = None
                merged["end_time"] = None
            else:
                if (
                    merged["weekday"] is None
                    or merged["start_time"] is None
                    or merged["end_time"] is None
                ):
                    raise ValueError("Weekly events need weekday, startTime and endTime.")
                if merged["end_time"] <= merged["start_time"]:
                    raise ValueError("endTime must be after startTime.")
                merged["start_at"] = None
                merged["end_at"] = None

            assignments = ", ".join(f"{name} = %s" for name in fields)
            params = [merged[name] for name in fields]
            params.extend([user_id, event_id])
            cursor.execute(
                f"UPDATE fixed_events SET {assignments}, updated_at = now() "
                "WHERE user_id = %s AND id = %s RETURNING *",
                tuple(params),
            )
            row = cursor.fetchone()
        connection.commit()
        return dict(row) if row else None
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def delete_event(user_id: int, event_id: int) -> bool:
    row = _execute(
        "DELETE FROM fixed_events WHERE user_id = %s AND id = %s RETURNING id",
        (user_id, event_id),
    )
    return row is not None


def list_blocks(
    user_id: int,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[dict]:
    query = "SELECT * FROM schedule_blocks WHERE user_id = %s"
    params: list = [user_id]
    if start is not None:
        query += " AND end_at > %s"
        params.append(start)
    if end is not None:
        query += " AND start_at < %s"
        params.append(end)
    query += " ORDER BY start_at, end_at, id"
    return [dict(row) for row in _fetch_all(query, tuple(params))]


def get_block(user_id: int, block_id: int) -> dict | None:
    row = _fetch_one(
        "SELECT * FROM schedule_blocks WHERE user_id = %s AND id = %s",
        (user_id, block_id),
    )
    return dict(row) if row else None


def protected_blocks(user_id: int, now: datetime) -> list[dict]:
    """Return all blocks that recalculation must not overwrite or overlap.

    Includes:
    - Currently in-progress blocks (start_at < now < end_at), regardless of source.
    - Future locked, completed, or skipped blocks (end_at > now).
    """
    return [
        dict(row)
        for row in _fetch_all(
            "SELECT * FROM schedule_blocks "
            "WHERE user_id = %s AND end_at > %s "
            "AND (start_at < %s OR locked = TRUE OR status IN ('completed', 'skipped'))",
            (user_id, now, now),
        )
    ]


def _overlaps(
    cursor,
    user_id: int,
    start_at: datetime,
    end_at: datetime,
    exclude_id: int | None = None,
    *,
    protected_only: bool = False,
) -> bool:
    query = (
        "SELECT 1 FROM schedule_blocks "
        "WHERE user_id = %s AND start_at < %s AND end_at > %s"
    )
    params: list = [user_id, end_at, start_at]
    if protected_only:
        query += (
            " AND (locked = TRUE OR status IN ('completed', 'skipped') "
            "OR (start_at < now() AND end_at > now()))"
        )
    if exclude_id is not None:
        query += " AND id <> %s"
        params.append(exclude_id)
    query += " LIMIT 1"
    cursor.execute(query, tuple(params))
    return cursor.fetchone() is not None


def _clear_overlapping_unlocked_auto_blocks(
    cursor,
    user_id: int,
    start_at: datetime,
    end_at: datetime,
    exclude_id: int | None = None,
) -> None:
    query = (
        "DELETE FROM schedule_blocks "
        "WHERE user_id = %s AND start_at < %s AND end_at > %s "
        "AND locked = FALSE AND source = 'auto' AND status = 'planned' "
        "AND start_at >= now()"
    )
    params: list = [user_id, end_at, start_at]
    if exclude_id is not None:
        query += " AND id <> %s"
        params.append(exclude_id)
    cursor.execute(query, tuple(params))


def create_block(user_id: int, values: dict) -> dict:
    start_at = values["start_at"]
    end_at = values["end_at"]
    if end_at <= start_at:
        raise ValueError("endAt must be after startAt.")
    if (end_at - start_at) > timedelta(hours=24):
        raise ValueError("Block duration must be 24 hours or less.")
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            task_id = values.get("task_id")
            if task_id is not None:
                _require_active_task_for_block(cursor, user_id, task_id)

            if _overlaps(
                cursor,
                user_id,
                values["start_at"],
                values["end_at"],
                protected_only=True,
            ):
                raise OverlapError("This block overlaps an existing protected block.")
            _clear_overlapping_unlocked_auto_blocks(
                cursor, user_id, values["start_at"], values["end_at"]
            )
            cursor.execute(
                "INSERT INTO schedule_blocks "
                "(user_id, task_id, title, start_at, end_at, kind, status, "
                "locked, source, reason) "
                "VALUES (%s, %s, %s, %s, %s, %s, 'planned', TRUE, 'manual', %s) "
                "RETURNING *",
                (
                    user_id,
                    task_id,
                    values["title"],
                    values["start_at"],
                    values["end_at"],
                    values.get("kind", "focus"),
                    values.get("reason"),
                ),
            )
            row = cursor.fetchone()
        connection.commit()
        return dict(row)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def update_block(user_id: int, block_id: int, values: dict) -> dict | None:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM schedule_blocks WHERE user_id = %s AND id = %s "
                "FOR UPDATE",
                (user_id, block_id),
            )
            current = cursor.fetchone()
            if current is None:
                connection.rollback()
                return None

            if current["status"] in ("completed", "skipped"):
                raise ConflictError("Completed or skipped blocks cannot be modified.")

            for candidate_task_id in {
                tid
                for tid in (current["task_id"], values.get("task_id"))
                if tid is not None
            }:
                _require_active_task_for_block(cursor, user_id, candidate_task_id)

            start_at = values.get("start_at", current["start_at"])
            end_at = values.get("end_at", current["end_at"])
            if end_at <= start_at:
                raise ValueError("endAt must be after startAt.")
            if (end_at - start_at) > timedelta(hours=24):
                raise ValueError("Block duration must be 24 hours or less.")
            if _overlaps(
                cursor,
                user_id,
                start_at,
                end_at,
                exclude_id=block_id,
                protected_only=True,
            ):
                raise OverlapError("This block overlaps an existing protected block.")
            _clear_overlapping_unlocked_auto_blocks(
                cursor, user_id, start_at, end_at, exclude_id=block_id
            )

            fields = [
                name for name in ("title", "start_at", "end_at", "kind") if name in values
            ]
            set_clauses = [f"{name} = %s" for name in fields]
            set_clauses.extend(["locked = TRUE", "source = 'manual'", "updated_at = now()"])
            params = [values[name] for name in fields]
            params.extend([user_id, block_id])
            cursor.execute(
                f"UPDATE schedule_blocks SET {', '.join(set_clauses)} "
                "WHERE user_id = %s AND id = %s RETURNING *",
                tuple(params),
            )
            row = cursor.fetchone()
        connection.commit()
        return dict(row)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def delete_block(user_id: int, block_id: int) -> bool:
    row = _execute(
        "DELETE FROM schedule_blocks WHERE user_id = %s AND id = %s RETURNING id",
        (user_id, block_id),
    )
    return row is not None


def complete_block(
    user_id: int,
    block_id: int,
    minutes: int | None,
    outcome: str,
) -> dict | None:
    if outcome == "completed" and minutes is not None and minutes < 1:
        raise ValueError("minutes must be at least 1 when outcome is 'completed'.")
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM schedule_blocks WHERE user_id = %s AND id = %s "
                "FOR UPDATE",
                (user_id, block_id),
            )
            block = cursor.fetchone()
            if block is None:
                connection.rollback()
                return None

            if block["status"] in ("completed", "skipped"):
                raise ConflictError("Block has already been completed or skipped.")

            cursor.execute(
                "UPDATE schedule_blocks SET status = %s, locked = TRUE, "
                "source = 'manual', updated_at = now() "
                "WHERE user_id = %s AND id = %s RETURNING *",
                (outcome if outcome != "partial" else "completed", user_id, block_id),
            )
            updated = cursor.fetchone()

            block_minutes = int(
                (block["end_at"] - block["start_at"]).total_seconds() // 60
            )
            if outcome == "skipped":
                used = 0
            elif outcome == "completed":
                effective_block_minutes = max(1, block_minutes)
                used = (
                    effective_block_minutes
                    if minutes is None
                    else max(1, min(minutes, effective_block_minutes))
                )
            else:
                used = block_minutes if minutes is None else min(minutes, block_minutes)

            if block["task_id"] is not None and used > 0:
                cursor.execute(
                    "SELECT remaining_minutes, status FROM tasks "
                    "WHERE user_id = %s AND id = %s FOR UPDATE",
                    (user_id, block["task_id"]),
                )
                task = cursor.fetchone()
                if task is not None and task["status"] not in ("done", "archived"):
                    remaining = max(0, int(task["remaining_minutes"]) - used)
                    new_status = "done" if remaining == 0 else "in_progress"
                    cursor.execute(
                        "UPDATE tasks SET remaining_minutes = %s, status = %s, "
                        "updated_at = now() WHERE user_id = %s AND id = %s",
                        (
                            remaining,
                            new_status,
                            user_id,
                            block["task_id"],
                        ),
                    )
                    if new_status in ("done", "archived"):
                        _delete_planned_blocks_for_task(
                            cursor,
                            user_id,
                            block["task_id"],
                            exclude_block_id=block_id,
                        )
                elif task is not None and task["status"] in ("done", "archived"):
                    _delete_planned_blocks_for_task(
                        cursor,
                        user_id,
                        block["task_id"],
                        exclude_block_id=block_id,
                    )

            if block["kind"] == "focus":
                cursor.execute(
                    "INSERT INTO completion_history "
                    "(user_id, task_id, block_id, minutes, outcome) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (user_id, block["task_id"], block_id, used, outcome),
                )
        connection.commit()
        return dict(updated)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def replace_auto_blocks(
    user_id: int,
    blocks: list[dict],
    now: datetime,
) -> list[dict]:
    """Replace future automatic blocks, preserving manual and finished ones."""
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "DELETE FROM schedule_blocks WHERE user_id = %s "
                "AND source = 'auto' AND locked = FALSE AND status = 'planned' "
                "AND start_at >= %s",
                (user_id, now),
            )
            inserted = []
            for block in blocks:
                cursor.execute(
                    "INSERT INTO schedule_blocks "
                    "(user_id, task_id, title, start_at, end_at, kind, status, "
                    "locked, source, reason) "
                    "VALUES (%s, %s, %s, %s, %s, %s, 'planned', FALSE, 'auto', %s) "
                    "RETURNING *",
                    (
                        user_id,
                        block["task_id"],
                        block["title"],
                        block["start_at"],
                        block["end_at"],
                        block["kind"],
                        block.get("reason"),
                    ),
                )
                inserted.append(dict(cursor.fetchone()))
        connection.commit()
        return inserted
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def list_completions(user_id: int, since: datetime) -> list[dict]:
    """Return focus completions, excluding break/rest blocks and skipped outcomes.

    Task completions have no block (``block_id IS NULL``); block completions are
    only counted when the block belongs to the same user and is a focus block.
    """
    return [
        dict(row)
        for row in _fetch_all(
            "SELECT ch.* FROM completion_history ch "
            "LEFT JOIN schedule_blocks b "
            "  ON b.id = ch.block_id AND b.user_id = ch.user_id "
            "WHERE ch.user_id = %s AND ch.created_at >= %s "
            "AND ch.outcome <> 'skipped' "
            "AND (ch.block_id IS NULL OR b.kind = 'focus') "
            "ORDER BY ch.created_at",
            (user_id, since),
        )
    ]
