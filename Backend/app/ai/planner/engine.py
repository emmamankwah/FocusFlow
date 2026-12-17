"""Deterministic, timezone-aware planner.

The engine is pure: it receives plain data, never touches the database, and
returns an identical plan for identical inputs. That makes the scheduling
behaviour easy to unit-test and safe to recompute on every change.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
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
    kind: str = "focus"
    status: str = "planned"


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


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _merge(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    valid = [(s, e) for s, e in intervals if e > s]
    if not valid:
        return []
    ordered = sorted(valid)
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


def _day_offset_segments(
    day: date, tz
) -> list[tuple[datetime, datetime, timedelta]]:
    """Return constant-UTC-offset segments covering ``day`` in ``tz``.

    Using exact offset segments ensures weekly local wall-clock intervals handle
    both fall-back repeated hours (fold=0 and fold=1) and spring-forward gaps.
    """
    approx_midnight = datetime.combine(day, time(0, 0), tzinfo=UTC)
    lo = approx_midnight - timedelta(hours=18)
    hi = approx_midnight + timedelta(hours=42)
    off_lo = lo.astimezone(tz).utcoffset() or timedelta(0)
    off_hi = hi.astimezone(tz).utcoffset() or timedelta(0)
    if off_lo == off_hi:
        return [(lo, hi, off_lo)]

    left = 0
    right = int((hi - lo).total_seconds())
    while right - left > 1:
        mid = (left + right) // 2
        if (lo + timedelta(seconds=mid)).astimezone(tz).utcoffset() == off_lo:
            left = mid
        else:
            right = mid
    transition = lo + timedelta(seconds=right)
    return [(lo, transition, off_lo), (transition, hi, off_hi)]


def _expand_weekly_specs(
    specs: list[tuple[int, time, time]],
    start: datetime,
    end: datetime,
    tz,
) -> list[tuple[datetime, datetime]]:
    if not specs or end <= start:
        return []
    result: list[tuple[datetime, datetime]] = []
    segments_cache: dict[date, list[tuple[datetime, datetime, timedelta]]] = {}
    day = start.astimezone(tz).date()
    last_day = end.astimezone(tz).date()
    while day <= last_day:
        weekday = day.weekday()
        day_specs = [
            (s_time, e_time)
            for spec_day, s_time, e_time in specs
            if spec_day == weekday and e_time > s_time
        ]
        if day_specs:
            segments = segments_cache.get(day)
            if segments is None:
                segments = _day_offset_segments(day, tz)
                segments_cache[day] = segments
            for start_time, end_time in day_specs:
                naive_start = datetime.combine(day, start_time)
                naive_end = datetime.combine(day, end_time)
                for seg_start, seg_end, offset in segments:
                    utc_start = max(
                        seg_start,
                        (naive_start - offset).replace(tzinfo=UTC),
                        start,
                    )
                    utc_end = min(
                        seg_end,
                        (naive_end - offset).replace(tzinfo=UTC),
                        end,
                    )
                    if utc_end > utc_start:
                        result.append((utc_start, utc_end))
        day += timedelta(days=1)
    return _merge(result)


def _availability_intervals(
    windows: list[EngineAvailability],
    start: datetime,
    end: datetime,
    tz,
) -> list[tuple[datetime, datetime]]:
    return _expand_weekly_specs(
        [(w.weekday, w.start_time, w.end_time) for w in windows],
        start,
        end,
        tz,
    )


def _event_intervals(
    events: list[EngineEvent],
    start: datetime,
    end: datetime,
    tz,
) -> list[tuple[datetime, datetime]]:
    weekly_specs: list[tuple[int, time, time]] = []
    result: list[tuple[datetime, datetime]] = []
    for event in events:
        if event.recurrence == "weekly":
            if (
                event.weekday is None
                or event.start_time is None
                or event.end_time is None
            ):
                continue
            weekly_specs.append((event.weekday, event.start_time, event.end_time))
        else:
            if event.start_at is None or event.end_at is None:
                continue
            event_start = _to_utc(event.start_at)
            event_end = _to_utc(event.end_at)
            if event_end <= event_start:
                continue
            clamped_start = max(event_start, start)
            clamped_end = min(event_end, end)
            if clamped_end > clamped_start:
                result.append((clamped_start, clamped_end))
    if weekly_specs:
        result.extend(_expand_weekly_specs(weekly_specs, start, end, tz))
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
    start_index: int = 0,
) -> int | None:
    for index in range(start_index, len(intervals)):
        start, end = intervals[index]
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
    remaining_to_place: int,
    deadline: datetime,
    intervals: list[tuple[datetime, datetime]],
    settings: EngineSettings,
    blocks: list[PlannedBlock],
    now: datetime,
) -> int:
    left = remaining_to_place
    placed = 0
    min_block = settings.min_block_minutes
    max_block = settings.max_block_minutes
    break_minutes = settings.break_minutes
    search_index = 0

    while left > 0:
        required = min(min_block, left)
        index = _first_usable(intervals, deadline, now, required, search_index)
        if index is None:
            break

        orig_start, orig_end = intervals[index]
        start = max(orig_start, now)
        effective_end = min(orig_end, deadline)
        room = int((effective_end - start).total_seconds() // 60)
        if room <= 0:
            search_index = index + 1
            continue

        chunk = min(_chunk_size(left, max_block, min_block), room)
        if chunk < min_block and left > chunk:
            # Too tight for this task; leave the interval intact for smaller tasks.
            search_index = index + 1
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
            if break_end < effective_end and effective_end - break_end >= timedelta(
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

        # Subtract only the actually scheduled slice [start, cursor), preserving
        # any pre-now prefix or post-deadline tail for other tasks.
        updated = _subtract([intervals[index]], start, cursor)
        intervals[index : index + 1] = updated
        search_index = index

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
        now_utc = _to_utc(now)
        horizon_end = now_utc + timedelta(days=settings.horizon_days)

        intervals = _availability_intervals(availability, now_utc, horizon_end, tz)
        intervals = _subtract_all(
            intervals, _event_intervals(events, now_utc, horizon_end, tz)
        )
        intervals = _subtract_all(
            intervals,
            [
                (_to_utc(block.start_at), _to_utc(block.end_at))
                for block in occupied
            ],
        )
        intervals = [
            (max(start, now_utc), end)
            for start, end in intervals
            if end > now_utc
        ]

        # Credit any already-planned future/in-progress protected focus blocks
        # scheduled BEFORE task.due_at against remaining_minutes so manual
        # blocks are not double-scheduled, while post-deadline manual blocks do
        # not falsely reduce deadline risk to zero.
        due_by_task_id = {
            task.id: (_to_utc(task.due_at) if task.due_at is not None else None)
            for task in tasks
        }
        pre_scheduled_by_task: dict[int, int] = {}
        for block in occupied:
            if (
                block.task_id is not None
                and block.kind == "focus"
                and block.status == "planned"
            ):
                b_start = max(_to_utc(block.start_at), now_utc)
                b_end = _to_utc(block.end_at)
                due_utc = due_by_task_id.get(block.task_id)
                if due_utc is not None:
                    b_end = min(b_end, due_utc)
                if b_end > b_start:
                    mins = int((b_end - b_start).total_seconds() // 60)
                    pre_scheduled_by_task[block.task_id] = (
                        pre_scheduled_by_task.get(block.task_id, 0) + mins
                    )

        ordered = sorted(
            tasks,
            key=lambda task: (
                0 if task.due_at is not None else 1,
                _to_utc(task.due_at) if task.due_at is not None else horizon_end,
                -task.priority,
                task.id,
            ),
        )

        blocks: list[PlannedBlock] = []
        placed_by_task: dict[int, int] = {}
        for task in ordered:
            already_planned = pre_scheduled_by_task.get(task.id, 0)
            to_place = max(0, task.remaining_minutes - already_planned)
            if to_place <= 0:
                placed_by_task[task.id] = 0
                continue
            deadline = (
                min(_to_utc(task.due_at), horizon_end)
                if task.due_at
                else horizon_end
            )
            placed_by_task[task.id] = _place_task(
                task, to_place, deadline, intervals, settings, blocks, now_utc
            )

        unscheduled: list[UnscheduledTask] = []
        risks: list[TaskRisk] = []
        for task in ordered:
            pre_planned = pre_scheduled_by_task.get(task.id, 0)
            scheduled = min(
                task.remaining_minutes,
                placed_by_task.get(task.id, 0) + pre_planned,
            )
            remaining = max(0, task.remaining_minutes - scheduled)
            due_utc = _to_utc(task.due_at) if task.due_at else None
            deadline = due_utc if due_utc is not None else horizon_end
            free = _free_minutes(intervals, min(deadline, horizon_end), now_utc)

            if remaining > 0:
                if due_utc is not None and due_utc > horizon_end:
                    # Task is due past the current planning horizon; do not
                    # misreport it as 100% overdue simply because the horizon ends early.
                    risk = 0 if free >= remaining else min(
                        40, round(40 * remaining / max(1, remaining + free))
                    )
                    reason = (
                        f"{remaining} min remaining; due beyond the "
                        f"{settings.horizon_days}-day planning horizon."
                    )
                else:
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
