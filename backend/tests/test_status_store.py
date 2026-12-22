from __future__ import annotations

import json

import pytest

from backend import pipeline, postgres_status_store, sqlite_status_store, status_store


def test_production_never_falls_back_to_sqlite(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("INGESTION_STATUS_BACKEND", raising=False)
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    with pytest.raises(status_store.StatusStoreConfigurationError, match="SUPABASE_DB_URL"):
        status_store.backend_kind()

    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://runtime:secret@db.example.supabase.co:5432/postgres")
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "sqlite")
    with pytest.raises(status_store.StatusStoreConfigurationError, match="require"):
        status_store.backend_kind()


def test_postgres_sql_translates_json_state_and_locks_aliases_in_sorted_order():
    calls = []

    class FakeConnection:
        def execute(self, sql, params=()):
            calls.append((sql, params))
            return None

    connection = postgres_status_store._CompatConnection(FakeConnection(), write=True)
    connection.execute(
        "SELECT data FROM paper_statuses WHERE owner_id=? AND paper_id=?",
        ("owner", "paper"),
    )
    connection.lock_keys("owner", ["z-legacy", "canonical", "a-legacy"])
    assert calls[0][0] == (
        "SELECT state::text AS data FROM app_private.paper_ingestion_runtime_state "
        "WHERE owner_id=%s AND paper_id=%s FOR UPDATE"
    )
    assert [entry[1][0] for entry in calls[1:]] == [
        "owner:a-legacy", "owner:canonical", "owner:z-legacy"
    ]


def test_postgres_insert_translates_json_text_to_jsonb():
    calls = []

    class FakeConnection:
        def execute(self, sql, params=()):
            calls.append((sql, params))
            return None

    connection = postgres_status_store._CompatConnection(FakeConnection())
    connection.execute(
        "INSERT INTO paper_statuses(owner_id,paper_id,data,updated_at) "
        "VALUES(?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(owner_id,paper_id) "
        "DO UPDATE SET data=excluded.data,updated_at=CURRENT_TIMESTAMP",
        ("owner", "paper", json.dumps({"status": "ready"})),
    )
    assert "app_private.paper_ingestion_runtime_state" in calls[0][0]
    assert "state" in calls[0][0]
    assert "VALUES(%s,%s,%s::jsonb,CURRENT_TIMESTAMP)" in calls[0][0]


def test_postgres_alias_mapping_uses_internal_owner_scoped_table():
    calls = []

    class FakeConnection:
        def execute(self, sql, params=()):
            calls.append((sql, params))
            return None

    connection = postgres_status_store._CompatConnection(FakeConnection())
    connection.execute(
        "SELECT alias_key,paper_id FROM paper_status_aliases WHERE owner_id=? AND alias_key IN (?,?)",
        ("owner", "doi:fixture", "openalex:fixture"),
    )
    assert calls == [(
        "SELECT alias_key,paper_id FROM app_private.paper_ingestion_runtime_aliases "
        "WHERE owner_id=%s AND alias_key IN (%s,%s)",
        ("owner", "doi:fixture", "openalex:fixture"),
    )]


def test_postgres_alias_translation_does_not_rewrite_unrelated_data_columns():
    calls = []

    class FakeConnection:
        def execute(self, sql, params=()):
            calls.append((sql, params))
            return None

    postgres_status_store._CompatConnection(FakeConnection()).execute(
        "SELECT data FROM unrelated_table WHERE id=?", ("row",)
    )
    assert calls == [("SELECT data FROM unrelated_table WHERE id=%s", ("row",))]


@pytest.mark.parametrize(
    ("state_relation", "alias_relation", "missing_name"),
    [
        ("state_table", None, "paper_ingestion_runtime_aliases"),
        (None, None, "paper_ingestion_runtime_state"),
    ],
)
def test_postgres_startup_requires_runtime_state_and_alias_relations(
    monkeypatch, state_relation, alias_relation, missing_name
):
    class FakeConnection:
        def execute(self, _sql):
            return self

        def fetchone(self):
            return {
                "runtime_state": state_relation,
                "runtime_aliases": alias_relation,
                    "cleanup_receipts": "cleanup_receipts_table",
                "paper_chunks": "paper_chunks_table",
            }

    class FakePool:
        def wait(self, timeout):
            assert timeout == 10

        class _Connection:
            def __enter__(self):
                return FakeConnection()

            def __exit__(self, *_args):
                return False

        def connection(self):
            return self._Connection()

    monkeypatch.setattr(postgres_status_store, "_pool", lambda: FakePool())
    with pytest.raises(RuntimeError, match=missing_name):
        postgres_status_store.initialize_pool()


def test_sqlite_adapter_rolls_back_failed_transaction_and_round_trips_json(tmp_path):
    path = tmp_path / "status.sqlite3"
    with pytest.raises(RuntimeError):
        with sqlite_status_store.write_transaction(path) as conn:
            state = {"status": "ready", "legacy": {"id": "opaque:legacy"}}
            conn.execute(
                "INSERT INTO paper_statuses(owner_id,paper_id,data) VALUES(?,?,?)",
                ("owner", "opaque:legacy", json.dumps(state)),
            )
            raise RuntimeError("rollback fixture")
    with sqlite_status_store.write_transaction(path) as conn:
        assert conn.execute("SELECT count(*) FROM paper_statuses").fetchone()[0] == 0
        state = {"status": "ready", "legacy": {"id": "opaque:legacy"}}
        conn.execute(
            "INSERT INTO paper_statuses(owner_id,paper_id,data) VALUES(?,?,?)",
            ("owner", "opaque:legacy", json.dumps(state)),
        )
    with sqlite_status_store.readonly_connection(path) as conn:
        result = json.loads(conn.execute("SELECT data FROM paper_statuses").fetchone()["data"])
    assert result == state


