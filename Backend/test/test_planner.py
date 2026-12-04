"""Planner engine and route tests.

The engine is pure, so most behaviour is verified without a database. Route
tests override authentication and stub the service layer.
"""

import sys
from contextlib import nullcontext
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from main import app

from app.ai.planner.engine import (
    DeterministicPlanner,
    EngineAvailability,
    EngineBlock,
    EngineEvent,
    EngineSettings,
    EngineTask,
    PlanResult,
)
from app.authentication.security.current_user import get_current_user_id

UTC = timezone.utc


def _settings(**overrides):
    values = {
        "timezone": "UTC",
        "horizon_days": 14,
        "max_block_minutes": 90,
        "min_block_minutes": 25,
        "break_minutes": 10,
    }
    values.update(overrides)
    return EngineSettings(**values)


def _task(task_id, title, due_at=None, minutes=60, priority=3):
    return EngineTask(
        id=task_id,
        title=title,
        due_at=due_at,
        remaining_minutes=minutes,
        priority=priority,
    )


def _window(weekday, start_hour, end_hour):
    return EngineAvailability(
        weekday=weekday,
        start_time=time(start_hour),
        end_time=time(end_hour),
    )


def test_priority_and_deadline_order():
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    tasks = [
        _task(1, "Later", due_at=datetime(2026, 6, 2, 12, 0, tzinfo=UTC), priority=1),
        _task(2, "Urgent", due_at=datetime(2026, 6, 1, 18, 0, tzinfo=UTC), priority=5),
    ]
    result = DeterministicPlanner().plan(
        tasks, [_window(0, 9, 12)], [], [], _settings(), now
    )

    focus = [block for block in result.blocks if block.kind == "focus"]
    assert focus[0].task_id == 2
    assert focus[0].start_at == datetime(2026, 6, 1, 9, 0, tzinfo=UTC)


