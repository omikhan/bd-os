"""Database access layer.

All SQL in the app goes through `Database`, so moving to PostgreSQL means
replacing this module's connection handling, not the services or UI.
Every write records an append-only audit entry.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from bdos import config

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

TABLES = {
    "companies", "executives", "evidence", "scores", "campaigns", "outreach",
    "approvals", "interactions", "followups", "meetings", "opportunities",
    "proposals", "settings", "api_usage",
}


class DuplicateError(ValueError):
    """Raised when an insert would create a duplicate record."""

    def __init__(self, message: str, existing_id: int | None = None):
        super().__init__(message)
        self.existing_id = existing_id


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _check_table(table: str) -> None:
    if table not in TABLES:
        raise ValueError(f"Unknown table: {table}")


def _check_columns(cols: Iterable[str]) -> None:
    for c in cols:
        if not c.replace("_", "").isalnum():
            raise ValueError(f"Invalid column name: {c}")


class Database:
    def __init__(self, path: str | Path | None = None, actor: str | None = None):
        self.path = str(path or config.DB_PATH)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.actor = actor or config.ACTOR
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA_PATH.read_text())
        self.conn.commit()

    # ---- reads -------------------------------------------------------------
    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        row = self.conn.execute(sql, tuple(params)).fetchone()
        return dict(row) if row else None

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        row = self.conn.execute(sql, tuple(params)).fetchone()
        return row[0] if row else None

    def get(self, table: str, row_id: int) -> dict | None:
        _check_table(table)
        return self.one(f"SELECT * FROM {table} WHERE id = ?", (row_id,))

    # ---- writes ------------------------------------------------------------
    def insert(self, table: str, data: dict, action: str = "create") -> int:
        _check_table(table)
        now = utcnow()
        data = {**data, "created_at": now, "updated_at": now}
        _check_columns(data)
        cols = ", ".join(data)
        marks = ", ".join("?" for _ in data)
        try:
            cur = self.conn.execute(
                f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(data.values())
            )
        except sqlite3.IntegrityError as exc:
            self.conn.rollback()
            if "UNIQUE" in str(exc):
                raise DuplicateError(f"Duplicate {table} record: {exc}") from exc
            raise
        row_id = cur.lastrowid
        self._audit(action, table, row_id, None, data)
        self.conn.commit()
        return row_id

    def update(self, table: str, row_id: int, changes: dict, action: str = "update") -> dict:
        _check_table(table)
        before = self.get(table, row_id)
        if before is None:
            raise KeyError(f"{table} {row_id} not found")
        changes = {**changes, "updated_at": utcnow()}
        _check_columns(changes)
        sets = ", ".join(f"{c} = ?" for c in changes)
        try:
            self.conn.execute(
                f"UPDATE {table} SET {sets} WHERE id = ?", (*changes.values(), row_id)
            )
        except sqlite3.IntegrityError as exc:
            self.conn.rollback()
            if "UNIQUE" in str(exc):
                raise DuplicateError(f"Duplicate {table} record: {exc}") from exc
            raise
        after = self.get(table, row_id)
        diff_before = {k: before.get(k) for k in changes}
        self._audit(action, table, row_id, diff_before, {k: after.get(k) for k in changes})
        self.conn.commit()
        return after

    def archive(self, table: str, row_id: int) -> dict:
        return self.update(table, row_id, {"archived_at": utcnow()}, action="archive")

    def log(self, action: str, entity_type: str, entity_id: int | None, detail: dict | None = None) -> None:
        """Record a non-CRUD event (e.g. skill run, export, LinkedIn link opened)."""
        self._audit(action, entity_type, entity_id, None, detail)
        self.conn.commit()

    def _audit(self, action, entity_type, entity_id, before, after) -> None:
        self.conn.execute(
            "INSERT INTO audit_log (at, actor, action, entity_type, entity_id, before_json, after_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                utcnow(), self.actor, action, entity_type, entity_id,
                json.dumps(before, default=str) if before is not None else None,
                json.dumps(after, default=str) if after is not None else None,
            ),
        )

    def close(self) -> None:
        self.conn.close()
