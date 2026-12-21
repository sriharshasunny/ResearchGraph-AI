from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from backend import postgres_vector_store as store

OWNER_A = "00000000-0000-4000-8000-000000000001"
OWNER_B = "00000000-0000-4000-8000-000000000002"
PAPER_A = "11111111-1111-4111-8111-111111111111"


def _collection():
    return store.PostgresVectorCollection(
        embedding_model="gemini-embedding-001",
        embedding_dimension=768,
        schema_version="supabase-pgvector-v1",
    )


def _metadata():
    return {
        "owner_id": OWNER_A,
        "paper_uuid": PAPER_A,
        "paper_id": PAPER_A,
        "generation_id": "vgen_000001_fixture",
        "generation_seq": 1,
        "chunk_id": "chunk-fixture",
        "chunk_index": 0,
        "embedding_model": "gemini-embedding-001",
        "embedding_dimension": 768,
        "chunker_version": "v1",
        "content_hash": "content-hash",
        "content_fingerprint": "content-fingerprint",
        "text_fingerprint": "text-fingerprint",
        "metadata_fingerprint": "metadata-fingerprint",
    }


def test_vector_literal_requires_exact_dimension_and_finite_numbers():
    assert store._vector_literal([0.25, 0.75], 2) == "[0.25,0.75]"
    with pytest.raises(store.PgVectorStoreError, match="dimension mismatch"):
        store._vector_literal([0.25], 2)
    with pytest.raises(store.PgVectorStoreError, match="finite numeric"):
        store._vector_literal([float("nan")], 1)
    with pytest.raises(store.PgVectorStoreError, match="finite numeric"):
        store._vector_literal([True], 1)


def test_parse_vector_and_reject_invalid_values():
    assert store._parse_vector("[0.25,0.75]") == [0.25, 0.75]
    with pytest.raises(store.PgVectorStoreError, match="invalid vector"):
        store._parse_vector("not-a-vector")
    with pytest.raises(store.PgVectorStoreError, match="non-finite"):
        store._parse_vector("[NaN]")


def test_owner_filter_guard_supports_pipeline_nested_and_or_shape():
    where = {
        "$and": [
            {"owner_id": OWNER_A},
            {"$or": [
                {"$and": [{"paper_uuid": PAPER_A}, {"generation_id": "v1"}]},
                {"$and": [{"paper_uuid": PAPER_A}, {"generation_id": "v2"}]},
            ]},
        ]
    }
    assert store._owner_is_guaranteed(where, OWNER_A)
    assert not store._owner_is_guaranteed(where, OWNER_B)

    unsafe_or = {
        "$or": [
            {"$and": [{"owner_id": OWNER_A}, {"paper_uuid": PAPER_A}]},
            {"paper_uuid": PAPER_A},
        ]
    }
    assert not store._owner_is_guaranteed(unsafe_or, OWNER_A)


def test_where_compiler_uses_allowlisted_columns_and_parameters():
    where = {
        "$and": [
            {"owner_id": OWNER_A},
            {"paper_uuid": PAPER_A},
            {"generation_id": "vgen_1"},
        ]
    }
    sql, params = store._compile_where(where)
    assert "owner_id = %s::uuid" in sql
    assert "paper_uuid = %s::uuid" in sql
    assert "generation_id = %s" in sql
    assert params == [OWNER_A, PAPER_A, "vgen_1"]

    with pytest.raises(store.PgVectorStoreError, match="Unsupported"):
        store._compile_where({"owner_id": OWNER_A, "dangerous_column; DROP TABLE papers": "x"})
    with pytest.raises(store.PgVectorStoreError, match="Unsupported operator"):
        store._compile_where({"owner_id": OWNER_A, "paper_uuid": {"$in": [PAPER_A]}})


def test_collection_enforces_fixed_schema_dimension():
    with pytest.raises(store.PgVectorStoreError, match="must be 768"):
        store.PostgresVectorCollection(
            embedding_model="gemini-embedding-001",
            embedding_dimension=512,
            schema_version="supabase-pgvector-v1",
        )


