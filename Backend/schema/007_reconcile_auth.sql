-- Reconcile databases that were provisioned from the pre-id auth schema.
--
-- The original 000_auth.sql used email as the primary key for pending_users
-- and otp_table. The canonical shape uses an integer id primary key with email
-- as a unique key. This migration is idempotent and safe on the live DB, which
-- already matches the canonical shape.

DO $$
BEGIN
    IF to_regclass('public.pending_users') IS NOT NULL THEN
        IF NOT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'pending_users'
              AND column_name = 'id'
        ) THEN
            ALTER TABLE pending_users ADD COLUMN id SERIAL;
        END IF;

        IF NOT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'pending_users'
              AND column_name = 'created_at'
        ) THEN
            ALTER TABLE pending_users
                ADD COLUMN created_at TIMESTAMPTZ NOT NULL DEFAULT now();
        END IF;

        IF NOT EXISTS (
            SELECT 1
            FROM pg_constraint
            WHERE conname = 'pending_users_pkey'
              AND conrelid = 'public.pending_users'::regclass
        ) THEN
            ALTER TABLE pending_users ADD PRIMARY KEY (id);
        END IF;

        IF NOT EXISTS (
            SELECT 1
            FROM pg_constraint
            WHERE conname = 'pending_users_email_key'
              AND conrelid = 'public.pending_users'::regclass
        ) THEN
            ALTER TABLE pending_users ADD CONSTRAINT pending_users_email_key UNIQUE (email);
        END IF;
    END IF;
END $$;

DO $$
BEGIN
    IF to_regclass('public.otp_table') IS NOT NULL THEN
        IF NOT EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'otp_table'
              AND column_name = 'id'
        ) THEN
            ALTER TABLE otp_table ADD COLUMN id SERIAL;
        END IF;

        IF NOT EXISTS (
            SELECT 1
            FROM pg_constraint
            WHERE conname = 'otp_table_pkey'
              AND conrelid = 'public.otp_table'::regclass
        ) THEN
            ALTER TABLE otp_table ADD PRIMARY KEY (id);
        END IF;

        IF NOT EXISTS (
            SELECT 1
            FROM pg_constraint
            WHERE conname = 'otp_table_email_key'
              AND conrelid = 'public.otp_table'::regclass
        ) THEN
            ALTER TABLE otp_table ADD CONSTRAINT otp_table_email_key UNIQUE (email);
        END IF;
    END IF;
END $$;
