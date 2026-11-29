-- Planner domain: tasks, weekly availability, fixed events, schedule blocks,
-- completion history, and per-user planner settings.
--
-- Weekdays use ISO numbering: 0 = Monday ... 6 = Sunday. Every statement is
-- idempotent, so this file can be applied to an existing environment safely.

CREATE TABLE IF NOT EXISTS planner_settings (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    timezone VARCHAR(64) NOT NULL DEFAULT 'UTC',
    horizon_days INTEGER NOT NULL DEFAULT 14
        CHECK (horizon_days BETWEEN 1 AND 60),
    max_block_minutes INTEGER NOT NULL DEFAULT 90
        CHECK (max_block_minutes BETWEEN 15 AND 240),
    min_block_minutes INTEGER NOT NULL DEFAULT 25
        CHECK (min_block_minutes BETWEEN 5 AND 120),
    break_minutes INTEGER NOT NULL DEFAULT 10
        CHECK (break_minutes BETWEEN 0 AND 60),
    daily_goal_minutes INTEGER NOT NULL DEFAULT 240
        CHECK (daily_goal_minutes BETWEEN 0 AND 1440),
    weekly_goal_minutes INTEGER NOT NULL DEFAULT 1500
        CHECK (weekly_goal_minutes BETWEEN 0 AND 10080),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (max_block_minutes >= min_block_minutes)
);

CREATE TABLE IF NOT EXISTS tasks (
    id BIGSERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL,
    course VARCHAR(120),
    due_at TIMESTAMPTZ,
    estimated_minutes INTEGER NOT NULL DEFAULT 60
        CHECK (estimated_minutes BETWEEN 5 AND 1440),
    remaining_minutes INTEGER NOT NULL DEFAULT 60
        CHECK (remaining_minutes >= 0),
    priority SMALLINT NOT NULL DEFAULT 3 CHECK (priority BETWEEN 1 AND 5),
    status VARCHAR(16) NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'scheduled', 'in_progress', 'done', 'archived')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_tasks_user_status_due
    ON tasks (user_id, status, due_at);

CREATE TABLE IF NOT EXISTS availability_windows (
    id BIGSERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    weekday SMALLINT NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (end_time > start_time)
);

CREATE INDEX IF NOT EXISTS idx_availability_user
    ON availability_windows (user_id, weekday);

CREATE TABLE IF NOT EXISTS fixed_events (
    id BIGSERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL,
    recurrence VARCHAR(8) NOT NULL DEFAULT 'none'
        CHECK (recurrence IN ('none', 'weekly')),
    start_at TIMESTAMPTZ,
    end_at TIMESTAMPTZ,
    weekday SMALLINT CHECK (weekday BETWEEN 0 AND 6),
    start_time TIME,
    end_time TIME,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (
        (recurrence = 'none'
            AND start_at IS NOT NULL
            AND end_at IS NOT NULL
            AND end_at > start_at)
        OR
        (recurrence = 'weekly'
            AND weekday IS NOT NULL
            AND start_time IS NOT NULL
            AND end_time IS NOT NULL
            AND end_time > start_time)
    )
);

CREATE INDEX IF NOT EXISTS idx_events_user_start
    ON fixed_events (user_id, start_at);

CREATE TABLE IF NOT EXISTS schedule_blocks (
    id BIGSERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    task_id BIGINT REFERENCES tasks(id) ON DELETE SET NULL,
    title VARCHAR(200) NOT NULL,
    start_at TIMESTAMPTZ NOT NULL,
    end_at TIMESTAMPTZ NOT NULL,
    kind VARCHAR(8) NOT NULL DEFAULT 'focus'
        CHECK (kind IN ('focus', 'break', 'rest')),
    status VARCHAR(12) NOT NULL DEFAULT 'planned'
        CHECK (status IN ('planned', 'completed', 'skipped')),
    locked BOOLEAN NOT NULL DEFAULT FALSE,
    source VARCHAR(8) NOT NULL DEFAULT 'auto'
        CHECK (source IN ('auto', 'manual')),
    reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (end_at > start_at)
);

CREATE INDEX IF NOT EXISTS idx_blocks_user_start
    ON schedule_blocks (user_id, start_at);

CREATE INDEX IF NOT EXISTS idx_blocks_user_task
    ON schedule_blocks (user_id, task_id);

CREATE TABLE IF NOT EXISTS completion_history (
    id BIGSERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    task_id BIGINT REFERENCES tasks(id) ON DELETE SET NULL,
    block_id BIGINT REFERENCES schedule_blocks(id) ON DELETE SET NULL,
    minutes INTEGER NOT NULL CHECK (minutes >= 0),
    outcome VARCHAR(12) NOT NULL
        CHECK (outcome IN ('completed', 'partial', 'skipped')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_completion_user_created
    ON completion_history (user_id, created_at DESC);