def test_query_is_parameterized_and_scoped_to_owner(monkeypatch):
    calls = []
    rows = [{
        "record_id": "record-1",
        "content": "A private passage",
        "metadata": _metadata(),
        "distance": 0.12,
    }]

    class FakeConnection:
        def execute(self, sql, params=()):
            calls.append((sql, params))
            return SimpleNamespace(fetchall=lambda: rows)

    @contextmanager
    def fake_connection():
        yield FakeConnection()

    monkeypatch.setattr(store.database, "readonly_connection", fake_connection)
    collection = _collection()
    result = collection.query(
        query_embeddings=[[0.1] * 768],
        n_results=8,
        where={"$and": [
            {"owner_id": OWNER_A},
            {"paper_uuid": PAPER_A},
            {"generation_id": "vgen_000001_fixture"},
        ]},
        include=["documents", "metadatas", "distances"],
    )

    assert result["ids"] == [["record-1"]]
    assert result["documents"] == [["A private passage"]]
    assert result["metadatas"][0][0]["owner_id"] == OWNER_A
    assert result["distances"] == [[0.12]]
    sql, params = calls[0]
    assert "(embedding OPERATOR(extensions.<=>) %s::extensions.vector(768)) AS distance" in sql
    assert "ORDER BY embedding OPERATOR(extensions.<=>) %s::extensions.vector(768)" in sql
    assert " embedding <=> " not in sql
    assert "owner_id = %s::uuid" in sql
    assert OWNER_A in params
    assert OWNER_B not in params


def test_query_rejects_unscoped_and_mixed_owner_filters():
    collection = _collection()
    with pytest.raises(store.PgVectorStoreError, match="authenticated owner"):
        collection.query(
            query_embeddings=[[0.1] * 768],
            n_results=8,
            where={"paper_uuid": PAPER_A},
        )
    with pytest.raises(store.PgVectorStoreError, match="authenticated owner"):
        collection.query(
            query_embeddings=[[0.1] * 768],
            n_results=8,
            where={"$and": [{"owner_id": OWNER_A}, {"owner_id": OWNER_B}]},
        )


def test_upsert_writes_canonical_fields_and_json_metadata(monkeypatch):
    calls = []

    class FakeConnection:
        def execute(self, sql, params=()):
            calls.append((sql, params))
            if sql.startswith("SELECT state FROM app_private.paper_ingestion_runtime_state"):
                return SimpleNamespace(fetchone=lambda: None)
            return SimpleNamespace()

    @contextmanager
    def fake_transaction():
        yield FakeConnection()

    monkeypatch.setattr(store.database, "write_transaction", fake_transaction)
    collection = _collection()
    collection.upsert(
        ids=["record-1"],
        documents=["A private passage"],
        metadatas=[_metadata()],
        embeddings=[[0.1] * 768],
    )

    assert len(calls) == 2
    assert "FOR UPDATE" in calls[0][0]
    assert calls[0][1] == (OWNER_A, PAPER_A)
    sql, params = calls[1]
    assert "INSERT INTO app_private.paper_chunks" in sql
    assert "ON CONFLICT (owner_id, paper_uuid, generation_id, chunk_id) DO UPDATE" in sql
    assert params[0:4] == (OWNER_A, PAPER_A, "vgen_000001_fixture", 1)
    assert params[4] == "record-1"
    assert store._parse_vector(params[8]) == pytest.approx([0.1] * 768)
    assert '"owner_id":"' + OWNER_A + '"' in params[-1]


@pytest.mark.parametrize("state,job,allowed", [
    ({"evaluation_cleanup_job_id": "job-1"}, None, False),
    ({"job_id": "job-2", "active_pending_vector_generation_id": "vgen_000001_fixture",
      "pending_vector_generations": [{"generation_id": "vgen_000001_fixture", "job_id": "job-2"}]}, "job-1", False),
    ({"job_id": "job-1", "active_pending_vector_generation_id": "vgen_000001_fixture",
      "pending_vector_generations": [{"generation_id": "vgen_000001_fixture", "job_id": "job-1"}]}, "job-1", True),
])
def test_upsert_fences_cleanup_and_wrong_job_before_insert(monkeypatch, state, job, allowed):
    calls = []

    class FakeConnection:
        def lock_keys(self, owner, papers):
            calls.append(("lock", owner, papers))

        def execute(self, sql, params=()):
            calls.append((sql, params))
            if sql.startswith("SELECT state FROM app_private.paper_ingestion_runtime_state"):
                return SimpleNamespace(fetchone=lambda: {"state": state})
            return SimpleNamespace()

    @contextmanager
    def transaction():
        yield FakeConnection()

    monkeypatch.setattr(store.database, "write_transaction", transaction)
    method = _collection().upsert_for_job if job else _collection().upsert
    kwargs = {"expected_job_id": job} if job else {}
    if allowed:
        method(ids=["record-1"], documents=["Private text"], metadatas=[_metadata()],
               embeddings=[[0.1] * 768], **kwargs)
        assert any(item[0].startswith("INSERT INTO app_private.paper_chunks") for item in calls if len(item) == 2)
    else:
        with pytest.raises(store.PgVectorStoreError):
            method(ids=["record-1"], documents=["Private text"], metadatas=[_metadata()],
                   embeddings=[[0.1] * 768], **kwargs)
        assert not any(item[0].startswith("INSERT INTO app_private.paper_chunks") for item in calls if len(item) == 2)
    assert calls[0] == ("lock", OWNER_A, [PAPER_A])
    assert "FOR UPDATE" in calls[1][0]


