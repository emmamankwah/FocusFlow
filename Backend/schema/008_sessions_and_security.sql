-- Refresh-token session persistence, cross-tenant schedule_blocks FK hardening,
-- and durable PostgreSQL background ingestion jobs.
--
-- Every statement is idempotent so this migration can run safely on both fresh
-- and existing environments.

CREATE TABLE IF NOT EXISTS auth_sessions (
    id BIGSERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    family_id VARCHAR(64) NOT NULL,
    token_hash VARCHAR(64) NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    replaced_by_id BIGINT REFERENCES auth_sessions(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ,
    ip_address VARCHAR(64),
    user_agent VARCHAR(255)
);

CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_active
    ON auth_sessions (user_id, revoked_at);

CREATE INDEX IF NOT EXISTS idx_auth_sessions_family
    ON auth_sessions (family_id);

CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires
    ON auth_sessions (expires_at);

-- Enforce tenant-scoped task references on schedule_blocks so a block can never
-- reference another user's task at the database layer.
DO $$
BEGIN
    IF to_regclass('public.tasks') IS NOT NULL
       AND to_regclass('public.schedule_blocks') IS NOT NULL THEN

        -- Clear any anomalous cross-tenant task_id references before adding FK.
        UPDATE schedule_blocks sb
        SET task_id = NULL
        WHERE sb.task_id IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM tasks t
              WHERE t.id = sb.task_id AND t.user_id = sb.user_id
          );

        IF NOT EXISTS (
            SELECT 1
            FROM pg_constraint
            WHERE conname = 'tasks_user_id_id_key'
              AND conrelid = 'public.tasks'::regclass
        ) THEN
            ALTER TABLE tasks ADD CONSTRAINT tasks_user_id_id_key UNIQUE (user_id, id);
        END IF;

        IF NOT EXISTS (
            SELECT 1
            FROM pg_constraint
            WHERE conname = 'schedule_blocks_user_task_fkey'
              AND conrelid = 'public.schedule_blocks'::regclass
        ) THEN
            ALTER TABLE schedule_blocks
                ADD CONSTRAINT schedule_blocks_user_task_fkey
                FOREIGN KEY (user_id, task_id)
                REFERENCES tasks (user_id, id)
                ON DELETE SET NULL (task_id);
        END IF;
    END IF;
END $$;

-- Durable queue for asynchronous document extraction & embedding jobs.
CREATE TABLE IF NOT EXISTS ingestion_jobs (
    id BIGSERIAL PRIMARY KEY,
    document_id BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    storage_key TEXT,
    status VARCHAR(16) NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 3 CHECK (max_attempts >= 1),
    next_run_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    locked_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_ingestion_jobs_runnable
    ON ingestion_jobs (status, next_run_at)
    WHERE status = 'queued';

CREATE INDEX IF NOT EXISTS idx_ingestion_jobs_document
    ON ingestion_jobs (document_id);