def test_sqlite_alias_foreign_key_cascade_is_owner_scoped(tmp_path):
    path = tmp_path / "status.sqlite3"
    with sqlite_status_store.write_transaction(path) as conn:
        for owner_id in ("owner-a", "owner-b"):
            conn.execute(
                "INSERT INTO paper_statuses(owner_id,paper_id,data) VALUES(?,?,?)",
                (owner_id, "canonical-paper", json.dumps({"owner": owner_id})),
            )
            conn.execute(
                "INSERT INTO paper_status_aliases(owner_id,alias_key,paper_id) VALUES(?,?,?)",
                (owner_id, "shared-alias", "canonical-paper"),
            )
        conn.execute(
            "DELETE FROM paper_statuses WHERE owner_id=? AND paper_id=?",
            ("owner-a", "canonical-paper"),
        )
        mappings = conn.execute(
            "SELECT owner_id,paper_id FROM paper_status_aliases ORDER BY owner_id"
        ).fetchall()
    assert [(row["owner_id"], row["paper_id"]) for row in mappings] == [
        ("owner-b", "canonical-paper")
    ]


def test_existing_sqlite_status_database_without_alias_table_remains_readable(tmp_path):
    import sqlite3

    path = tmp_path / "legacy-status.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE paper_statuses (owner_id TEXT NOT NULL, paper_id TEXT NOT NULL, "
            "data TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
            "PRIMARY KEY(owner_id,paper_id))"
        )
        conn.execute(
            "INSERT INTO paper_statuses(owner_id,paper_id,data) VALUES(?,?,?)",
            ("owner", "opaque:legacy", json.dumps({"status": "ready"})),
        )

    with sqlite_status_store.readonly_connection(path) as conn:
        assert json.loads(conn.execute("SELECT data FROM paper_statuses").fetchone()["data"]) == {"status": "ready"}
    with sqlite_status_store.write_transaction(path) as conn:
        assert conn.execute("SELECT count(*) FROM paper_statuses").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM paper_status_aliases").fetchone()[0] == 0


def test_pipeline_can_read_legacy_sqlite_status_before_alias_table_exists(monkeypatch, tmp_path):
    import sqlite3

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    path = tmp_path / "status.sqlite3"
    state = {"status": "ready", "canonical_paper_id": "opaque:paper"}
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE paper_statuses (owner_id TEXT NOT NULL, paper_id TEXT NOT NULL, "
            "data TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
            "PRIMARY KEY(owner_id,paper_id))"
        )
        conn.execute(
            "INSERT INTO paper_statuses(owner_id,paper_id,data) VALUES(?,?,?)",
            ("owner", "opaque:paper", json.dumps(state)),
        )

    status = pipeline.get_ingestion_status_for_caller("owner", legacy_keys=("opaque:paper",))
    assert status is not None
    assert status["status"] == "ready"
    assert status["paper_id"] == "opaque:paper"
def test_postgres_alias_cleanup_uses_migration_paper_id_column(monkeypatch):
    from contextlib import contextmanager
    from pathlib import Path
    from backend import postgres_status_store

    schema = Path('supabase/migrations/20261216134926_paper_ingestion_runtime_aliases.sql').read_text()
    assert 'paper_id text NOT NULL' in schema
    assert 'canonical_paper_id' not in schema
    statements = []

    class Cursor:
        rowcount = 1
        def __init__(self, row=None):
            self.row = row
        def fetchone(self):
            return self.row if self.row is not None else {'cnt': 0}

    class Transaction:
        def execute(self, query, params):
            statements.append((query, params))
            if query.startswith('SELECT state FROM app_private.paper_ingestion_runtime_state'):
                return Cursor({'state': {'paper_id': 'paper-a', 'job_id': 'job-a', 'evaluation_cleanup_job_id': 'job-a',
                                         'evaluation_cleanup_vector_generation_ids': [], 'evaluation_cleanup_graph_generation_ids': []}})
            if query.startswith('SELECT id, owner_id FROM public.papers') or query.startswith('DELETE FROM public.papers'):
                return Cursor({'id': 'paper-a', 'owner_id': 'owner-a'})
            return Cursor()

    @contextmanager
    def transaction():
        yield Transaction()

    monkeypatch.setattr(postgres_status_store, 'write_transaction', transaction)
    result = postgres_status_store.delete_paper_status_and_aliases('owner-a', 'paper-a', expected_job_id='job-a')
    assert result['aliases_remaining'] == 0
    alias_queries = [query for query, _ in statements if 'paper_ingestion_runtime_aliases' in query]
    assert len(alias_queries) == 2
    assert all('owner_id = ? AND paper_id = ?' in query for query in alias_queries)
    assert all(params == ('owner-a', 'paper-a') for query, params in statements if 'paper_ingestion_runtime_aliases' in query)
