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


@pytest.fixture
def heartbeat_database(monkeypatch):
    catalog = {
        "vector_version": "0.8.2",
        "chunks_table": "app_private.paper_chunks",
        "embedding_type": "extensions.vector(768)",
        "is_pgvector_type": True,
    }
    privileges = {"can_select": True, "can_use_schema": True}
    reads = []

    class Connection:
        def execute(self, sql):
            if "format_type" in sql:
                assert "attr.atttypid = to_regtype('extensions.vector')" in sql
                assert "to_regclass('app_private.paper_chunks')" in sql
                assert "LEFT JOIN pg_attribute" in sql
                assert "ext.extname = 'vector'" in sql
                return SimpleNamespace(fetchone=lambda: catalog)
            if "has_table_privilege" in sql:
                assert "has_schema_privilege" in sql
                return SimpleNamespace(fetchone=lambda: privileges)
            assert sql == "SELECT 1 FROM app_private.paper_chunks LIMIT 1"
            reads.append(sql)
            return SimpleNamespace(fetchone=lambda: None)

    @contextmanager
    def connection():
        yield Connection()

    monkeypatch.setattr(store.database, "readonly_connection", connection)
    return catalog, privileges, reads


@pytest.mark.parametrize("display_type", ["extensions.vector(768)", "vector(768)"])
def test_heartbeat_accepts_canonical_vector_type_with_or_without_schema(heartbeat_database, display_type):
    catalog, _, reads = heartbeat_database
    catalog["embedding_type"] = display_type
    _collection().heartbeat()
    assert len(reads) == 1


@pytest.mark.parametrize(
    ("display_type", "canonical_type"),
    [
        ("extensions.vector(1536)", True),
        ("other_schema.vector(768)", False),
        ("vector(768)", False),
        (None, None),
    ],
)
def test_heartbeat_rejects_wrong_dimension_or_type_identity(heartbeat_database, display_type, canonical_type):
    catalog, _, reads = heartbeat_database
    catalog.update(embedding_type=display_type, is_pgvector_type=canonical_type)
    with pytest.raises(store.PgVectorStoreError, match=r"expected extensions\.vector\(768\)"):
        _collection().heartbeat()
    assert not reads


@pytest.mark.parametrize("catalog_key", ["vector_version", "chunks_table"])
def test_heartbeat_requires_extension_and_chunks_table(heartbeat_database, catalog_key):
    catalog, _, reads = heartbeat_database
    catalog[catalog_key] = None
    with pytest.raises(store.PgVectorStoreError, match="pgvector is not ready"):
        _collection().heartbeat()
    assert not reads


@pytest.mark.parametrize("privilege", ["can_select", "can_use_schema"])
def test_heartbeat_requires_runtime_select_and_schema_privilege(heartbeat_database, privilege):
    _, privileges, reads = heartbeat_database
    privileges[privilege] = False
    with pytest.raises(store.PgVectorStoreError, match="lacks the required .* permissions"):
        _collection().heartbeat()
    assert not reads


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

    assert len(calls) == 1
    sql, params = calls[0]
    assert "INSERT INTO app_private.paper_chunks" in sql
    assert "ON CONFLICT (owner_id, paper_uuid, generation_id, chunk_id) DO UPDATE" in sql
    assert params[0:4] == (OWNER_A, PAPER_A, "vgen_000001_fixture", 1)
    assert params[4] == "record-1"
    assert store._parse_vector(params[8]) == pytest.approx([0.1] * 768)
    assert '"owner_id":"' + OWNER_A + '"' in params[-1]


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


@pytest.mark.parametrize("remaining", [False, True, None])
def test_delete_and_verify_absent_checks_all_models_and_generations(monkeypatch, remaining):
    calls = []

    class Connection:
        def execute(self, sql, params):
            calls.append((sql, params))
            return SimpleNamespace(fetchone=lambda: {"remaining": remaining})

    @contextmanager
    def transaction():
        yield Connection()

    monkeypatch.setattr(store.database, "write_transaction", transaction)
    filters = {"$and": [{"owner_id": OWNER_A}, {"paper_uuid": PAPER_A}]}
    if remaining is False:
        _collection().delete_and_verify_absent(where=filters)
    else:
        with pytest.raises(store.PgVectorStoreError, match="could not be verified"):
            _collection().delete_and_verify_absent(where=filters)
    assert len(calls) == 2
    for sql, params in calls:
        assert "owner_id" in sql and "paper_uuid" in sql
        assert "embedding_model" not in sql and "generation_id" not in sql
        assert tuple(map(str, params)) == (OWNER_A, PAPER_A)
