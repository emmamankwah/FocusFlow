"""Request and response models for the planner domain."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from pydantic.alias_generators import to_camel

TaskStatus = Literal["open", "scheduled", "in_progress", "done", "archived"]
BlockKind = Literal["focus", "break", "rest"]
BlockStatus = Literal["planned", "completed", "skipped"]
BlockSource = Literal["auto", "manual"]
Recurrence = Literal["none", "weekly"]
Outcome = Literal["completed", "partial", "skipped"]

PG_INT_MAX = 2_147_483_647


def _strip_str(value):
    return value.strip() if isinstance(value, str) else value


StrippedStr = Annotated[str, BeforeValidator(_strip_str)]


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
    )


class TaskIn(ApiModel):
    title: StrippedStr = Field(min_length=1, max_length=200)
    course: StrippedStr | None = Field(default=None, max_length=120)
    due_at: AwareDatetime | None = None
    estimated_minutes: int = Field(default=60, ge=5, le=1440)
    priority: int = Field(default=3, ge=1, le=5)


class TaskUpdate(ApiModel):
    title: StrippedStr | None = Field(default=None, min_length=1, max_length=200)
    course: StrippedStr | None = Field(default=None, max_length=120)
    due_at: AwareDatetime | None = None
    estimated_minutes: int | None = Field(default=None, ge=5, le=1440)
    priority: int | None = Field(default=None, ge=1, le=5)
    status: TaskStatus | None = None


class TaskOut(ApiModel):
    id: int
    title: str
    course: str | None = None
    due_at: datetime | None = None
    estimated_minutes: int
    remaining_minutes: int
    priority: int
    status: TaskStatus
    created_at: datetime
    updated_at: datetime


class AvailabilityWindowIn(ApiModel):
    weekday: int = Field(ge=0, le=6)
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def _check_order(self):
        if self.end_time <= self.start_time:
            raise ValueError("endTime must be after startTime.")
        return self


class AvailabilityWindowOut(ApiModel):
    id: int | None = None
    weekday: int
    start_time: time
    end_time: time


class AvailabilityIn(ApiModel):
    windows: list[AvailabilityWindowIn] = Field(max_length=50)


class AvailabilityOut(ApiModel):
    windows: list[AvailabilityWindowOut]


class TaskListOut(ApiModel):
    tasks: list[TaskOut]


class FixedEventIn(ApiModel):
    title: StrippedStr = Field(min_length=1, max_length=200)
    recurrence: Recurrence = "none"
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    start_time: time | None = None
    end_time: time | None = None

    @model_validator(mode="after")
    def _check_shape(self):
        if self.recurrence == "none":
            if self.start_at is None or self.end_at is None:
                raise ValueError("One-off events need startAt and endAt.")
            if self.end_at <= self.start_at:
                raise ValueError("endAt must be after startAt.")
        else:
            if self.weekday is None or self.start_time is None or self.end_time is None:
                raise ValueError("Weekly events need weekday, startTime and endTime.")
            if self.end_time <= self.start_time:
                raise ValueError("endTime must be after startTime.")
        return self


class FixedEventUpdate(ApiModel):
    title: StrippedStr | None = Field(default=None, min_length=1, max_length=200)
    recurrence: Recurrence | None = None
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    start_time: time | None = None
    end_time: time | None = None


class FixedEventOut(ApiModel):
    id: int
    title: str
    recurrence: Recurrence
    start_at: datetime | None = None
    end_at: datetime | None = None
    weekday: int | None = None
    start_time: time | None = None
    end_time: time | None = None
    created_at: datetime
    updated_at: datetime


class FixedEventListOut(ApiModel):
    events: list[FixedEventOut]


class PlannerSettingsIn(ApiModel):
    timezone: StrippedStr = Field(default="UTC", min_length=1, max_length=64)
    horizon_days: int = Field(default=14, ge=1, le=60)
    max_block_minutes: int = Field(default=90, ge=15, le=240)
    min_block_minutes: int = Field(default=25, ge=5, le=120)
    break_minutes: int = Field(default=10, ge=0, le=60)
    daily_goal_minutes: int = Field(default=240, ge=0, le=1440)
    weekly_goal_minutes: int = Field(default=1500, ge=0, le=10080)

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except Exception as exc:
            raise ValueError(f"Unknown IANA timezone: {value}") from exc
        return value

    @model_validator(mode="after")
    def _check_blocks(self):
        if self.max_block_minutes < self.min_block_minutes:
            raise ValueError("maxBlockMinutes must be >= minBlockMinutes.")
        return self


class PlannerSettingsOut(PlannerSettingsIn):
    pass


class ScheduleBlockOut(ApiModel):
    id: int | None = None
    task_id: int | None = None
    title: str
    start_at: datetime
    end_at: datetime
    kind: BlockKind
    status: BlockStatus
    locked: bool
    source: BlockSource
    reason: str | None = None


class ScheduleBlockCreate(ApiModel):
    title: StrippedStr = Field(min_length=1, max_length=200)
    start_at: AwareDatetime
    end_at: AwareDatetime
    kind: BlockKind = "focus"
    task_id: int | None = Field(default=None, ge=1, le=PG_INT_MAX)

    @model_validator(mode="after")
    def _check_order(self):
        if self.end_at <= self.start_at:
            raise ValueError("endAt must be after startAt.")
        if (self.end_at - self.start_at) > timedelta(hours=24):
            raise ValueError("Block duration must be 24 hours or less.")
        return self


class ScheduleBlockUpdate(ApiModel):
    title: StrippedStr | None = Field(default=None, min_length=1, max_length=200)
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None
    kind: BlockKind | None = None

    @model_validator(mode="after")
    def _check_bounds(self):
        if self.start_at is not None and self.end_at is not None:
            if self.end_at <= self.start_at:
                raise ValueError("endAt must be after startAt.")
            if (self.end_at - self.start_at) > timedelta(hours=24):
                raise ValueError("Block duration must be 24 hours or less.")
        return self


class UnscheduledTaskOut(ApiModel):
    task_id: int
    title: str
    remaining_minutes: int
    reason: str
    risk: int = Field(ge=0, le=100)


class TaskRiskOut(ApiModel):
    task_id: int
    title: str
    due_at: datetime | None = None
    risk: int = Field(ge=0, le=100)
    reason: str
    scheduled_minutes: int
    remaining_minutes: int


class PlanOut(ApiModel):
    blocks: list[ScheduleBlockOut]
    unscheduled: list[UnscheduledTaskOut]
    risks: list[TaskRiskOut]
    generated_at: datetime


class ScheduleOut(ApiModel):
    blocks: list[ScheduleBlockOut]


class ProgressDayOut(ApiModel):
    date: str
    hours: float


class ProgressOut(ApiModel):
    days: list[ProgressDayOut]
    total_hours: float
    average_hours: float


class _CompleteOutcomeIn(ApiModel):
    minutes: int | None = Field(default=None, ge=0, le=1440)
    outcome: Outcome = "completed"

    @model_validator(mode="after")
    def _check_completed_minutes(self):
        if self.outcome == "completed" and self.minutes is not None and self.minutes < 1:
            raise ValueError("minutes must be at least 1 when outcome is 'completed'.")
        return self


class CompleteTaskIn(_CompleteOutcomeIn):
    pass


class CompleteBlockIn(_CompleteOutcomeIn):
    pass
