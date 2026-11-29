"""Deterministic, timezone-aware planner.

The engine is pure: it receives plain data, never touches the database, and
returns an identical plan for identical inputs. That makes the scheduling
behaviour easy to unit-test and safe to recompute on every change.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc


@dataclass(frozen=True)
class EngineTask:
    id: int
    title: str
    due_at: datetime | None
    remaining_minutes: int
    priority: int


@dataclass(frozen=True)
class EngineAvailability:
    weekday: int
    start_time: time
    end_time: time


@dataclass(frozen=True)
class EngineEvent:
    title: str
    recurrence: str
    start_at: datetime | None = None
    end_at: datetime | None = None
    weekday: int | None = None
    start_time: time | None = None
    end_time: time | None = None


@dataclass(frozen=True)
class EngineBlock:
    start_at: datetime
    end_at: datetime
    task_id: int | None = None
    title: str = ""


@dataclass(frozen=True)
class EngineSettings:
    timezone: str = "UTC"
    horizon_days: int = 14
    max_block_minutes: int = 90
    min_block_minutes: int = 25
    break_minutes: int = 10


@dataclass
class PlannedBlock:
    task_id: int | None
    title: str
    start_at: datetime
    end_at: datetime
    kind: str
    reason: str | None = None


@dataclass
class UnscheduledTask:
    task_id: int
    title: str
    remaining_minutes: int
    reason: str
    risk: int


@dataclass
class TaskRisk:
    task_id: int
    title: str
    due_at: datetime | None
    risk: int
    reason: str
    scheduled_minutes: int
    remaining_minutes: int


@dataclass
class PlanResult:
    blocks: list[PlannedBlock] = field(default_factory=list)
    unscheduled: list[UnscheduledTask] = field(default_factory=list)
    risks: list[TaskRisk] = field(default_factory=list)


def _resolve_timezone(name: str | None):
    if not name:
        return UTC
    try:
        return ZoneInfo(name)
    except Exception:
        return UTC


def _merge(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    if not intervals:
        return []
    ordered = sorted(intervals)
    merged = [ordered[0]]
    for start, end in ordered[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


def _subtract(
    intervals: list[tuple[datetime, datetime]],
    block_start: datetime,
    block_end: datetime,
) -> list[tuple[datetime, datetime]]:
    result: list[tuple[datetime, datetime]] = []
    for start, end in intervals:
        if block_end <= start or block_start >= end:
            result.append((start, end))
            continue
        if start < block_start:
            result.append((start, block_start))
        if block_end < end:
            result.append((block_end, end))
    return [(start, end) for start, end in result if end > start]


def _subtract_all(
    intervals: list[tuple[datetime, datetime]],
    blockers: list[tuple[datetime, datetime]],
) -> list[tuple[datetime, datetime]]:
    result = intervals
    for start, end in blockers:
        result = _subtract(result, start, end)
    return result


def _availability_intervals(
    windows: list[EngineAvailability],
    start: datetime,
    end: datetime,
    tz,
) -> list[tuple[datetime, datetime]]:
    result: list[tuple[datetime, datetime]] = []
    day = start.astimezone(tz).date()
    last_day = end.astimezone(tz).date()
    while day <= last_day:
        for window in windows:
            if window.weekday != day.weekday():
                continue
            window_start = datetime.combine(
                day, window.start_time, tzinfo=tz
            ).astimezone(UTC)
            window_end = datetime.combine(
                day, window.end_time, tzinfo=tz
            ).astimezone(UTC)
            if window_end > start and window_start < end:
                result.append((max(window_start, start), min(window_end, end)))
        day += timedelta(days=1)
    return _merge(result)


def _event_intervals(
    events: list[EngineEvent],
    start: datetime,
    end: datetime,
    tz,
) -> list[tuple[datetime, datetime]]:
    result: list[tuple[datetime, datetime]] = []
    for event in events:
        if event.recurrence == "weekly":
            if (
                event.weekday is None
                or event.start_time is None
                or event.end_time is None
            ):
                continue
            day = start.astimezone(tz).date()
            last_day = end.astimezone(tz).date()
            while day <= last_day:
                if day.weekday() == event.weekday:
                    event_start = datetime.combine(
                        day, event.start_time, tzinfo=tz
                    ).astimezone(UTC)
                    event_end = datetime.combine(
                        day, event.end_time, tzinfo=tz
                    ).astimezone(UTC)
                    if event_end > start and event_start < end:
                        result.append(
                            (max(event_start, start), min(event_end, end))
                        )
                day += timedelta(days=1)
        else:
            if event.start_at is None or event.end_at is None:
                continue
            event_start = event.start_at.astimezone(UTC)
            event_end = event.end_at.astimezone(UTC)
            if event_end > start and event_start < end:
                result.append((max(event_start, start), min(event_end, end)))
    return _merge(result)


def _chunk_size(left: int, max_block: int, min_block: int) -> int:
    """Choose the next focus chunk, avoiding tiny leftover remainders."""
    chunk = min(left, max_block)
    remainder = left - chunk
    if 0 < remainder < min_block:
        candidate = (left + 1) // 2
        candidate = min(candidate, max_block)
        if left - candidate < min_block:
            candidate = left - min_block
        if candidate >= min_block:
            chunk = candidate
    return max(1, chunk)


def _first_usable(
    intervals: list[tuple[datetime, datetime]],
    deadline: datetime,
    now: datetime,
    required_minutes: int,
) -> int | None:
    for index, (start, end) in enumerate(intervals):
        if end <= now:
            continue
        if start >= deadline:
            return None
        effective_start = max(start, now)
        effective_end = min(end, deadline)
        if effective_end - effective_start >= timedelta(minutes=required_minutes):
            return index
    return None


def _free_minutes(
    intervals: list[tuple[datetime, datetime]],
    deadline: datetime,
    now: datetime,
) -> int:
    total = 0
    for start, end in intervals:
        effective_start = max(start, now)
        effective_end = min(end, deadline)
        if effective_end > effective_start:
            total += int((effective_end - effective_start).total_seconds() // 60)
    return total


def _place_task(
    task: EngineTask,
    deadline: datetime,
    intervals: list[tuple[datetime, datetime]],
    settings: EngineSettings,
    blocks: list[PlannedBlock],
    now: datetime,
) -> int:
    left = task.remaining_minutes
    placed = 0
    min_block = settings.min_block_minutes
    max_block = settings.max_block_minutes
    break_minutes = settings.break_minutes

    while left > 0:
        required = min(min_block, left)
        index = _first_usable(intervals, deadline, now, required)
        if index is None:
            break

        start, end = intervals[index]
        start = max(start, now)
        end = min(end, deadline)
        room = int((end - start).total_seconds() // 60)
        if room <= 0:
            intervals.pop(index)
            continue

        chunk = min(_chunk_size(left, max_block, min_block), room)
        if chunk < min_block and left > chunk:
            # Too tight for a useful block; a later window may fit.
            intervals.pop(index)
            continue

        block_end = start + timedelta(minutes=chunk)
        blocks.append(
            PlannedBlock(
                task_id=task.id,
                title=task.title,
                start_at=start,
                end_at=block_end,
                kind="focus",
            )
        )
        placed += chunk
        left -= chunk

        cursor = block_end
        if left > 0 and break_minutes > 0:
            break_end = cursor + timedelta(minutes=break_minutes)
            if break_end < end and end - break_end >= timedelta(
                minutes=min(min_block, left)
            ):
                blocks.append(
                    PlannedBlock(
                        task_id=None,
                        title="Break",
                        start_at=cursor,
                        end_at=break_end,
                        kind="break",
                        reason="Recovery between focus blocks",
                    )
                )
                cursor = break_end

        if cursor < end:
            intervals[index] = (cursor, end)
        else:
            intervals.pop(index)

    return placed


class DeterministicPlanner:
    """Balanced planner: 90-minute blocks, 10-minute breaks, 25-minute minimum."""

    def plan(
        self,
        tasks: list[EngineTask],
        availability: list[EngineAvailability],
        events: list[EngineEvent],
        occupied: list[EngineBlock],
        settings: EngineSettings,
        now: datetime,
    ) -> PlanResult:
        tz = _resolve_timezone(settings.timezone)
        now_utc = now.astimezone(UTC)
        horizon_end = now_utc + timedelta(days=settings.horizon_days)

        intervals = _availability_intervals(availability, now_utc, horizon_end, tz)
        intervals = _subtract_all(
            intervals, _event_intervals(events, now_utc, horizon_end, tz)
        )
        intervals = _subtract_all(
            intervals,
            [
                (block.start_at.astimezone(UTC), block.end_at.astimezone(UTC))
                for block in occupied
            ],
        )
        intervals = [
            (max(start, now_utc), end)
            for start, end in intervals
            if end > now_utc
        ]

        ordered = sorted(
            tasks,
            key=lambda task: (
                0 if task.due_at is not None else 1,
                task.due_at.astimezone(UTC)
                if task.due_at is not None
                else horizon_end,
                -task.priority,
                task.id,
            ),
        )

        blocks: list[PlannedBlock] = []
        placed_by_task: dict[int, int] = {}
        for task in ordered:
            if task.remaining_minutes <= 0:
                placed_by_task[task.id] = 0
                continue
            deadline = (
                task.due_at.astimezone(UTC) if task.due_at else horizon_end
            )
            placed_by_task[task.id] = _place_task(
                task, deadline, intervals, settings, blocks, now_utc
            )

        unscheduled: list[UnscheduledTask] = []
        risks: list[TaskRisk] = []
        for task in ordered:
            scheduled = placed_by_task.get(task.id, 0)
            remaining = max(0, task.remaining_minutes - scheduled)
            deadline = (
                task.due_at.astimezone(UTC) if task.due_at else horizon_end
            )
            free = _free_minutes(intervals, deadline, now_utc)

            if remaining > 0:
                risk = 100 if free <= 0 else min(
                    100, round(100 * remaining / (remaining + free))
                )
                reason = (
                    f"{remaining} min still unscheduled; "
                    f"{free} min free before the deadline."
                )
                unscheduled.append(
                    UnscheduledTask(
                        task_id=task.id,
                        title=task.title,
                        remaining_minutes=remaining,
                        reason=reason,
                        risk=risk,
                    )
                )
            else:
                risk = 0
                reason = "Scheduled before the deadline."

            if task.due_at is not None:
                risks.append(
                    TaskRisk(
                        task_id=task.id,
                        title=task.title,
                        due_at=task.due_at,
                        risk=risk,
                        reason=reason,
                        scheduled_minutes=scheduled,
                        remaining_minutes=remaining,
                    )
                )

        blocks.sort(key=lambda block: (block.start_at, block.end_at))
        risks.sort(key=lambda item: (-item.risk, item.due_at or horizon_end, item.task_id))
        return PlanResult(blocks=blocks, unscheduled=unscheduled, risks=risks)