def test_splits_long_task_with_breaks():
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    result = DeterministicPlanner().plan(
        [_task(1, "Long", minutes=180)],
        [_window(0, 9, 13)],
        [],
        [],
        _settings(),
        now,
    )

    focus = [block for block in result.blocks if block.kind == "focus"]
    breaks = [block for block in result.blocks if block.kind == "break"]
    assert [int((b.end_at - b.start_at).total_seconds() // 60) for b in focus] == [90, 90]
    assert len(breaks) == 1
    assert not result.unscheduled


def test_rebalances_small_remainder():
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    result = DeterministicPlanner().plan(
        [_task(1, "Rebalance", minutes=110)],
        [_window(0, 9, 13)],
        [],
        [],
        _settings(),
        now,
    )

    focus = [block for block in result.blocks if block.kind == "focus"]
    assert [int((b.end_at - b.start_at).total_seconds() // 60) for b in focus] == [55, 55]


def test_respects_fixed_event():
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    event = EngineEvent(
        title="Class",
        recurrence="none",
        start_at=datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
        end_at=datetime(2026, 6, 1, 11, 0, tzinfo=UTC),
    )
    result = DeterministicPlanner().plan(
        [_task(1, "Study")], [_window(0, 9, 12)], [event], [], _settings(), now
    )

    focus = [block for block in result.blocks if block.kind == "focus"]
    assert focus[0].start_at == datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    assert focus[0].end_at == datetime(2026, 6, 1, 10, 0, tzinfo=UTC)


def test_weekly_event_expands():
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    event = EngineEvent(
        title="Weekly class",
        recurrence="weekly",
        weekday=0,
        start_time=time(10, 0),
        end_time=time(11, 0),
    )
    result = DeterministicPlanner().plan(
        [_task(1, "Study")], [_window(0, 9, 12)], [event], [], _settings(), now
    )

    focus = [block for block in result.blocks if block.kind == "focus"]
    assert focus[0].start_at == datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    assert focus[0].end_at == datetime(2026, 6, 1, 10, 0, tzinfo=UTC)


def test_preserves_occupied_blocks():
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    occupied = [
        EngineBlock(
            start_at=datetime(2026, 6, 1, 9, 0, tzinfo=UTC),
            end_at=datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
            title="Locked",
        )
    ]
    result = DeterministicPlanner().plan(
        [_task(1, "Study")], [_window(0, 9, 11)], [], occupied, _settings(), now
    )

    focus = [block for block in result.blocks if block.kind == "focus"]
    assert focus[0].start_at == datetime(2026, 6, 1, 10, 0, tzinfo=UTC)


def test_impossible_deadline_is_unscheduled():
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    result = DeterministicPlanner().plan(
        [_task(1, "Too big", minutes=60)],
        [EngineAvailability(weekday=0, start_time=time(9, 0), end_time=time(9, 20))],
        [],
        [],
        _settings(),
        now,
    )

    assert result.blocks == []
    assert len(result.unscheduled) == 1
    assert result.unscheduled[0].remaining_minutes == 60
    assert result.unscheduled[0].risk >= 50


def test_timezone_offsets_are_applied():
    now = datetime(2026, 6, 1, 0, 0, tzinfo=UTC)
    london = ZoneInfo("Europe/London")
    result = DeterministicPlanner().plan(
        [_task(1, "Evening")],
        [_window(0, 18, 20)],
        [],
        [],
        _settings(timezone="Europe/London"),
        now,
    )

    focus = [block for block in result.blocks if block.kind == "focus"]
    assert focus[0].start_at.astimezone(london).hour == 18
    assert focus[0].start_at.astimezone(UTC) == datetime(2026, 6, 1, 17, 0, tzinfo=UTC)


def test_spring_dst_window():
    now = datetime(2026, 3, 29, 0, 0, tzinfo=UTC)
    result = DeterministicPlanner().plan(
        [_task(1, "DST", minutes=120)],
        [EngineAvailability(weekday=6, start_time=time(1, 0), end_time=time(4, 0))],
        [],
        [],
        _settings(timezone="Europe/London"),
        now,
    )

    focus = [block for block in result.blocks if block.kind == "focus"]
    total = sum(
        int((block.end_at - block.start_at).total_seconds() // 60)
        for block in focus
    )
    assert total == 120
    assert not result.unscheduled


def test_plan_is_deterministic():
    now = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
    tasks = [
        _task(1, "One", minutes=45, priority=2),
        _task(2, "Two", minutes=45, priority=2),
    ]
    planner = DeterministicPlanner()
    first = planner.plan(tasks, [_window(0, 9, 12)], [], [], _settings(), now)
    second = planner.plan(tasks, [_window(0, 9, 12)], [], [], _settings(), now)

    assert [
        (b.task_id, b.start_at, b.end_at, b.kind) for b in first.blocks
    ] == [(b.task_id, b.start_at, b.end_at, b.kind) for b in second.blocks]


def test_service_recalculate_persists_blocks(monkeypatch):
    from app.ai.planner import service

    monkeypatch.setattr(
        service.repo, "planner_lock", lambda user_id: nullcontext()
    )
    monkeypatch.setattr(
        service.repo,
        "get_settings",
        lambda user_id: {
            "timezone": "UTC",
            "horizon_days": 14,
            "max_block_minutes": 90,
            "min_block_minutes": 25,
            "break_minutes": 10,
        },
    )
    monkeypatch.setattr(
        service.repo,
        "list_tasks",
        lambda user_id: [
            {
                "id": 1,
                "title": "Essay",
                "due_at": None,
                "remaining_minutes": 60,
                "priority": 3,
                "status": "open",
            }
        ],
    )
    monkeypatch.setattr(
        service.repo,
        "get_availability",
        lambda user_id: [
            {
                "weekday": weekday,
                "start_time": time(0, 0),
                "end_time": time(23, 59),
            }
            for weekday in range(7)
        ],
    )
    monkeypatch.setattr(service.repo, "list_events", lambda user_id: [])
    monkeypatch.setattr(
        service.repo, "protected_blocks", lambda user_id, now: []
    )

    captured = {}

    def fake_replace(user_id, blocks, now):
        captured["blocks"] = blocks
        return [
            {
                "id": 10,
                "task_id": block["task_id"],
                "title": block["title"],
                "start_at": block["start_at"],
                "end_at": block["end_at"],
                "kind": block["kind"],
                "status": "planned",
                "locked": False,
                "source": "auto",
                "reason": block.get("reason"),
            }
            for block in blocks
        ]

    monkeypatch.setattr(service.repo, "replace_auto_blocks", fake_replace)

    result, persisted = service.recalculate(1)

    assert result.blocks
    assert captured["blocks"]
    assert persisted[0]["id"] == 10
    assert persisted[0]["task_id"] == 1


def test_generate_requires_auth():
    client = TestClient(app)
    response = client.post("/ai/planner/generate", json={})
    assert response.status_code == 401


def test_plan_requires_auth():
    client = TestClient(app)
    response = client.get("/ai/planner/plan")
    assert response.status_code == 401


def test_tasks_require_auth():
    client = TestClient(app)
    assert client.get("/ai/planner/tasks").status_code == 401


def test_generate_with_auth_returns_plan():
    client = TestClient(app)
    now = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    result = PlanResult(
        blocks=[
            mock.Mock(
                task_id=1,
                title="Task",
                start_at=now,
                end_at=now + timedelta(minutes=45),
                kind="focus",
                reason=None,
            )
        ],
        unscheduled=[],
        risks=[],
    )
    persisted = [
        {
            "id": 7,
            "task_id": 1,
            "title": "Task",
            "start_at": now,
            "end_at": now + timedelta(minutes=45),
            "kind": "focus",
            "status": "planned",
            "locked": False,
            "source": "auto",
            "reason": None,
        }
    ]

    app.dependency_overrides[get_current_user_id] = lambda: 1
    try:
        with mock.patch(
            "app.ai.planner.router.service.recalculate",
            return_value=(result, persisted),
        ):
            response = client.post("/ai/planner/generate", json={})
    finally:
        app.dependency_overrides.pop(get_current_user_id, None)

    assert response.status_code == 200
    payload = response.json()
    assert payload["blocks"][0]["id"] == 7
    assert payload["blocks"][0]["taskId"] == 1