def test_vector_writer_waits_for_cleanup_lock_then_observes_fence(monkeypatch):
    import threading

    paper_lock = threading.Lock()
    cleanup_started = threading.Event()
    writer_waiting = threading.Event()
    release_cleanup = threading.Event()
    inserted = []
    writer_errors = []
    state = {"evaluation_cleanup_job_id": None}

    class Connection:
        def lock_keys(self, owner, papers):
            assert (owner, papers) == (OWNER_A, [PAPER_A])
            writer_waiting.set()
            paper_lock.acquire()

        def execute(self, sql, _params=()):
            if sql.startswith("SELECT state FROM app_private.paper_ingestion_runtime_state"):
                return SimpleNamespace(fetchone=lambda: {"state": dict(state)})
            if sql.startswith("INSERT INTO app_private.paper_chunks"):
                inserted.append(sql)
            return SimpleNamespace()

    @contextmanager
    def transaction():
        conn = Connection()
        try:
            yield conn
        finally:
            if paper_lock.locked():
                paper_lock.release()

    def cleanup():
        paper_lock.acquire()
        cleanup_started.set()
        assert release_cleanup.wait(5)
        state["evaluation_cleanup_job_id"] = "job-1"
        paper_lock.release()

    def writer():
        try:
            _collection().upsert(ids=["record-1"], documents=["Private text"],
                                 metadatas=[_metadata()], embeddings=[[0.1] * 768])
        except Exception as exc:
            writer_errors.append(exc)

    monkeypatch.setattr(store.database, "write_transaction", transaction)
    cleanup_thread = threading.Thread(target=cleanup)
    writer_thread = threading.Thread(target=writer)
    cleanup_thread.start()
    assert cleanup_started.wait(5)
    writer_thread.start()
    assert writer_waiting.wait(5)
    assert inserted == []
    release_cleanup.set()
    cleanup_thread.join(5)
    writer_thread.join(5)
    assert not cleanup_thread.is_alive() and not writer_thread.is_alive()
    assert len(writer_errors) == 1
    assert isinstance(writer_errors[0], store.PgVectorStoreError)
    assert "fenced vector writes" in str(writer_errors[0])
    assert inserted == []


def test_upsert_rejects_wrong_embedding_model_and_mismatched_batches(monkeypatch):
    collection = _collection()
    with pytest.raises(store.PgVectorStoreError, match="identical lengths"):
        collection.upsert(ids=["x"], documents=[], metadatas=[], embeddings=[])

    wrong = _metadata()
    wrong["embedding_model"] = "different-model"
    with pytest.raises(store.PgVectorStoreError, match="model or dimension"):
        collection.upsert(
            ids=["record-1"],
            documents=["Private text"],
            metadatas=[wrong],
            embeddings=[[0.1] * 768],
        )


def test_get_and_delete_are_owner_scoped(monkeypatch):
    read_calls = []
    delete_calls = []

    class FakeConnection:
        def execute(self, sql, params=()):
            read_calls.append((sql, params))
            return SimpleNamespace(fetchall=lambda: [{
                "record_id": "record-1",
                "content": "Private passage",
                "metadata": _metadata(),
            }])

    @contextmanager
    def fake_read():
        yield FakeConnection()

    @contextmanager
    def fake_write():
        yield FakeConnectionForDelete()

    class FakeConnectionForDelete:
        def execute(self, sql, params=()):
            delete_calls.append((sql, params))
            return SimpleNamespace()

    monkeypatch.setattr(store.database, "readonly_connection", fake_read)
    monkeypatch.setattr(store.database, "write_transaction", fake_write)
    collection = _collection()
    rows = collection.get(
        where={"$and": [
            {"owner_id": OWNER_A},
            {"paper_uuid": PAPER_A},
            {"generation_id": "vgen_000001_fixture"},
        ]},
        limit=10,
        include=["documents", "metadatas"],
    )
    assert rows["ids"] == ["record-1"]
    assert rows["documents"] == ["Private passage"]
    assert read_calls[0][0].find("embedding_model = %s") >= 0

    collection.delete(where={"$and": [{"owner_id": OWNER_A}, {"paper_uuid": PAPER_A}]})
    assert "DELETE FROM app_private.paper_chunks" in delete_calls[0][0]
    assert OWNER_A in delete_calls[0][1]

    with pytest.raises(store.PgVectorStoreError, match="authenticated owner"):
        collection.get(where={"paper_uuid": PAPER_A})
