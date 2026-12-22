"""Psycopg 3 pooled adapter for pipeline's status-store SQL surface."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
import re
from threading import Lock
from typing import Any, Iterator

_POOL: Any | None = None
_POOL_DSN: str | None = None
_POOL_LOCK = Lock()


def _pool():
    global _POOL, _POOL_DSN
    dsn = os.getenv("SUPABASE_DB_URL", "").strip()
    if not dsn:
        raise RuntimeError("SUPABASE_DB_URL is required for PostgreSQL ingestion state.")
    with _POOL_LOCK:
        if _POOL is not None and _POOL_DSN != dsn:
            _POOL.close()
            _POOL = None
        if _POOL is None:
            try:
                from psycopg_pool import ConnectionPool
                from psycopg.rows import dict_row
            except ImportError as exc:
                raise RuntimeError("psycopg 3 with its pool extra is required for PostgreSQL ingestion state.") from exc
            _POOL = ConnectionPool(
                conninfo=dsn,
                min_size=1,
                max_size=max(1, int(os.getenv("RG_STATUS_DB_POOL_SIZE", "8"))),
                timeout=float(os.getenv("RG_STATUS_DB_POOL_TIMEOUT_SECONDS", "10")),
                max_lifetime=1800.0,
                max_idle=300.0,
                check=ConnectionPool.check_connection,
                kwargs={"prepare_threshold": None, "row_factory": dict_row},
                open=True,
            )
            _POOL_DSN = dsn
    return _POOL


def initialize_pool() -> None:
    pool = _pool()
    pool.wait(timeout=10)
    with pool.connection() as conn:
        relations = conn.execute(
            "SELECT "
            "to_regclass('app_private.paper_ingestion_runtime_state') AS runtime_state, "
            "to_regclass('app_private.paper_ingestion_runtime_aliases') AS runtime_aliases, "
            "to_regclass('app_private.paper_evaluation_cleanup_receipts') AS cleanup_receipts, "
            "to_regclass('app_private.paper_chunks') AS paper_chunks"
        ).fetchone()
        missing = [
            name
            for name, relation in (
                ("app_private.paper_ingestion_runtime_state", relations["runtime_state"]),
                ("app_private.paper_ingestion_runtime_aliases", relations["runtime_aliases"]),
                ("app_private.paper_evaluation_cleanup_receipts", relations["cleanup_receipts"]),
                ("app_private.paper_chunks", relations["paper_chunks"]),
            )
            if relation is None
        ]
        if missing:
            raise RuntimeError(
                "Required PostgreSQL ingestion migration relation(s) are missing: "
                + ", ".join(missing)
                + ". Apply the matching migrations before starting the backend."
            )


class _CompatConnection:
    """Translate the existing parameterized status SQL to the JSONB Postgres table."""

    def __init__(self, connection: Any, *, write: bool = False):
        self._connection = connection
        self._write = write

    @staticmethod
    def _sql(sql: str) -> str:
        uses_status_table = re.search(r"\bpaper_statuses\b", sql, flags=re.I) is not None
        sql = re.sub(r"\bpaper_statuses\b", "app_private.paper_ingestion_runtime_state", sql, flags=re.I)
        sql = re.sub(r"\bpaper_status_aliases\b", "app_private.paper_ingestion_runtime_aliases", sql, flags=re.I)
        if uses_status_table:
            # Only translate the legacy `data` column in status-table statements.
            sql = re.sub(r"\bdata\b", "state", sql, flags=re.I)
            sql = re.sub(
                r"SELECT\s+state\s+FROM\s+app_private\.paper_ingestion_runtime_state",
                "SELECT state::text AS data FROM app_private.paper_ingestion_runtime_state",
                sql,
                flags=re.I,
            )
            sql = re.sub(
                r"SELECT\s+paper_id\s*,\s*state\s+FROM\s+app_private\.paper_ingestion_runtime_state",
                "SELECT paper_id, state::text AS data FROM app_private.paper_ingestion_runtime_state",
                sql,
                flags=re.I,
            )
            sql = re.sub(
                r"VALUES\s*\(\s*\?\s*,\s*\?\s*,\s*\?\s*,\s*CURRENT_TIMESTAMP\s*\)",
                "VALUES(%s,%s,%s::jsonb,CURRENT_TIMESTAMP)",
                sql,
                flags=re.I,
            )
        return sql.replace("?", "%s")

    def execute(self, sql: str, params: tuple[Any, ...] = ()):
        translated = self._sql(sql)
        if (
            self._write
            and re.match(r"\s*SELECT\b", translated, re.I)
            and "app_private.paper_ingestion_runtime_state" in translated
            and not re.search(r"\bCOUNT\s*\(", translated, re.I)
        ):
            if not re.search(r"\bFOR\s+UPDATE\b", translated, re.I):
                translated = translated.rstrip().rstrip(";") + " FOR UPDATE"
        return self._connection.execute(translated, params)

    def executemany(self, sql: str, params_seq: Any) -> None:
        translated = self._sql(sql)
        with self._connection.cursor() as cursor:
            cursor.executemany(translated, params_seq)

    def lock_keys(self, owner_id: str, paper_ids: list[str]) -> None:
        for paper_id in sorted(set(paper_ids)):
            key = f"{owner_id}:{paper_id}"
            self._connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (key,),
            )


@contextmanager
def readonly_connection() -> Iterator[_CompatConnection]:
    with _pool().connection() as conn:
        yield _CompatConnection(conn)


@contextmanager
def write_transaction() -> Iterator[_CompatConnection]:
    with _pool().connection() as conn:
        with conn.transaction():
            yield _CompatConnection(conn, write=True)


def get_evaluation_cleanup_receipt(owner_id: str, paper_id: str, job_id: str) -> dict[str, Any] | None:
    """Read a completed receipt for one exact evaluation job."""
    if not all(str(v or "").strip() for v in (owner_id, paper_id, job_id)):
        raise ValueError("owner_id, paper_id and job_id are required.")
    with readonly_connection() as tx:
        row = tx.execute(
            "SELECT owner_id, paper_id, job_id, vector_generation_ids, graph_generation_ids, state, completed_at "
            "FROM app_private.paper_evaluation_cleanup_receipts "
            "WHERE owner_id = ? AND paper_id = ? AND job_id = ?",
            (owner_id, paper_id, job_id),
        ).fetchone()
    return dict(row) if row is not None else None


def delete_paper_status_and_aliases(
    owner_id: str, paper_id: str, *, expected_job_id: str,
) -> dict[str, Any]:
    """Atomically delete an owned evaluation paper and record its completion receipt."""
    clean_owner = str(owner_id or "").strip()
    clean_paper = str(paper_id or "").strip()
    clean_job = str(expected_job_id or "").strip()
    if not clean_owner or not clean_paper or not clean_job:
        raise ValueError("owner_id, paper_id and expected_job_id are required for cleanup.")
    with write_transaction() as tx:
        tx.execute(
            "SELECT set_config('rg.cleanup_owner_id', ?, true), "
            "set_config('rg.cleanup_job_id', ?, true)",
            (clean_owner, clean_job),
        )
        if hasattr(tx, "lock_keys"):
            tx.lock_keys(clean_owner, [clean_paper])
        status_row = tx.execute(
            "SELECT state FROM app_private.paper_ingestion_runtime_state "
            "WHERE owner_id = ? AND paper_id = ?",
            (clean_owner, clean_paper),
        ).fetchone()
        if status_row is None:
            receipt_row = tx.execute(
                "SELECT owner_id, paper_id, job_id, vector_generation_ids, graph_generation_ids, state, completed_at "
                "FROM app_private.paper_evaluation_cleanup_receipts "
                "WHERE owner_id = ? AND paper_id = ? AND job_id = ?",
                (clean_owner, clean_paper, clean_job),
            ).fetchone()
            if receipt_row is None:
                return {"status": "rejected_missing_status"}
            return {"status": "already_completed", "receipt": dict(receipt_row)}
        raw_state = status_row["state"] if isinstance(status_row, dict) else status_row[0]
        state = json.loads(raw_state) if isinstance(raw_state, str) else dict(raw_state)
        if (
            state.get("paper_id") != clean_paper
            or state.get("owner_id") not in (None, clean_owner)
            or state.get("job_id") != clean_job
            or state.get("evaluation_cleanup_job_id") != clean_job
        ):
            return {"status": "rejected_ownership"}
        vector_ids = state.get("evaluation_cleanup_vector_generation_ids")
        graph_ids = state.get("evaluation_cleanup_graph_generation_ids")
        if not isinstance(vector_ids, list) or not isinstance(graph_ids, list):
            return {"status": "rejected_ownership"}
        if any(not isinstance(g, str) or not g.strip() for g in vector_ids + graph_ids):
            return {"status": "rejected_ownership"}
        paper_row = tx.execute(
            "SELECT id, owner_id FROM public.papers "
            "WHERE owner_id = ?::uuid AND id = ?::uuid",
            (clean_owner, clean_paper),
        ).fetchone()
        if paper_row is None:
            return {"status": "rejected_missing_paper"}
        if str(paper_row["owner_id"]) != clean_owner or str(paper_row["id"]) != clean_paper:
            return {"status": "rejected_ownership"}
        vector_row = tx.execute(
            "SELECT COUNT(*) AS cnt FROM app_private.paper_chunks "
            "WHERE owner_id = ?::uuid AND paper_uuid = ?::uuid",
            (clean_owner, clean_paper),
        ).fetchone()
        if vector_row is None or int(vector_row["cnt"] or 0) != 0:
            return {"status": "rejected_vector_rows"}
        deleted_paper = tx.execute(
            "DELETE FROM public.papers WHERE owner_id = ?::uuid AND id = ?::uuid "
            "RETURNING id, owner_id",
            (clean_owner, clean_paper),
        ).fetchone()
        if deleted_paper is None or str(deleted_paper["owner_id"]) != clean_owner or str(deleted_paper["id"]) != clean_paper:
            raise RuntimeError("Exact evaluation paper deletion did not return its owned row.")
        alias_cur = tx.execute(
            "DELETE FROM app_private.paper_ingestion_runtime_aliases "
            "WHERE owner_id = ? AND paper_id = ?",
            (clean_owner, clean_paper),
        )
        state_cur = tx.execute(
            "DELETE FROM app_private.paper_ingestion_runtime_state "
            "WHERE owner_id = ? AND paper_id = ?",
            (clean_owner, clean_paper),
        )
        if int(getattr(state_cur, "rowcount", 0) or 0) != 1:
            raise RuntimeError("Job-fenced status deletion did not remove exactly one row.")
        alias_rem_row = tx.execute(
            "SELECT COUNT(*) AS cnt FROM app_private.paper_ingestion_runtime_aliases "
            "WHERE owner_id = ? AND paper_id = ?",
            (clean_owner, clean_paper),
        ).fetchone()
        state_rem_row = tx.execute(
            "SELECT COUNT(*) AS cnt FROM app_private.paper_ingestion_runtime_state "
            "WHERE owner_id = ? AND paper_id = ?",
            (clean_owner, clean_paper),
        ).fetchone()
        alias_rem = int((alias_rem_row["cnt"] if isinstance(alias_rem_row, dict) else alias_rem_row[0]) or 0)
        state_rem = int((state_rem_row["cnt"] if isinstance(state_rem_row, dict) else state_rem_row[0]) or 0)
        if alias_rem > 0 or state_rem > 0:
            raise RuntimeError(
                f"Status/alias cleanup left remaining rows (aliases={alias_rem}, statuses={state_rem})."
            )
        tx.execute(
            "INSERT INTO app_private.paper_evaluation_cleanup_receipts "
            "(owner_id, paper_id, job_id, vector_generation_ids, graph_generation_ids) "
            "VALUES (?::uuid, ?, ?, ?::jsonb, ?::jsonb)",
            (clean_owner, clean_paper, clean_job, json.dumps(vector_ids), json.dumps(graph_ids)),
        )
    return {
        "status": "deleted",
        "aliases_deleted": int(getattr(alias_cur, "rowcount", 0) or 0),
        "statuses_deleted": int(getattr(state_cur, "rowcount", 0) or 0),
        "aliases_remaining": alias_rem,
        "statuses_remaining": state_rem,
    }


def close_pool() -> None:
    global _POOL, _POOL_DSN
    with _POOL_LOCK:
        if _POOL is not None:
            _POOL.close()
            _POOL = None
            _POOL_DSN = None
