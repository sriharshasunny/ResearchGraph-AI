"""Explicit local/test SQLite adapter for ingestion status."""
from __future__ import annotations

from contextlib import contextmanager
import sqlite3
from pathlib import Path
from typing import Iterator


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS paper_statuses ("
        "owner_id TEXT NOT NULL, paper_id TEXT NOT NULL, data TEXT NOT NULL, "
        "updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "PRIMARY KEY(owner_id, paper_id))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS paper_status_aliases ("
        "owner_id TEXT NOT NULL, alias_key TEXT NOT NULL CHECK(length(trim(alias_key)) > 0), "
        "paper_id TEXT NOT NULL CHECK(length(trim(paper_id)) > 0), "
        "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "PRIMARY KEY(owner_id, alias_key), "
        "FOREIGN KEY(owner_id, paper_id) REFERENCES paper_statuses(owner_id, paper_id) ON DELETE CASCADE)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS paper_status_aliases_paper_idx "
        "ON paper_status_aliases(owner_id,paper_id)"
    )


@contextmanager
def readonly_connection(db_path: Path) -> Iterator[sqlite3.Connection | None]:
    if not db_path.exists():
        yield None
        return
    conn = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", timeout=20.0, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_statuses'"
        ).fetchone()
        yield conn if exists else None
    finally:
        conn.close()


@contextmanager
def write_transaction(db_path: Path) -> Iterator[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=20.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=20000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("BEGIN IMMEDIATE")
    try:
        ensure_schema(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
