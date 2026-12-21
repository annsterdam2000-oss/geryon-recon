"""SQLite persistence for canonical Geryon result envelopes."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .contracts import ResultEnvelope


class ResultConflictError(ValueError):
    """Raised when a result ID is reused for different content."""


class SQLiteResultStore:
    """Small SQLite repository with migrations and idempotent result writes.

    This store is independent from the legacy bots/tasks tables. It can be
    pointed at the same SQLite file, but it never modifies legacy tables.
    """

    MIGRATION_ID = "0001_results"
    INDEX_MIGRATION_ID = "0002_result_indexes"

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.row_factory = sqlite3.Row
        try:
            yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        """Create the canonical schema and apply each additive migration once."""
        with self._connection() as connection:
            with connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        migration_id TEXT PRIMARY KEY,
                        applied_at TEXT NOT NULL
                    )
                """)
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS results (
                        result_id TEXT PRIMARY KEY,
                        task_id TEXT NOT NULL,
                        agent_id TEXT NOT NULL,
                        module TEXT NOT NULL,
                        status TEXT NOT NULL,
                        target_type TEXT NOT NULL,
                        target_value TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        payload_json TEXT NOT NULL
                    )
                """)
                connection.execute(
                    "INSERT OR IGNORE INTO schema_migrations(migration_id, applied_at) "
                    "VALUES (?, datetime('now'))",
                    (self.MIGRATION_ID,),
                )
                applied = connection.execute(
                    "SELECT 1 FROM schema_migrations WHERE migration_id = ?",
                    (self.INDEX_MIGRATION_ID,),
                ).fetchone()
                if not applied:
                    connection.execute(
                        "CREATE INDEX IF NOT EXISTS idx_results_task_created "
                        "ON results(task_id, created_at DESC, result_id)"
                    )
                    connection.execute(
                        "CREATE INDEX IF NOT EXISTS idx_results_status "
                        "ON results(status)"
                    )
                    connection.execute(
                        "CREATE INDEX IF NOT EXISTS idx_results_target "
                        "ON results(target_value)"
                    )
                    connection.execute(
                        "INSERT INTO schema_migrations(migration_id, applied_at) "
                        "VALUES (?, datetime('now'))",
                        (self.INDEX_MIGRATION_ID,),
                    )

    def save(self, result: ResultEnvelope) -> bool:
        """Persist a result once; return False for an identical duplicate.

        Reusing an existing result_id with different serialized content raises
        ResultConflictError instead of silently discarding the new payload.
        """
        payload = json.dumps(result.model_dump(mode="json"), ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
        values = (
            str(result.result_id), result.task_id, result.agent_id, result.module,
            result.status, result.target.type, result.target.value,
            result.created_at.isoformat(), payload,
        )
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT payload_json FROM results WHERE result_id = ?",
                (str(result.result_id),),
            ).fetchone()
            if existing:
                if existing["payload_json"] != payload:
                    raise ResultConflictError(f"result_id already exists with different content: {result.result_id}")
                connection.commit()
                return False
            connection.execute("""
                INSERT INTO results (
                    result_id, task_id, agent_id, module, status,
                    target_type, target_value, created_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, values)
            connection.commit()
        return True

    def get(self, result_id: str) -> ResultEnvelope | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT payload_json FROM results WHERE result_id = ?",
                (result_id,),
            ).fetchone()
        if row is None:
            return None
        return ResultEnvelope.model_validate_json(row["payload_json"])

    def list_for_task(self, task_id: str) -> list[ResultEnvelope]:
        return self.list_results(task_id=task_id)

    def list_for_tasks(
        self,
        task_ids: list[str],
        *,
        module: str | None = None,
        status: str | None = None,
        target: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ResultEnvelope]:
        """Fetch a bounded page across several task IDs in one SQL query."""
        if not task_ids:
            return []
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        if offset < 0:
            raise ValueError("offset must be non-negative")
        unique_ids = list(dict.fromkeys(task_ids))
        clauses = [f"task_id IN ({','.join('?' for _ in unique_ids)})"]
        parameters: list[object] = list(unique_ids)
        for column, value in (("module", module), ("status", status), ("target_value", target)):
            if value is not None:
                clauses.append(f"{column} = ?")
                parameters.append(value)
        parameters.extend((limit, offset))
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM results WHERE " + " AND ".join(clauses)
                + " ORDER BY created_at DESC, result_id LIMIT ? OFFSET ?",
                parameters,
            ).fetchall()
        return [ResultEnvelope.model_validate_json(row["payload_json"]) for row in rows]

    def count_for_tasks(
        self,
        task_ids: list[str],
        *,
        module: str | None = None,
        status: str | None = None,
        target: str | None = None,
    ) -> int:
        """Count results across several task IDs without loading their payloads."""
        if not task_ids:
            return 0
        unique_ids = list(dict.fromkeys(task_ids))
        clauses = [f"task_id IN ({','.join('?' for _ in unique_ids)})"]
        parameters: list[object] = list(unique_ids)
        for column, value in (("module", module), ("status", status), ("target_value", target)):
            if value is not None:
                clauses.append(f"{column} = ?")
                parameters.append(value)
        with self._connection() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM results WHERE " + " AND ".join(clauses),
                parameters,
            ).fetchone()
        return int(row["total"])

    def list_results(
        self,
        *,
        task_id: str | None = None,
        module: str | None = None,
        status: str | None = None,
        target: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ResultEnvelope]:
        """Return a bounded, parameterized result page with optional filters."""
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        if offset < 0:
            raise ValueError("offset must be non-negative")

        clauses = []
        parameters: list[object] = []
        for column, value in (
            ("task_id", task_id),
            ("module", module),
            ("status", status),
            ("target_value", target),
        ):
            if value is not None:
                clauses.append(f"{column} = ?")
                parameters.append(value)

        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        parameters.extend((limit, offset))
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM results"
                + where
                + " ORDER BY created_at DESC, result_id LIMIT ? OFFSET ?",
                parameters,
            ).fetchall()
        return [ResultEnvelope.model_validate_json(row["payload_json"]) for row in rows]

    def count_results(
        self,
        *,
        task_id: str | None = None,
        module: str | None = None,
        status: str | None = None,
        target: str | None = None,
    ) -> int:
        clauses = []
        parameters: list[object] = []
        for column, value in (("task_id", task_id), ("module", module), ("status", status), ("target_value", target)):
            if value is not None:
                clauses.append(f"{column} = ?")
                parameters.append(value)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM results" + where, parameters
            ).fetchone()
        return int(row["total"])

    def size_results(
        self,
        *,
        task_ids: list[str] | None = None,
        task_id: str | None = None,
        module: str | None = None,
        status: str | None = None,
        target: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> int:
        """Return serialized payload bytes without loading result bodies.

        When limit is supplied, measure only the same ordered page that
        list_results/list_for_tasks would return.
        """
        if task_ids is not None:
            if not task_ids:
                return 0
            unique_ids = list(dict.fromkeys(task_ids))
            clauses = [f"task_id IN ({','.join('?' for _ in unique_ids)})"]
            parameters: list[object] = list(unique_ids)
        else:
            clauses = []
            parameters = []
            if task_id is not None:
                clauses.append("task_id = ?")
                parameters.append(task_id)

        for column, value in (("module", module), ("status", status), ("target_value", target)):
            if value is not None:
                clauses.append(f"{column} = ?")
                parameters.append(value)

        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        if limit is not None:
            if not 1 <= limit <= 500 or offset < 0:
                raise ValueError("invalid result page bounds")
            query = (
                "SELECT COALESCE(SUM(payload_bytes), 0) AS total_bytes FROM ("
                "SELECT LENGTH(CAST(payload_json AS BLOB)) AS payload_bytes FROM results"
                + where
                + " ORDER BY created_at DESC, result_id LIMIT ? OFFSET ?)"
            )
            parameters.extend((limit, offset))
        else:
            query = "SELECT COALESCE(SUM(LENGTH(CAST(payload_json AS BLOB))), 0) AS total_bytes FROM results" + where

        with self._connection() as connection:
            row = connection.execute(query, parameters).fetchone()
        return int(row["total_bytes"])

    def delete_for_tasks(self, task_ids: list[str]) -> int:
        """Delete canonical results for one or more removed tasks."""
        if not task_ids:
            return 0
        unique_ids = list(dict.fromkeys(task_ids))
        placeholders = ",".join("?" for _ in unique_ids)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                f"DELETE FROM results WHERE task_id IN ({placeholders})",
                unique_ids,
            )
            deleted = cursor.rowcount
            connection.commit()
        return int(deleted)

    def delete_for_task(self, task_id: str) -> int:
        """Delete canonical results for a single task."""
        return self.delete_for_tasks([task_id])

    def delete_orphaned_results(self) -> int:
        """Remove result rows whose owning task no longer exists."""
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "DELETE FROM results WHERE task_id NOT IN (SELECT task_id FROM tasks)"
            )
            deleted = cursor.rowcount
            connection.commit()
        return int(deleted)
