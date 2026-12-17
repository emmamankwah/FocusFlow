"""Planner orchestration: load data, run the engine, persist, recalculate."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from . import repository as repo
from .engine import (
    DeterministicPlanner,
    EngineAvailability,
    EngineBlock,
    EngineEvent,
    EngineSettings,
    EngineTask,
    PlanResult,
)

UTC = timezone.utc
_planner = DeterministicPlanner()


def _engine_settings(row: dict) -> EngineSettings:
    break_val = row.get("break_minutes")
    return EngineSettings(
        timezone=row.get("timezone") or "UTC",
        horizon_days=int(row["horizon_days"]) if row.get("horizon_days") is not None else 14,
        max_block_minutes=(
            int(row["max_block_minutes"]) if row.get("max_block_minutes") is not None else 90
        ),
        min_block_minutes=(
            int(row["min_block_minutes"]) if row.get("min_block_minutes") is not None else 25
        ),
        break_minutes=int(break_val) if break_val is not None else 10,
    )


def _engine_tasks(rows: list[dict]) -> list[EngineTask]:
    return [
        EngineTask(
            id=row["id"],
            title=row["title"],
            due_at=row["due_at"],
            remaining_minutes=row["remaining_minutes"],
            priority=row["priority"],
        )
        for row in rows
        if row["status"] not in ("done", "archived") and row["remaining_minutes"] > 0
    ]


def _engine_availability(rows: list[dict]) -> list[EngineAvailability]:
    return [
        EngineAvailability(
            weekday=row["weekday"],
            start_time=row["start_time"],
            end_time=row["end_time"],
        )
        for row in rows
    ]


def _engine_events(rows: list[dict]) -> list[EngineEvent]:
    return [
        EngineEvent(
            title=row["title"],
            recurrence=row["recurrence"],
            start_at=row["start_at"],
            end_at=row["end_at"],
            weekday=row["weekday"],
            start_time=row["start_time"],
            end_time=row["end_time"],
        )
        for row in rows
    ]


def _engine_occupied(rows: list[dict]) -> list[EngineBlock]:
    return [
        EngineBlock(
            start_at=row["start_at"],
            end_at=row["end_at"],
            task_id=row["task_id"],
            title=row["title"],
            kind=row.get("kind", "focus"),
            status=row.get("status", "planned"),
        )
        for row in rows
    ]


def _load(user_id: int, now: datetime):
    settings_row = repo.get_settings(user_id)
    settings = _engine_settings(settings_row)
    tasks = _engine_tasks(repo.list_tasks(user_id))
    availability = _engine_availability(repo.get_availability(user_id))
    events = _engine_events(repo.list_events(user_id))
    occupied = _engine_occupied(repo.protected_blocks(user_id, now))
    return settings, tasks, availability, events, occupied


def preview(user_id: int) -> PlanResult:
    now = datetime.now(UTC)
    settings, tasks, availability, events, occupied = _load(user_id, now)
    return _planner.plan(tasks, availability, events, occupied, settings, now)


def _recalculate_unlocked(user_id: int) -> tuple[PlanResult, list[dict]]:
    now = datetime.now(UTC)
    settings, tasks, availability, events, occupied = _load(user_id, now)
    result = _planner.plan(tasks, availability, events, occupied, settings, now)
    blocks = [
        {
            "task_id": block.task_id,
            "title": block.title,
            "start_at": block.start_at,
            "end_at": block.end_at,
            "kind": block.kind,
            "reason": block.reason,
        }
        for block in result.blocks
    ]
    persisted = repo.replace_auto_blocks(user_id, blocks, now)
    return result, persisted


def recalculate(user_id: int) -> tuple[PlanResult, list[dict]]:
    with repo.planner_lock(user_id):
        return _recalculate_unlocked(user_id)


def get_settings(user_id: int) -> dict:
    return repo.get_settings(user_id)


def update_settings(user_id: int, values: dict) -> dict:
    with repo.planner_lock(user_id):
        settings = repo.update_settings(user_id, values)
        _recalculate_unlocked(user_id)
        return settings


def list_tasks(user_id: int) -> list[dict]:
    return repo.list_tasks(user_id)


def get_task(user_id: int, task_id: int) -> dict | None:
    return repo.get_task(user_id, task_id)


def create_task(user_id: int, values: dict) -> dict:
    with repo.planner_lock(user_id):
        task = repo.create_task(user_id, values)
        _recalculate_unlocked(user_id)
        return task


def update_task(user_id: int, task_id: int, values: dict) -> dict | None:
    with repo.planner_lock(user_id):
        task = repo.update_task(user_id, task_id, values)
        if task is not None:
            _recalculate_unlocked(user_id)
        return task


def delete_task(user_id: int, task_id: int) -> bool:
    with repo.planner_lock(user_id):
        deleted = repo.delete_task(user_id, task_id)
        if deleted:
            _recalculate_unlocked(user_id)
        return deleted


def complete_task(
    user_id: int,
    task_id: int,
    minutes: int | None,
    outcome: str,
) -> dict | None:
    with repo.planner_lock(user_id):
        task = repo.complete_task(user_id, task_id, minutes, outcome)
        if task is not None:
            _recalculate_unlocked(user_id)
        return task


def get_availability(user_id: int) -> list[dict]:
    return repo.get_availability(user_id)


def replace_availability(user_id: int, windows: list[dict]) -> list[dict]:
    with repo.planner_lock(user_id):
        availability = repo.replace_availability(user_id, windows)
        _recalculate_unlocked(user_id)
        return availability


def list_events(user_id: int) -> list[dict]:
    return repo.list_events(user_id)


def get_event(user_id: int, event_id: int) -> dict | None:
    return repo.get_event(user_id, event_id)


def create_event(user_id: int, values: dict) -> dict:
    with repo.planner_lock(user_id):
        event = repo.create_event(user_id, values)
        _recalculate_unlocked(user_id)
        return event


def update_event(user_id: int, event_id: int, values: dict) -> dict | None:
    with repo.planner_lock(user_id):
        event = repo.update_event(user_id, event_id, values)
        if event is not None:
            _recalculate_unlocked(user_id)
        return event


def delete_event(user_id: int, event_id: int) -> bool:
    with repo.planner_lock(user_id):
        deleted = repo.delete_event(user_id, event_id)
        if deleted:
            _recalculate_unlocked(user_id)
        return deleted


def list_blocks(
    user_id: int,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[dict]:
    return repo.list_blocks(user_id, start, end)


def create_block(user_id: int, values: dict) -> dict:
    with repo.planner_lock(user_id):
        block = repo.create_block(user_id, values)
        _recalculate_unlocked(user_id)
        return block


def update_block(user_id: int, block_id: int, values: dict) -> dict | None:
    with repo.planner_lock(user_id):
        block = repo.update_block(user_id, block_id, values)
        if block is not None:
            _recalculate_unlocked(user_id)
        return block


def delete_block(user_id: int, block_id: int) -> bool:
    with repo.planner_lock(user_id):
        deleted = repo.delete_block(user_id, block_id)
        if deleted:
            _recalculate_unlocked(user_id)
        return deleted


def complete_block(
    user_id: int,
    block_id: int,
    minutes: int | None,
    outcome: str,
) -> dict | None:
    with repo.planner_lock(user_id):
        block = repo.complete_block(user_id, block_id, minutes, outcome)
        if block is not None:
            _recalculate_unlocked(user_id)
        return block


def progress(user_id: int, days: int = 7) -> dict:
    settings = repo.get_settings(user_id)
    timezone_name = settings.get("timezone") or "UTC"
    try:
        tz = ZoneInfo(timezone_name)
    except Exception:
        tz = UTC

    now = datetime.now(UTC)
    today = now.astimezone(tz).date()
    start_day = today - timedelta(days=days - 1)
    since = datetime.combine(start_day, time(0, 0), tzinfo=tz).astimezone(UTC)

    rows = repo.list_completions(user_id, since)
    buckets: dict[str, int] = {}
    for row in rows:
        local_day = row["created_at"].astimezone(tz).date().isoformat()
        buckets[local_day] = buckets.get(local_day, 0) + int(row["minutes"])

    series = []
    for offset in range(days - 1, -1, -1):
        day = (today - timedelta(days=offset)).isoformat()
        series.append({"date": day, "hours": round(buckets.get(day, 0) / 60, 2)})

    total = round(sum(item["hours"] for item in series), 2)
    average = round(total / days, 2) if days else 0.0
    return {"days": series, "total_hours": total, "average_hours": average}


def build_context(user_id: int) -> str:
    settings = repo.get_settings(user_id)
    tasks = repo.list_tasks(user_id)
    result = preview(user_id)

    lines = [f"Timezone: {settings.get('timezone') or 'UTC'}"]
    open_tasks = [task for task in tasks if task["status"] not in ("done", "archived")]
    if open_tasks:
        lines.append("")
        lines.append("Remaining tasks:")
        for task in open_tasks[:12]:
            due = task["due_at"].isoformat() if task["due_at"] else "no due date"
            lines.append(
                f"- {task['title']} ({task['remaining_minutes']} min, "
                f"priority {task['priority']}, due {due})"
            )

    if result.risks:
        lines.append("")
        lines.append("Deadline risk:")
        for risk in result.risks[:6]:
            due = risk.due_at.isoformat() if risk.due_at else "no due date"
            lines.append(f"- {risk.title}: due {due}, {risk.risk}% risk. {risk.reason}")

    if result.blocks:
        lines.append("")
        lines.append("Upcoming blocks:")
        for block in result.blocks[:8]:
            lines.append(
                f"- {block.start_at.isoformat()} to {block.end_at.isoformat()}: "
                f"{block.title} ({block.kind})"
            )

    return "\n".join(lines)[:4000]
