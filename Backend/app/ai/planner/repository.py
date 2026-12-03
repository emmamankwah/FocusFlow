"""PostgreSQL access for planner data.

Every query is scoped by ``user_id`` so one account can never read or mutate
another account's plan. Connection handling mirrors ``vector_store.py``.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, time

import psycopg2

from app.authentication.settings.db import database_connection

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


def _connect():
    connection = database_connection()
    if connection is None:
        raise ConnectionError("Database connection failed.")
    return connection


@contextmanager
def planner_lock(user_id: int):
    """Serialize recalculation per user across worker processes."""
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_lock(%s, %s)",
                (LOCK_NAMESPACE, user_id),
            )
        yield
    finally:
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_unlock(%s, %s)",
                    (LOCK_NAMESPACE, user_id),
                )
        finally:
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
    fields = [name for name in TASK_FIELDS if name in values]
    if not fields:
        return get_task(user_id, task_id)

    assignments = ", ".join(f"{name} = %s" for name in fields)
    params = [values[name] for name in fields]
    params.extend([user_id, task_id])
    row = _execute(
        f"UPDATE tasks SET {assignments}, updated_at = now() "
        "WHERE user_id = %s AND id = %s RETURNING *",
        tuple(params),
    )
    return dict(row) if row else None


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

            done = task["remaining_minutes"] if minutes is None else min(
                minutes, task["remaining_minutes"]
            )
            remaining = max(0, task["remaining_minutes"] - done)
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
    row = _execute(
        "INSERT INTO fixed_events "
        "(user_id, title, recurrence, start_at, end_at, weekday, start_time, end_time) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (
            user_id,
            values["title"],
            values.get("recurrence", "none"),
            values.get("start_at"),
            values.get("end_at"),
            values.get("weekday"),
            values.get("start_time"),
            values.get("end_time"),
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
    selected = [name for name in fields if name in values]
    if not selected:
        return get_event(user_id, event_id)

    assignments = ", ".join(f"{name} = %s" for name in selected)
    params = [values[name] for name in selected]
    params.extend([user_id, event_id])
    row = _execute(
        f"UPDATE fixed_events SET {assignments}, updated_at = now() "
        "WHERE user_id = %s AND id = %s RETURNING *",
        tuple(params),
    )
    return dict(row) if row else None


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
    return [
        dict(row)
        for row in _fetch_all(
            "SELECT * FROM schedule_blocks "
            "WHERE user_id = %s AND start_at >= %s "
            "AND (locked = TRUE OR status IN ('completed', 'skipped'))",
            (user_id, now),
        )
    ]


def _overlaps(
    cursor,
    user_id: int,
    start_at: datetime,
    end_at: datetime,
    exclude_id: int | None = None,
) -> bool:
    query = (
        "SELECT 1 FROM schedule_blocks "
        "WHERE user_id = %s AND start_at < %s AND end_at > %s"
    )
    params: list = [user_id, end_at, start_at]
    if exclude_id is not None:
        query += " AND id <> %s"
        params.append(exclude_id)
    query += " LIMIT 1"
    cursor.execute(query, tuple(params))
    return cursor.fetchone() is not None


def create_block(user_id: int, values: dict) -> dict:
    connection = _connect()
    try:
        with connection.cursor() as cursor:
            if _overlaps(
                cursor, user_id, values["start_at"], values["end_at"]
            ):
                raise OverlapError("This block overlaps an existing block.")
            cursor.execute(
                "INSERT INTO schedule_blocks "
                "(user_id, task_id, title, start_at, end_at, kind, status, "
                "locked, source, reason) "
                "VALUES (%s, %s, %s, %s, %s, %s, 'planned', TRUE, 'manual', %s) "
                "RETURNING *",
                (
                    user_id,
                    values.get("task_id"),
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

            start_at = values.get("start_at", current["start_at"])
            end_at = values.get("end_at", current["end_at"])
            if end_at <= start_at:
                raise ValueError("endAt must be after startAt.")
            if _overlaps(cursor, user_id, start_at, end_at, exclude_id=block_id):
                raise OverlapError("This block overlaps an existing block.")

            fields = [name for name in ("title", "start_at", "end_at", "kind") if name in values]
            assignments = ", ".join(f"{name} = %s" for name in fields)
            params = [values[name] for name in fields]
            params.extend([user_id, block_id])
            cursor.execute(
                f"UPDATE schedule_blocks SET {assignments}, locked = TRUE, "
                "source = 'manual', updated_at = now() "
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
            used = block_minutes if minutes is None else min(minutes, block_minutes)

            if block["task_id"] is not None:
                cursor.execute(
                    "SELECT remaining_minutes FROM tasks "
                    "WHERE user_id = %s AND id = %s FOR UPDATE",
                    (user_id, block["task_id"]),
                )
                task = cursor.fetchone()
                if task is not None:
                    remaining = max(0, task["remaining_minutes"] - used)
                    cursor.execute(
                        "UPDATE tasks SET remaining_minutes = %s, status = %s, "
                        "updated_at = now() WHERE user_id = %s AND id = %s",
                        (
                            remaining,
                            "done" if remaining == 0 else "in_progress",
                            user_id,
                            block["task_id"],
                        ),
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
    """Return focus completions, excluding break/rest blocks.

    Task completions have no block (``block_id IS NULL``); block completions are
    only counted when the block is a focus block.
    """
    return [
        dict(row)
        for row in _fetch_all(
            "SELECT ch.* FROM completion_history ch "
            "LEFT JOIN schedule_blocks b ON b.id = ch.block_id "
            "WHERE ch.user_id = %s AND ch.created_at >= %s "
            "AND (ch.block_id IS NULL OR b.kind = 'focus') "
            "ORDER BY ch.created_at",
            (user_id, since),
        )
    ]
