"""Simple PostgreSQL schema migration runner.

Usage:
  python migrate.py --status
  python migrate.py
  python migrate.py --baseline
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

from app.authentication.settings.db import database_connection

SCHEMA_DIR = Path(__file__).resolve().parent / "schema"
MIGRATION_RE = re.compile(r"^(\d{3})_(.+)\.sql$")
LEDGER_TABLE = "schema_migrations"


class MigrationError(RuntimeError):
    pass


def _connect():
    connection = database_connection()
    if connection is None:
        raise MigrationError("Database connection failed. Check DB_* environment variables.")
    return connection


def _ensure_ledger(connection) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {LEDGER_TABLE} (
                version VARCHAR(3) PRIMARY KEY,
                name TEXT NOT NULL,
                checksum VARCHAR(64) NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
    connection.commit()


def _discover_migrations() -> list[dict]:
    if not SCHEMA_DIR.exists():
        raise MigrationError(f"Schema directory not found: {SCHEMA_DIR}")

    migrations: list[dict] = []
    for path in sorted(SCHEMA_DIR.glob("*.sql")):
        match = MIGRATION_RE.match(path.name)
        if not match:
            continue
        sql = path.read_text(encoding="utf-8")
        migrations.append(
            {
                "version": match.group(1),
                "name": path.stem,
                "path": path,
                "sql": sql,
                "checksum": hashlib.sha256(sql.encode("utf-8")).hexdigest(),
            }
        )

    versions = [m["version"] for m in migrations]
    if len(versions) != len(set(versions)):
        raise MigrationError("Duplicate migration version numbers found in schema directory.")
    return migrations


def _applied(connection) -> dict[str, dict]:
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT version, name, checksum, applied_at FROM {LEDGER_TABLE} ORDER BY version"
        )
        rows = cursor.fetchall()
    return {row["version"]: dict(row) for row in rows}


def status(connection) -> int:
    migrations = _discover_migrations()
    applied = _applied(connection)
    pending = 0
    mismatches = 0

    print(f"{'VERSION':<8} {'STATE':<10} {'APPLIED_AT':<26} NAME")
    for migration in migrations:
        row = applied.get(migration["version"])
        if row is None:
            state = "pending"
            applied_at = "-"
            pending += 1
        elif row["checksum"] != migration["checksum"]:
            state = "checksum!"
            applied_at = str(row["applied_at"])
            mismatches += 1
        else:
            state = "applied"
            applied_at = str(row["applied_at"])
        print(f"{migration['version']:<8} {state:<10} {applied_at:<26} {migration['name']}")

    extra = sorted(set(applied) - {m["version"] for m in migrations})
    for version in extra:
        row = applied[version]
        print(f"{version:<8} {'orphan':<10} {row['applied_at']!s:<26} {row['name']}")
        mismatches += 1

    print()
    print(f"migrations={len(migrations)} pending={pending} mismatches={mismatches}")
    return 1 if mismatches else 0


def baseline(connection) -> int:
    migrations = _discover_migrations()
    applied = _applied(connection)
    recorded = 0
    mismatches = 0

    for migration in migrations:
        row = applied.get(migration["version"])
        if row is None:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""
                    INSERT INTO {LEDGER_TABLE} (version, name, checksum)
                    VALUES (%s, %s, %s)
                    """,
                    (migration["version"], migration["name"], migration["checksum"]),
                )
            connection.commit()
            print(f"baselined {migration['version']} {migration['name']}")
            recorded += 1
            continue

        if row["checksum"] != migration["checksum"]:
            print(
                f"checksum mismatch for {migration['version']} {migration['name']}: "
                f"ledger={row['checksum']} file={migration['checksum']}",
                file=sys.stderr,
            )
            mismatches += 1

    if recorded == 0:
        print("No migrations to baseline.")
    return 1 if mismatches else 0


def migrate(connection) -> int:
    migrations = _discover_migrations()
    applied = _applied(connection)
    applied_count = 0
    mismatches = 0

    for migration in migrations:
        row = applied.get(migration["version"])
        if row is not None:
            if row["checksum"] != migration["checksum"]:
                print(
                    f"checksum mismatch for applied {migration['version']} {migration['name']}: "
                    f"ledger={row['checksum']} file={migration['checksum']}",
                    file=sys.stderr,
                )
                mismatches += 1
            continue

        try:
            with connection.cursor() as cursor:
                cursor.execute(migration["sql"])
                cursor.execute(
                    f"""
                    INSERT INTO {LEDGER_TABLE} (version, name, checksum)
                    VALUES (%s, %s, %s)
                    """,
                    (migration["version"], migration["name"], migration["checksum"]),
                )
            connection.commit()
        except Exception as exc:
            connection.rollback()
            raise MigrationError(
                f"Failed to apply {migration['version']} {migration['name']}: {exc}"
            ) from exc

        print(f"applied {migration['version']} {migration['name']}")
        applied_count += 1

    if applied_count == 0:
        print("No pending migrations.")
    return 1 if mismatches else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply FocusFlow SQL migrations.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true", help="Show migration status")
    mode.add_argument(
        "--baseline",
        action="store_true",
        help="Record current migrations as applied without executing them",
    )
    args = parser.parse_args()

    connection = _connect()
    try:
        _ensure_ledger(connection)
        if args.status:
            return status(connection)
        if args.baseline:
            return baseline(connection)
        return migrate(connection)
    finally:
        connection.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except MigrationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
