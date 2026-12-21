"""Local adversarial checks for evaluation cleanup. No external services are used."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path

import pytest

from backend import pipeline, postgres_status_store, postgres_vector_store
from backend.evaluation import run_real_eval


OWNER = "00000000-0000-0000-0000-0000000000aa"
OTHER = "00000000-0000-0000-0000-0000000000cc"
PAPER = "00000000-0000-0000-0000-0000000000bb"
OTHER_PAPER = "00000000-0000-0000-0000-0000000000dd"
JOB = "evaluation-job"


def test_receipt_migration_is_private_and_job_scoped():
    schema = Path("supabase/migrations/20261220000001_evaluation_cleanup_receipts.sql").read_text()
    assert "PRIMARY KEY (owner_id, paper_id, job_id)" in schema
    assert "vector_generation_ids jsonb NOT NULL" in schema
    assert "graph_generation_ids jsonb NOT NULL" in schema
    assert "state text NOT NULL DEFAULT 'completed'" in schema
    assert "completed_at timestamptz NOT NULL" in schema
    assert "FORCE ROW LEVEL SECURITY" in schema
    assert "GRANT SELECT, INSERT ON TABLE app_private.paper_evaluation_cleanup_receipts" in schema
    assert "GRANT SELECT, DELETE ON TABLE public.papers TO researchgraph_runtime" in schema
    assert "FOR SELECT TO researchgraph_runtime" in schema
    assert "FOR DELETE TO researchgraph_runtime" in schema
    assert "owner_id::text = nullif(current_setting('rg.cleanup_owner_id', true), '')" in schema
    assert "s.state->>'evaluation_cleanup_job_id'" in schema
    assert "SECURITY DEFINER" not in schema


@pytest.mark.parametrize("rows,expected", [
    ([], 0),
    ([(OTHER, PAPER, "old")], 0),
    ([(OWNER, OTHER_PAPER, "old")], 0),
    ([(OWNER, PAPER, "untracked")], 1),
    ([(OWNER, PAPER, "untracked"), (OTHER, PAPER, "old")], 1),
])
def test_all_generation_count_uses_database_owner_and_paper(monkeypatch, rows, expected):
    seen = []

    class Connection:
        def execute(self, query, params):
            seen.append((query, params))
            class Cursor:
                def fetchone(self):
                    return {"total": sum(o == params[0] and p == params[1] for o, p, _g in rows)}
            return Cursor()

    @contextmanager
    def connection():
        yield Connection()

    monkeypatch.setattr(postgres_vector_store.database, "readonly_connection", connection)
    coll = postgres_vector_store.PostgresVectorCollection(
        embedding_model="gemini-embedding-001", embedding_dimension=768, schema_version="test",
    )
    assert coll.count_paper_rows(OWNER, PAPER) == expected
    sql, params = seen[0]
    assert "owner_id = %s::uuid AND paper_uuid = %s::uuid" in sql
    assert "generation_id" not in sql and "embedding_model" not in sql
    assert params == (OWNER, PAPER)


def test_all_generation_count_query_failure_propagates(monkeypatch):
    class Connection:
        def execute(self, *_args):
            raise RuntimeError("database unavailable")

    @contextmanager
    def connection():
        yield Connection()

    monkeypatch.setattr(postgres_vector_store.database, "readonly_connection", connection)
    coll = postgres_vector_store.PostgresVectorCollection(
        embedding_model="gemini-embedding-001", embedding_dimension=768, schema_version="test",
    )
    with pytest.raises(RuntimeError, match="database unavailable"):
        coll.count_paper_rows(OWNER, PAPER)


def test_preclaim_paper_is_left_for_manual_review():
    result = run_real_eval._cleanup_eval_record(
        {"paper_id": PAPER, "job_id": ""}, owner_id=OWNER,
        collection=None, neo4j_driver=None,
        staging_url="https://staging.invalid", staging_key="test", jwt_a="test",
        delete_status_fn=lambda *_a, **_k: pytest.fail("must not delete"), requests_mod=None,
    )
    assert len(result) == 1
    assert OWNER in result[0] and PAPER in result[0]
    assert "manual review" in result[0]


class _TxResult:
    def __init__(self, row=None, count=1):
        self.row = row
        self.rowcount = count

    def fetchone(self):
        return self.row


class _ReceiptDB:
    def __init__(self):
        self.states = {(OWNER, PAPER): {
            "paper_id": PAPER, "job_id": JOB, "evaluation_cleanup_job_id": JOB,
            "evaluation_cleanup_vector_generation_ids": ["vgen-eval"],
            "evaluation_cleanup_graph_generation_ids": ["ggen-eval"],
        }}
        self.aliases = {(OWNER, PAPER): 1, (OTHER, PAPER): 1}
        self.papers = {(OWNER, PAPER): 1, (OTHER, PAPER): 1}
        self.vectors = {}
        self.paper_read_override = None
        self.paper_delete_override = None
        self.receipts = {}
        self.fail_on = None

    def lock_keys(self, owner, papers):
        assert owner == OWNER and papers == [PAPER]

    def execute(self, query, params=()):
        if self.fail_on and self.fail_on in query:
            raise RuntimeError("injected transaction failure")
        key = tuple(params[:2])
        if query.startswith("SELECT set_config"):
            return _TxResult()
        if query.startswith("SELECT id, owner_id FROM public.papers"):
            if self.paper_read_override is not None:
                return _TxResult(self.paper_read_override)
            return _TxResult({"id": key[1], "owner_id": key[0]} if key in self.papers else None)
        if query.startswith("DELETE FROM public.papers"):
            if self.paper_delete_override is not None:
                return _TxResult(self.paper_delete_override)
            existed = self.papers.pop(key, None)
            return _TxResult({"id": key[1], "owner_id": key[0]} if existed else None)
        if query.startswith("SELECT COUNT(*) AS cnt FROM app_private.paper_chunks"):
            return _TxResult({"cnt": self.vectors.get(key, 0)})
        if query.startswith("SELECT state FROM"):
            state = self.states.get(key)
            return _TxResult({"state": deepcopy(state)} if state else None)
        if query.startswith("SELECT owner_id, paper_id, job_id"):
            return _TxResult(self.receipts.get(tuple(params)))
        if query.startswith("DELETE FROM app_private.paper_ingestion_runtime_aliases"):
            return _TxResult(count=self.aliases.pop(key, 0))
        if query.startswith("DELETE FROM app_private.paper_ingestion_runtime_state"):
            return _TxResult(count=int(self.states.pop(key, None) is not None))
        if query.startswith("SELECT COUNT(*)"):
            table = self.aliases if "aliases" in query else self.states
            return _TxResult({"cnt": int(key in table)})
        if query.startswith("INSERT INTO app_private.paper_evaluation_cleanup_receipts"):
            owner, paper, job, vectors, graphs = params
            receipt_key = (owner, paper, job)
            if receipt_key in self.receipts:
                raise RuntimeError("duplicate receipt")
            self.receipts[receipt_key] = {
                "owner_id": owner, "paper_id": paper, "job_id": job,
                "vector_generation_ids": json.loads(vectors),
                "graph_generation_ids": json.loads(graphs),
                "state": "completed", "completed_at": "now",
            }
            return _TxResult()
        raise AssertionError(query)


@pytest.fixture
def receipt_db(monkeypatch):
    db = _ReceiptDB()

    @contextmanager
    def transaction():
        before = deepcopy((db.states, db.aliases, db.papers, db.vectors, db.receipts))
        try:
            yield db
        except Exception:
            db.states, db.aliases, db.papers, db.vectors, db.receipts = before
            raise

    monkeypatch.setattr(postgres_status_store, "write_transaction", transaction)
    monkeypatch.setattr(postgres_status_store, "readonly_connection", transaction)
    return db


@pytest.mark.parametrize("change", ["wrong_job", "wrong_marker", "wrong_paper", "missing_status"])
def test_job_fenced_final_delete_rejects_inconsistent_status(receipt_db, change):
    if change == "wrong_marker":
        receipt_db.states[(OWNER, PAPER)]["evaluation_cleanup_job_id"] = "other-job"
    if change == "wrong_paper":
        receipt_db.states[(OWNER, PAPER)]["paper_id"] = OTHER_PAPER
    if change == "missing_status":
        receipt_db.states.clear()
    result = postgres_status_store.delete_paper_status_and_aliases(
        OWNER, PAPER, expected_job_id="other-job" if change == "wrong_job" else JOB,
    )
    assert result["status"].startswith("rejected_")
    assert receipt_db.aliases[(OWNER, PAPER)] == 1
    assert receipt_db.papers[(OWNER, PAPER)] == 1
    assert receipt_db.receipts == {}


def test_final_delete_receipt_is_atomic_and_duplicate_is_idempotent(receipt_db):
    receipt_db.fail_on = "INSERT INTO app_private.paper_evaluation_cleanup_receipts"
    with pytest.raises(RuntimeError, match="injected transaction failure"):
        postgres_status_store.delete_paper_status_and_aliases(OWNER, PAPER, expected_job_id=JOB)
    assert (OWNER, PAPER) in receipt_db.states and (OWNER, PAPER) in receipt_db.aliases
    assert (OWNER, PAPER) in receipt_db.papers
    receipt_db.fail_on = None
    first = postgres_status_store.delete_paper_status_and_aliases(OWNER, PAPER, expected_job_id=JOB)
    assert first["status"] == "deleted"
    assert (OWNER, PAPER) not in receipt_db.states
    assert (OWNER, PAPER) not in receipt_db.papers
    assert (OTHER, PAPER) in receipt_db.aliases
    receipt = receipt_db.receipts[(OWNER, PAPER, JOB)]
    assert receipt["vector_generation_ids"] == ["vgen-eval"]
    assert receipt["graph_generation_ids"] == ["ggen-eval"]
    assert postgres_status_store.get_evaluation_cleanup_receipt(OWNER, PAPER, JOB) == receipt
    second = postgres_status_store.delete_paper_status_and_aliases(OWNER, PAPER, expected_job_id=JOB)
    assert second == {"status": "already_completed", "receipt": receipt}


@pytest.mark.parametrize("failure", ["owner_changed", "no_returned_row", "wrong_identity"])
def test_delete_verification_failure_rolls_back(receipt_db, monkeypatch, failure):
    original = receipt_db.execute
    calls = []

    def execute(query, params=()):
        calls.append((query, params))
        if query.startswith("SELECT id, owner_id FROM public.papers"):
            assert "FOR UPDATE" not in query
        if query.startswith("DELETE FROM public.papers"):
            assert "WHERE owner_id = ?::uuid AND id = ?::uuid" in query
            assert "RETURNING id, owner_id" in query
            assert params == (OWNER, PAPER)
            if failure == "owner_changed":
                # Model the row no longer matching the owner predicate at DELETE.
                receipt_db.papers.pop((OWNER, PAPER))
                return _TxResult()
            result = original(query, params)
            assert result.fetchone() == {"id": PAPER, "owner_id": OWNER}
            return _TxResult(None if failure == "no_returned_row" else {"id": PAPER, "owner_id": OTHER})
        return original(query, params)

    monkeypatch.setattr(receipt_db, "execute", execute)
    with pytest.raises(RuntimeError, match="owned row"):
        postgres_status_store.delete_paper_status_and_aliases(OWNER, PAPER, expected_job_id=JOB)
    assert (OWNER, PAPER) in receipt_db.papers
    assert (OWNER, PAPER) in receipt_db.states
    assert (OWNER, PAPER) in receipt_db.aliases
    assert receipt_db.receipts == {}
    assert not any(q.startswith("DELETE FROM app_private") for q, _ in calls)


@pytest.mark.parametrize("value", [0, 1, None, {}, {"cnt": None}, {"cnt": "0"},
                                  {"cnt": False}, {"cnt": -1}, {"cnt": 0.0}, "exception"])
def test_initial_graph_absence_requires_explicit_integer_zero(monkeypatch, value):
    monkeypatch.setattr(pipeline, "retire_evaluation_generations", lambda *_a, **_k: {"vector": [], "graph": []})
    finalized = []

    class Session(_GraphSession):
        def run(self, query, **_kwargs):
            if "RETURN count(n)" not in query:
                return _GraphResult()
            if value == "exception":
                raise RuntimeError("query unavailable")
            row = {"cnt": value} if type(value) is int else value
            return type("Result", (), {"single": lambda self: row})()

    class Driver:
        def session(self):
            return Session()

    result = run_real_eval._cleanup_eval_record(
        {"paper_id": PAPER, "job_id": JOB}, owner_id=OWNER,
        collection=_Collection(), neo4j_driver=Driver(),
        staging_url="https://staging.invalid", staging_key="test", jwt_a="test",
        delete_status_fn=lambda *_a, **_k: (finalized.append(True), {"status": "deleted"})[1],
        requests_mod=_Rest(),
    )
    assert (result == []) is (type(value) is int and value == 0)
    assert bool(finalized) is (type(value) is int and value == 0)


class _GraphResult:
    def consume(self):
        return None

    def single(self):
        return {"cnt": 0}


class _GraphSession:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def run(self, _query, **_kwargs):
        return _GraphResult()


class _GraphDriver:
    def session(self):
        return _GraphSession()


class _Response:
    def __init__(self, code, rows):
        self.status_code = code
        self.rows = rows

    def json(self):
        return self.rows


class _Rest:
    def __init__(self, *, pre_rows=None, deleted_rows=None, post_rows=None):
        self.pre_rows = [{"id": PAPER, "owner_id": OWNER}] if pre_rows is None else pre_rows
        self.deleted_rows = [{"id": PAPER, "owner_id": OWNER}] if deleted_rows is None else deleted_rows
        self.post_rows = [] if post_rows is None else post_rows
        self.get_calls = 0
        self.delete_calls = 0

    def get(self, _url, *, params, **_kwargs):
        assert params == {"id": f"eq.{PAPER}", "owner_id": f"eq.{OWNER}", "select": "id,owner_id"}
        self.get_calls += 1
        return _Response(200, self.pre_rows if self.get_calls == 1 else self.post_rows)

    def delete(self, _url, *, params, headers, **_kwargs):
        assert params == {"id": f"eq.{PAPER}", "owner_id": f"eq.{OWNER}", "select": "id,owner_id"}
        assert headers["Prefer"] == "return=representation"
        self.delete_calls += 1
        return _Response(200, self.deleted_rows)


class _Collection:
    def __init__(self, count=0, failure=False):
        self.count = count
        self.failure = failure

    def count_paper_rows(self, owner, paper):
        assert (owner, paper) == (OWNER, PAPER)
        if self.failure:
            raise RuntimeError("database unavailable")
        return self.count


@pytest.mark.parametrize("count,failure", [(1, False), (0, True)])
def test_final_vector_gate_blocks_paper_delete(monkeypatch, count, failure):
    monkeypatch.setattr(pipeline, "retire_evaluation_generations", lambda *_a, **_k: {"vector": [], "graph": []})
    rest = _Rest()
    result = run_real_eval._cleanup_eval_record(
        {"paper_id": PAPER, "job_id": JOB}, owner_id=OWNER,
        collection=_Collection(count, failure), neo4j_driver=_GraphDriver(),
        staging_url="https://staging.invalid", staging_key="test", jwt_a="test",
        delete_status_fn=lambda *_a, **_k: pytest.fail("status must remain"), requests_mod=rest,
    )
    assert any("pgvector final" in e for e in result)
    assert rest.delete_calls == 0


@pytest.mark.parametrize("case", [
    "wrong_owner_on_read", "missing_paper", "missing_delete_result",
    "wrong_owner_on_delete", "wrong_paper_on_delete", "unexpected_vector_row",
])
def test_owner_scoped_paper_deletion_fails_closed(receipt_db, case):
    if case == "wrong_owner_on_read":
        receipt_db.paper_read_override = {"id": PAPER, "owner_id": OTHER}
    elif case == "missing_paper":
        receipt_db.papers.pop((OWNER, PAPER))
    elif case == "missing_delete_result":
        receipt_db.paper_delete_override = None
        receipt_db.papers.pop((OWNER, PAPER))
        receipt_db.paper_read_override = {"id": PAPER, "owner_id": OWNER}
    elif case == "wrong_owner_on_delete":
        receipt_db.paper_delete_override = {"id": PAPER, "owner_id": OTHER}
    elif case == "wrong_paper_on_delete":
        receipt_db.paper_delete_override = {"id": OTHER_PAPER, "owner_id": OWNER}
    elif case == "unexpected_vector_row":
        receipt_db.vectors[(OWNER, PAPER)] = 1
    try:
        result = postgres_status_store.delete_paper_status_and_aliases(
            OWNER, PAPER, expected_job_id=JOB,
        )
        assert result["status"].startswith("rejected_")
    except RuntimeError as exc:
        assert "owned row" in str(exc)
    assert (OWNER, PAPER) in receipt_db.states
    assert (OWNER, PAPER) in receipt_db.aliases
    assert (OTHER, PAPER) in receipt_db.papers
    assert (OTHER, PAPER) in receipt_db.aliases
    assert receipt_db.receipts == {}


@pytest.mark.parametrize("receipt,vector_count", [(None, 0), ("valid", 1), ("valid", 0)])
def test_restart_requires_receipt_and_rechecks_remote_resources(monkeypatch, receipt, vector_count):
    monkeypatch.setattr(pipeline, "retire_evaluation_generations", lambda *_a, **_k: (_ for _ in ()).throw(pipeline.PipelineError("missing")))
    monkeypatch.setattr(pipeline, "get_ingestion_status", lambda *_a: None)
    value = None if receipt is None else {
        "owner_id": OWNER, "paper_id": PAPER, "job_id": JOB,
        "vector_generation_ids": [], "graph_generation_ids": [],
        "state": "completed", "completed_at": "now",
    }
    monkeypatch.setattr(postgres_status_store, "get_evaluation_cleanup_receipt", lambda *_a: value)
    rest = _Rest(pre_rows=[])
    result = run_real_eval._cleanup_eval_record(
        {"paper_id": PAPER, "job_id": JOB}, owner_id=OWNER,
        collection=_Collection(vector_count), neo4j_driver=_GraphDriver(),
        staging_url="https://staging.invalid", staging_key="test", jwt_a="test",
        delete_status_fn=lambda *_a, **_k: pytest.fail("must not delete again"), requests_mod=rest,
    )
    assert (result == []) is (receipt == "valid" and vector_count == 0)
    assert rest.delete_calls == 0


def test_duplicate_cleanup_uses_receipt_after_other_attempt_commits(monkeypatch):
    # Attempt B retired generations before A committed its final receipt.
    monkeypatch.setattr(pipeline, "retire_evaluation_generations", lambda *_a, **_k: {"vector": [], "graph": []})
    monkeypatch.setattr(pipeline, "get_ingestion_status", lambda *_a: None)
    monkeypatch.setattr(postgres_status_store, "get_evaluation_cleanup_receipt", lambda *_a: {
        "owner_id": OWNER, "paper_id": PAPER, "job_id": JOB,
        "vector_generation_ids": [], "graph_generation_ids": [],
        "state": "completed", "completed_at": "now",
    })
    rest = _Rest(pre_rows=[])
    assert run_real_eval._cleanup_eval_record(
        {"paper_id": PAPER, "job_id": JOB}, owner_id=OWNER,
        collection=_Collection(), neo4j_driver=_GraphDriver(),
        staging_url="https://staging.invalid", staging_key="test", jwt_a="test",
        delete_status_fn=lambda *_a, **_k: {"status": "already_completed", "receipt": {
            "owner_id": OWNER, "paper_id": PAPER, "job_id": JOB,
            "vector_generation_ids": [], "graph_generation_ids": [],
            "state": "completed", "completed_at": "now",
        }}, requests_mod=rest,
    ) == []
    assert rest.delete_calls == 0
