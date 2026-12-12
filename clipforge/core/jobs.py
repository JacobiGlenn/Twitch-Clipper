"""SQLite job records so a run can resume after the app closes."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobRecord(BaseModel):
    """One row in the job database."""

    id: str
    status: str
    stage: str
    request_json: str
    result_json: str | None = None
    error: str | None = None
    created_at: str
    updated_at: str
    stages: dict[str, str] = Field(default_factory=dict)


class JobStore:
    """Persist job status next to the destination folder."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS stages (
                    job_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail_json TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (job_id, stage)
                )
                """
            )

    def create(self, request: dict) -> JobRecord:
        """Insert a queued job and return it."""
        record = JobRecord(
            id=uuid.uuid4().hex[:12],
            status="queued",
            stage="queued",
            request_json=json.dumps(request),
            created_at=_now(),
            updated_at=_now(),
        )
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO jobs (id, status, stage, request_json, result_json, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, NULL, NULL, ?, ?)
                """,
                (record.id, record.status, record.stage, record.request_json, record.created_at, record.updated_at),
            )
        return record

    def update(
        self,
        job_id: str,
        *,
        status: str | None = None,
        stage: str | None = None,
        error: str | None = None,
        result: dict | None = None,
    ) -> None:
        """Update status fields. None leaves a column unchanged, except error/result when passed."""
        current = self.get(job_id)
        if current is None:
            raise KeyError(job_id)
        status = status or current.status
        stage = stage or current.stage
        error = current.error if error is None else error
        result_json = current.result_json if result is None else json.dumps(result)
        updated = _now()
        with self._conn() as conn:
            conn.execute(
                """
                UPDATE jobs
                SET status=?, stage=?, error=?, result_json=?, updated_at=?
                WHERE id=?
                """,
                (status, stage, error, result_json, updated, job_id),
            )

    def mark_stage(self, job_id: str, stage: str, status: str, detail: dict | None = None) -> None:
        """Upsert one stage row and move the job's current stage pointer."""
        now = _now()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO stages (job_id, stage, status, detail_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(job_id, stage) DO UPDATE SET
                    status=excluded.status,
                    detail_json=excluded.detail_json,
                    updated_at=excluded.updated_at
                """,
                (job_id, stage, status, json.dumps(detail or {}), now),
            )
        self.update(job_id, stage=stage, status="running" if status != "error" else "error")

    def get(self, job_id: str) -> JobRecord | None:
        """Return one job, or None."""
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                return None
            stages = conn.execute("SELECT stage, status FROM stages WHERE job_id=?", (job_id,)).fetchall()
        return self._row(row, {stage: status for stage, status in stages})

    def list_jobs(self) -> list[JobRecord]:
        """Return every job, newest first."""
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC").fetchall()
            records = []
            for row in rows:
                stages = conn.execute("SELECT stage, status FROM stages WHERE job_id=?", (row["id"],)).fetchall()
                records.append(self._row(row, {stage: status for stage, status in stages}))
        return records

    def incomplete(self) -> list[JobRecord]:
        """Jobs that have not finished or failed."""
        return [job for job in self.list_jobs() if job.status not in {"done", "error", "cancelled"}]

    def _row(self, row: sqlite3.Row, stages: dict[str, str]) -> JobRecord:
        return JobRecord(
            id=row["id"],
            status=row["status"],
            stage=row["stage"],
            request_json=row["request_json"],
            result_json=row["result_json"],
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            stages=stages,
        )

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn
