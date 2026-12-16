import hashlib
import re
import sys
import unittest
from pathlib import Path

backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.authentication.settings.db import database_connection

SCHEMA_DIR = backend_dir / "schema"
MIGRATION_RE = re.compile(r"^(\d{3})_(.+)\.sql$")
EXPECTED_TABLES = {
    "users",
    "pending_users",
    "otp_table",
    "documents",
    "document_chunks",
    "pending_email_changes",
    "user_token_versions",
    "planner_settings",
    "tasks",
    "availability_windows",
    "fixed_events",
    "schedule_blocks",
    "completion_history",
    "conversations",
    "conversation_messages",
    "auth_sessions",
    "ingestion_jobs",
}
EXPECTED_MIGRATION_VERSIONS = {"000", "001", "002", "003", "004", "005", "006", "007", "008", "009"}


def _discover_migrations() -> list[dict]:
    migrations = []
    for path in sorted(SCHEMA_DIR.glob("*.sql")):
        match = MIGRATION_RE.match(path.name)
        if not match:
            continue
        sql = path.read_text(encoding="utf-8")
        migrations.append(
            {
                "version": match.group(1),
                "name": path.stem,
                "checksum": hashlib.sha256(sql.encode("utf-8")).hexdigest(),
            }
        )
    return migrations


class SchemaContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.connection = database_connection()
        if cls.connection is None:
            raise unittest.SkipTest("PostgreSQL is not available")

    @classmethod
    def tearDownClass(cls):
        if cls.connection is not None:
            cls.connection.close()

    def _fetchall(self, query, params=()):
        with self.connection.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchall()

    def _fetchone(self, query, params=()):
        with self.connection.cursor() as cursor:
            cursor.execute(query, params)
            return cursor.fetchone()

    def test_expected_tables_exist(self):
        rows = self._fetchall(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public'"
        )
        tables = {row["table_name"] for row in rows}
        missing = sorted(EXPECTED_TABLES - tables)
        self.assertEqual(missing, [], f"Missing tables: {missing}")

    def test_expected_extensions_and_columns(self):
        extensions = {
            row["extname"]
            for row in self._fetchall("SELECT extname FROM pg_extension")
        }
        self.assertIn("vector", extensions)

        rows = self._fetchall(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public'"
        )
        columns = {(row["table_name"], row["column_name"]) for row in rows}
        required = {
            ("pending_users", "id"),
            ("pending_users", "created_at"),
            ("otp_table", "id"),
            ("document_chunks", "search_vector"),
            ("conversations", "user_id"),
            ("conversation_messages", "conversation_id"),
            ("users", "role"),
            ("users", "created_at"),
            ("auth_sessions", "token_hash"),
            ("auth_sessions", "family_id"),
            ("ingestion_jobs", "document_id"),
            ("ingestion_jobs", "status"),
        }
        missing = sorted(required - columns)
        self.assertEqual(missing, [], f"Missing columns: {missing}")

    def test_migration_ledger_is_complete(self):
        migrations = _discover_migrations()
        versions = {m["version"] for m in migrations}
        self.assertTrue(
            EXPECTED_MIGRATION_VERSIONS.issubset(versions),
            f"Missing migration files for {sorted(EXPECTED_MIGRATION_VERSIONS - versions)}",
        )

        row = self._fetchone("SELECT to_regclass('public.schema_migrations') AS reg")
        self.assertIsNotNone(row["reg"], "schema_migrations ledger table is missing")

        ledger_rows = self._fetchall(
            "SELECT version, name, checksum FROM schema_migrations ORDER BY version"
        )
        ledger = {row["version"]: dict(row) for row in ledger_rows}

        for migration in migrations:
            entry = ledger.get(migration["version"])
            self.assertIsNotNone(entry, f"Migration {migration['name']} not recorded in ledger")
            self.assertEqual(
                entry["checksum"],
                migration["checksum"],
                f"Checksum mismatch for {migration['name']}; rerun migration review",
            )


if __name__ == "__main__":
    unittest.main()
