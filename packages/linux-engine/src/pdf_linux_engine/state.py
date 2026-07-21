from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any


class DurableState:
    """SQLite-backed document revisions, jobs, events, and idempotency records."""

    def __init__(self, directory: Path | None) -> None:
        self.directory = directory
        if directory is None:
            database = ":memory:"
        else:
            directory.mkdir(parents=True, exist_ok=True)
            database = str(directory / "state.sqlite3")
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(database, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        if directory is not None:
            self._connection.execute("PRAGMA journal_mode=WAL")
            self._connection.execute("PRAGMA synchronous=FULL")
        self._migrate()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def save_document(
        self,
        *,
        current: bytes,
        document_id: str,
        name: str,
        revision: int,
        source: bytes,
        source_sha256: str,
        updated_at: str,
    ) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO documents (id, name, source, current, source_sha256, revision, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    source=excluded.source,
                    current=excluded.current,
                    source_sha256=excluded.source_sha256,
                    revision=excluded.revision,
                    updated_at=excluded.updated_at
                """,
                (document_id, name, source, current, source_sha256, revision, updated_at),
            )

    def load_documents(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT id, name, source, current, source_sha256, revision FROM documents ORDER BY id"
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_document(self, document_id: str) -> None:
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM documents WHERE id = ?", (document_id,))

    def save_job(
        self,
        job: dict[str, Any],
        *,
        idempotency_key: str | None,
        request_hash: str,
    ) -> None:
        request_json = _json(job["request"])
        job_json = _json(job)
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO jobs (id, request_json, request_hash, idempotency_key, job_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    request_json=excluded.request_json,
                    request_hash=excluded.request_hash,
                    idempotency_key=excluded.idempotency_key,
                    job_json=excluded.job_json,
                    updated_at=excluded.updated_at
                """,
                (
                    job["id"],
                    request_json,
                    request_hash,
                    idempotency_key,
                    job_json,
                    job["updatedAt"],
                ),
            )

    def load_jobs(self) -> list[tuple[dict[str, Any], str]]:
        with self._lock:
            rows = self._connection.execute("SELECT job_json, request_hash FROM jobs ORDER BY updated_at").fetchall()
        return [(json.loads(row["job_json"]), str(row["request_hash"])) for row in rows]

    def idempotent_job(self, key: str) -> tuple[dict[str, Any], str] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT job_json, request_hash FROM jobs WHERE idempotency_key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["job_json"]), str(row["request_hash"])

    def append_event(self, event: dict[str, Any]) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT OR REPLACE INTO events (job_id, sequence, event_json) VALUES (?, ?, ?)",
                (event["jobId"], event["sequence"], _json(event)),
            )

    def events(self, job_id: str, *, after: int = -1) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT event_json FROM events WHERE job_id = ? AND sequence > ? ORDER BY sequence",
                (job_id, after),
            ).fetchall()
        return [json.loads(row["event_json"]) for row in rows]

    def _migrate(self) -> None:
        with self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    source BLOB NOT NULL,
                    current BLOB NOT NULL,
                    source_sha256 TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    request_json TEXT NOT NULL,
                    request_hash TEXT NOT NULL,
                    idempotency_key TEXT UNIQUE,
                    job_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    job_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    event_json TEXT NOT NULL,
                    PRIMARY KEY (job_id, sequence),
                    FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
                );
                """
            )


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
