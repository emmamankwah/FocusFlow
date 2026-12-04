# Developer handoff

Last verified: 2026-12-04. This file records the current local verification state; running processes and service availability may change. General setup and migration instructions are in [README.md](README.md) and [Backend/README.md](Backend/README.md).

## Project layout

- `Backend/` contains the FastAPI API, PostgreSQL repositories, migrations, and backend tests.
- `Frontend/` contains the React/Vite client. During development, Vite proxies API requests to `http://127.0.0.1:8000`.
- `Backend/schema/` contains ordered SQL migrations. Use `Backend/migrate.py --status` to inspect the database migration ledger.

## Run and verify

Use the setup steps in the root README to configure `Backend/.env`, install requirements, and apply migrations. Keep secrets in `.env`; do not commit them.

From `Backend/`, the regular Windows startup commands are:

```powershell
./start-dev.ps1
./start-local-prod.ps1
```

Both use PostgreSQL and start the configured Redis container through Docker Compose. The development script enables reload. The local production-style script runs without reload. Stop the Redis container with `./stop-dev.ps1`.

The backend test suite (excluding the live provider check) is:

```powershell
cd Backend
.\venv\Scripts\python.exe -m pytest test --ignore=test/test_connections.py -v --tb=short
```

`test/test_connections.py` is a separate live connectivity check. It queries PostgreSQL and sends a prompt to the configured AI provider, so run it only when a live provider call is intended:

```powershell
cd Backend
.\venv\Scripts\python.exe test/test_connections.py
```

Build the frontend from `Frontend/` with `npm.cmd run build`. In PowerShell, `npm.cmd` avoids the script execution policy that can block `npm.ps1`.

## Database-backed API areas

- Authentication reads and updates `users`, `pending_users`, `otp_table`, `pending_email_changes`, and `user_token_versions`.
- Planner routes use `planner_settings`, `tasks`, `availability_windows`, `fixed_events`, `schedule_blocks`, and `completion_history`.
- Document and RAG routes use `documents` and `document_chunks`, including the pgvector extension and full-text search column.

These repositories use `database_connection()` from `Backend/app/authentication/settings/db.py`. The schema contract test verifies required tables, columns, pgvector, and migration checksums.

## Verification and current local status

- Backend suite: **124 passed** with `test_connections.py` excluded; one third-party Argon2 deprecation warning.
- Frontend production build: passed.
- Live PostgreSQL connection: passed; PostgreSQL 18.6, all 16 expected public tables present, and schema contract passed.
- Live AI provider connectivity check: passed when explicitly run.
- API smoke checks: `/`, `/health`, `/auth/profile`, and `/ai/planner/tasks` returned HTTP 200. The authenticated profile and planner checks were read-only.

At handoff time, the API is listening on `127.0.0.1:8000` (PID 13824). It was launched with `LOCAL_START_REDIS=false` in that process only because Docker Desktop could not access its engine pipe. `Backend/.env` remains unchanged and still has `LOCAL_START_REDIS=true`. Redis is not listening on port 6379, so Redis-backed rate-limited routes are unavailable; for example, `GET /ai/documents` returns HTTP 503 because authentication rate limiting is unavailable.

To restore the normal startup path, get Docker Desktop's engine working, confirm Redis is available on `localhost:6379`, stop the current API process, then start the backend with `./start-dev.ps1` or `./start-local-prod.ps1`.
