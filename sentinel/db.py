"""SQLite persistence. The audit table is append-only: triggers reject UPDATE and DELETE."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT NOT NULL, finished_at TEXT, source TEXT, trigger TEXT, summary_json TEXT
);
CREATE TABLE IF NOT EXISTS agent_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL REFERENCES runs(id), agent_id TEXT NOT NULL,
  status TEXT NOT NULL, mode TEXT, metrics_json TEXT, error TEXT, duration_ms INTEGER
);
CREATE TABLE IF NOT EXISTS findings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fingerprint TEXT NOT NULL UNIQUE, agent_id TEXT NOT NULL,
  title TEXT NOT NULL, detail TEXT, severity TEXT NOT NULL, target TEXT, audience TEXT NOT NULL,
  evidence_json TEXT, suggestion TEXT,
  status TEXT NOT NULL DEFAULT 'proposed',
  first_seen_run INTEGER, last_seen_run INTEGER, created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL, actor_role TEXT NOT NULL, action TEXT NOT NULL,
  finding_id INTEGER, detail TEXT
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TABLE IF NOT EXISTS test_cases (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  story_id INTEGER NOT NULL, title TEXT NOT NULL, preconditions TEXT, steps_json TEXT NOT NULL,
  expected TEXT, priority INTEGER, kind TEXT, source TEXT, model TEXT,
  status TEXT NOT NULL DEFAULT 'draft', created_at TEXT, reviewed_by_role TEXT
);
CREATE TABLE IF NOT EXISTS artifacts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER, agent_id TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
  content TEXT NOT NULL, created_at TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        with self.connect() as c:
            c.executescript(SCHEMA)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    def query(self, sql: str, args: tuple = ()) -> list[dict]:
        with self.connect() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple = ()) -> dict | None:
        rows = self.query(sql, args)
        return rows[0] if rows else None

    def execute(self, sql: str, args: tuple = ()) -> int:
        with self.connect() as c:
            cur = c.execute(sql, args)
            return cur.lastrowid

    def audit(self, actor_role: str, action: str, finding_id: int | None = None, detail: str | dict = "") -> None:
        if isinstance(detail, dict):
            detail = json.dumps(detail, sort_keys=True)
        self.execute("INSERT INTO audit(at, actor_role, action, finding_id, detail) VALUES (?,?,?,?,?)",
                     (now(), actor_role, action, finding_id, detail))
