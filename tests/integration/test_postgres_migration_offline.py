from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class PostgreSQLMigrationTests(unittest.TestCase):
    def test_execution_foundation_compiles_to_transactional_postgresql_ddl(self) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        sql = result.stdout

        for table in (
            "approval_receipts",
            "approval_claims",
            "execution_records",
            "execution_actions",
            "execution_attempts",
            "execution_idempotency_records",
            "audit_events",
        ):
            self.assertIn(f"CREATE TABLE {table}", sql)
        self.assertIn("BEGIN;", sql)
        self.assertIn("COMMIT;", sql)
        self.assertIn("UNIQUE (execution_id)", sql)
        self.assertIn(
            "PRIMARY KEY (tenant_id, operation, idempotency_key)",
            sql,
        )
        self.assertIn("ck_approval_receipt_lifetime", sql)
        self.assertIn("ck_execution_record_chronology", sql)


if __name__ == "__main__":
    unittest.main()
