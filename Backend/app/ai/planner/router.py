"""Authenticated planner routes."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated

import psycopg2
from fastapi import APIRouter, Depends, HTTPException, Path, Query

from app.ai.rate_limit import ai_user_rate_limit, planner_user_rate_limit
from app.authentication.security.current_user import get_current_user_id

from . import repository as repo
from . import service
from .engine import PlanResult
from .schemas import (
    PG_INT_MAX,
    AvailabilityIn,
    AvailabilityOut,
    CompleteBlockIn,
    CompleteTaskIn,
    FixedEventIn,
    FixedEventListOut,
    FixedEventOut,
    FixedEventUpdate,
    PlanOut,
    PlannerSettingsIn,
    PlannerSettingsOut,
    ProgressOut,
    ScheduleBlockCreate,
    ScheduleBlockOut,
    ScheduleBlockUpdate,
    ScheduleOut,
    TaskIn,
    TaskListOut,
    TaskOut,
    TaskUpdate,
)

router = APIRouter(tags=["planner"])
logger = logging.getLogger(__name__)
PositivePgId = Annotated[int, Path(ge=1, le=PG_INT_MAX)]

SETTINGS_KEYS = (
    "timezone",
    "horizon_days",
    "max_block_minutes",
    "min_block_minutes",
    "break_minutes",
    "daily_goal_minutes",
    "weekly_goal_minutes",
)


def _run(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except repo.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (repo.OverlapError, repo.ConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ConnectionError as exc:
        raise HTTPException(
            status_code=503, detail="Database connection failed."
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except psycopg2.Error as exc:
        logger.exception("Planner database error")
        raise HTTPException(status_code=503, detail="Database error.") from exc


def _task_json(row: dict) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "course": row["course"],
        "due_at": row["due_at"],
        "estimated_minutes": row["estimated_minutes"],
        "remaining_minutes": row["remaining_minutes"],
        "priority": row["priority"],
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _window_json(row: dict) -> dict:
    return {
        "id": row.get("id"),
        "weekday": row["weekday"],
        "start_time": row["start_time"],
        "end_time": row["end_time"],
    }


def _event_json(row: dict) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "recurrence": row["recurrence"],
        "start_at": row["start_at"],
        "end_at": row["end_at"],
        "weekday": row["weekday"],
        "start_time": row["start_time"],
        "end_time": row["end_time"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _settings_json(row: dict) -> dict:
    return {key: row[key] for key in SETTINGS_KEYS}


def _block_json(row: dict) -> dict:
    return {
        "id": row.get("id"),
        "task_id": row["task_id"],
        "title": row["title"],
        "start_at": row["start_at"],
        "end_at": row["end_at"],
        "kind": row["kind"],
        "status": row["status"],
        "locked": row["locked"],
        "source": row["source"],
        "reason": row["reason"],
    }


def _plan_json(result: PlanResult, persisted: list[dict] | None = None) -> dict:
    if persisted is not None:
        blocks = [_block_json(row) for row in persisted]
    else:
        blocks = [
            {
                "id": None,
                "task_id": block.task_id,
                "title": block.title,
                "start_at": block.start_at,
                "end_at": block.end_at,
                "kind": block.kind,
                "status": "planned",
                "locked": False,
                "source": "auto",
                "reason": block.reason,
            }
            for block in result.blocks
        ]
    return {
        "blocks": blocks,
        "unscheduled": [
            {
                "task_id": item.task_id,
                "title": item.title,
                "remaining_minutes": item.remaining_minutes,
                "reason": item.reason,
                "risk": item.risk,
            }
            for item in result.unscheduled
        ],
        "risks": [
            {
                "task_id": item.task_id,
                "title": item.title,
                "due_at": item.due_at,
                "risk": item.risk,
                "reason": item.reason,
                "scheduled_minutes": item.scheduled_minutes,
                "remaining_minutes": item.remaining_minutes,
            }
            for item in result.risks
        ],
        "generated_at": datetime.now(timezone.utc),
    }


def _require_task(task: dict | None) -> dict:
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    return task


def _require_event(event: dict | None) -> dict:
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found.")
    return event


def _require_block(block: dict | None) -> dict:
    if block is None:
        raise HTTPException(status_code=404, detail="Block not found.")
    return block


@router.get("/settings", response_model=PlannerSettingsOut)
def get_settings(user_id: int = Depends(get_current_user_id)):
    row = _run(service.get_settings, user_id)
    return _settings_json(row)


@router.put("/settings", response_model=PlannerSettingsOut)
def update_settings(
    payload: PlannerSettingsIn,
    user_id: int = Depends(planner_user_rate_limit),
):
    row = _run(service.update_settings, user_id, payload.model_dump())
    return _settings_json(row)


@router.get("/tasks", response_model=TaskListOut)
def list_tasks(user_id: int = Depends(get_current_user_id)):
    rows = _run(service.list_tasks, user_id)
    return {"tasks": [_task_json(row) for row in rows]}


@router.post("/tasks", response_model=TaskOut, status_code=201)
def create_task(payload: TaskIn, user_id: int = Depends(planner_user_rate_limit)):
    row = _run(service.create_task, user_id, payload.model_dump())
    return _task_json(row)


@router.get("/tasks/{task_id}", response_model=TaskOut)
def get_task(task_id: PositivePgId, user_id: int = Depends(get_current_user_id)):
    row = _run(service.get_task, user_id, task_id)
    return _task_json(_require_task(row))


@router.patch("/tasks/{task_id}", response_model=TaskOut)
def update_task(
    task_id: PositivePgId,
    payload: TaskUpdate,
    user_id: int = Depends(planner_user_rate_limit),
):
    values = payload.model_dump(exclude_unset=True)
    row = _run(service.update_task, user_id, task_id, values)
    return _task_json(_require_task(row))


@router.delete("/tasks/{task_id}", status_code=204)
def delete_task(task_id: PositivePgId, user_id: int = Depends(planner_user_rate_limit)):
    deleted = _run(service.delete_task, user_id, task_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Task not found.")
    return None


@router.post("/tasks/{task_id}/complete", response_model=TaskOut)
def complete_task(
    task_id: PositivePgId,
    payload: CompleteTaskIn,
    user_id: int = Depends(planner_user_rate_limit),
):
    row = _run(
        service.complete_task,
        user_id,
        task_id,
        payload.minutes,
        payload.outcome,
    )
    return _task_json(_require_task(row))


@router.get("/availability", response_model=AvailabilityOut)
def get_availability(user_id: int = Depends(get_current_user_id)):
    rows = _run(service.get_availability, user_id)
    return {"windows": [_window_json(row) for row in rows]}


@router.put("/availability", response_model=AvailabilityOut)
def replace_availability(
    payload: AvailabilityIn,
    user_id: int = Depends(planner_user_rate_limit),
):
    windows = [window.model_dump() for window in payload.windows]
    rows = _run(service.replace_availability, user_id, windows)
    return {"windows": [_window_json(row) for row in rows]}


@router.get("/events", response_model=FixedEventListOut)
def list_events(user_id: int = Depends(get_current_user_id)):
    rows = _run(service.list_events, user_id)
    return {"events": [_event_json(row) for row in rows]}


@router.post("/events", response_model=FixedEventOut, status_code=201)
def create_event(
    payload: FixedEventIn,
    user_id: int = Depends(planner_user_rate_limit),
):
    row = _run(service.create_event, user_id, payload.model_dump())
    return _event_json(row)


@router.patch("/events/{event_id}", response_model=FixedEventOut)
def update_event(
    event_id: PositivePgId,
    payload: FixedEventUpdate,
    user_id: int = Depends(planner_user_rate_limit),
):
    values = payload.model_dump(exclude_unset=True)
    row = _run(service.update_event, user_id, event_id, values)
    return _event_json(_require_event(row))


@router.delete("/events/{event_id}", status_code=204)
def delete_event(event_id: PositivePgId, user_id: int = Depends(planner_user_rate_limit)):
    deleted = _run(service.delete_event, user_id, event_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Event not found.")
    return None


def _normalize_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


@router.get("/schedule", response_model=ScheduleOut)
def get_schedule(
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    user_id: int = Depends(get_current_user_id),
):
    start = _normalize_utc(start)
    end = _normalize_utc(end)
    if end is None:
        settings = _run(service.get_settings, user_id)
        horizon_days = int(settings.get("horizon_days") or 14)
        now_utc = datetime.now(timezone.utc)
        span_days = max(15, horizon_days + 1)
        if start is None:
            start = now_utc - timedelta(days=1)
            end = now_utc + timedelta(days=span_days)
        else:
            end = max(now_utc, start) + timedelta(days=span_days)
    rows = _run(service.list_blocks, user_id, start, end)
    return {"blocks": [_block_json(row) for row in rows]}


@router.post("/schedule/blocks", response_model=ScheduleBlockOut, status_code=201)
def create_block(
    payload: ScheduleBlockCreate,
    user_id: int = Depends(planner_user_rate_limit),
):
    row = _run(service.create_block, user_id, payload.model_dump())
    return _block_json(row)


@router.patch("/schedule/blocks/{block_id}", response_model=ScheduleBlockOut)
def update_block(
    block_id: PositivePgId,
    payload: ScheduleBlockUpdate,
    user_id: int = Depends(planner_user_rate_limit),
):
    values = payload.model_dump(exclude_unset=True)
    row = _run(service.update_block, user_id, block_id, values)
    return _block_json(_require_block(row))


@router.delete("/schedule/blocks/{block_id}", status_code=204)
def delete_block(block_id: PositivePgId, user_id: int = Depends(planner_user_rate_limit)):
    deleted = _run(service.delete_block, user_id, block_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Block not found.")
    return None


@router.post(
    "/schedule/blocks/{block_id}/complete",
    response_model=ScheduleBlockOut,
)
def complete_block(
    block_id: PositivePgId,
    payload: CompleteBlockIn,
    user_id: int = Depends(planner_user_rate_limit),
):
    row = _run(
        service.complete_block,
        user_id,
        block_id,
        payload.minutes,
        payload.outcome,
    )
    return _block_json(_require_block(row))


@router.get("/plan", response_model=PlanOut)
def get_plan(user_id: int = Depends(get_current_user_id)):
    result = _run(service.preview, user_id)
    return _plan_json(result)


@router.post("/generate", response_model=PlanOut)
def generate_plan(user_id: int = Depends(ai_user_rate_limit)):
    result, persisted = _run(service.recalculate, user_id)
    return _plan_json(result, persisted)


@router.get("/progress", response_model=ProgressOut)
def get_progress(
    days: int = Query(default=7, ge=1, le=60),
    user_id: int = Depends(get_current_user_id),
):
    return _run(service.progress, user_id, days)
