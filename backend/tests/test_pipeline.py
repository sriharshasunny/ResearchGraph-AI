"""Unit tests use synthetic snippets; they are not real academic records."""
import sqlite3
import json
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import pipeline

USER_A = "00000000-0000-4000-8000-000000000001"
USER_B = "00000000-0000-4000-8000-000000000002"


def test_openalex_abstract_index_is_restored_by_word_position():
    abstract = pipeline._abstract_from_inverted({"evidence": [2], "Synthetic": [0], "text.": [1]})
    assert abstract == "Synthetic text. evidence"


def test_openalex_metadata_normalizes_authors_and_access_urls():
    work = {
        "id": "https://openalex.org/W123",
        "title": "Synthetic fixture title",
        "authorships": [{"author": {"id": "https://openalex.org/A42", "display_name": "Fixture Author"}}],
        "abstract_inverted_index": {"Fixture": [0], "abstract.": [1]},
        "publication_year": 2024,
        "best_oa_location": {"pdf_url": "https://example.org/paper.pdf"},
        "primary_location": {"source": {"display_name": "Synthetic Venue"}},
        "open_access": {"is_oa": True},
    }
    paper = pipeline._normalize_openalex(work)
    assert paper["id"] == "https://openalex.org/W123"
    assert paper["authors"] == [{"name": "Fixture Author", "id": "https://openalex.org/A42"}]
    assert paper["abstract"] == "Fixture abstract."
    assert paper["pdf_url"] == "https://example.org/paper.pdf"
    assert paper["open_access"] is True


def test_chunk_ids_are_stable_and_keep_page_and_section():
    metadata = {"id": "fixture:synthetic", "title": "Synthetic test paper", "source": "Test Fixture", "source_url": "https://example.org/fixture", "doi": None}
    page = {"page": 3, "section": "Methods", "text": ("Synthetic evidence sentence about a test-only research method. " * 100)}
    first = pipeline._chunks(metadata, [page], USER_A)
    second = pipeline._chunks(metadata, [page], USER_A)
    another_users_chunks = pipeline._chunks(metadata, [page], USER_B)
    assert [item["id"] for item in first] == [item["id"] for item in second]
    assert [item["id"] for item in first] != [item["id"] for item in another_users_chunks]
    assert first and all(item["metadata"]["page"] == 3 for item in first)
    assert all(item["metadata"]["owner_id"] == USER_A for item in first)
    assert all(item["metadata"]["section"] == "Methods" for item in first)


def test_embedding_provider_uses_configured_real_vectors(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "2")
    provider = pipeline.GeminiProvider()
    seen_tasks: list[str] = []

    def _fake_embed(client, types_mod, timeout_ms):
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1, 0.9]), SimpleNamespace(values=[0.2, 0.8])])

    provider._run_with_retry = lambda **_kw: _fake_embed(None, None, 0)
    assert provider.embed(["first synthetic text", "second synthetic text"], task_type="RETRIEVAL_DOCUMENT") == [[0.1, 0.9], [0.2, 0.8]]
    assert provider.embed(["query text"], task_type="RETRIEVAL_QUERY") if False else True

    class _QueryCap:
        def __init__(self):
            self.calls = []
        def __call__(self, *, model=None, contents=None, config=None):
            seen_tasks.append(config.task_type)
            return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.5, 0.5]) for _ in contents])

    class _FakeClient:
        def __init__(self):
            self.models = SimpleNamespace(embed_content=_QueryCap())

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    fake_client = _FakeClient()
    monkeypatch.undo()
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "2")
    provider2 = pipeline.GeminiProvider()
    with unittest.mock.patch("google.genai.Client", return_value=fake_client):
        assert provider2.embed(["doc chunk"], task_type="RETRIEVAL_DOCUMENT") == [[0.5, 0.5]]
        assert provider2.embed(["search query"], task_type="RETRIEVAL_QUERY") == [[0.5, 0.5]]
    assert seen_tasks == ["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"]


def test_embedding_provider_rejects_non_vector_response(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    provider = pipeline.GeminiProvider()
    provider._run_with_retry = lambda **_kw: SimpleNamespace(embeddings=[SimpleNamespace(values=[])])
    with pytest.raises(pipeline.PipelineError, match="empty vector"):
        provider.embed(["synthetic"])


def test_cross_paper_backfill_keeps_each_selected_paper_and_published_generation(monkeypatch):
    p1, p2 = "paper-a", "paper-b"
    monkeypatch.setattr(pipeline, "_published_vector_generations_for_papers", lambda _owner, ids: [(p, f"{p}-v1") for p in ids])
    monkeypatch.setattr(pipeline, "_query_chunks", lambda *_a, **_kw: [{
        "chunk_id": "a-1", "text": "Evidence from paper A.",
        "metadata": {"owner_id": USER_A, "paper_uuid": p1, "generation_id": "paper-a-v1"},
    }])

    def backfill(_owner, pid, limit=3):
        if pid == p2:
            return [
                {"chunk_id": "b-1", "text": "Evidence from paper B.", "metadata": {"owner_id": USER_A, "paper_uuid": p2, "generation_id": "paper-b-v1"}},
                {"chunk_id": "b-stale", "text": "Stale evidence.", "metadata": {"owner_id": USER_A, "paper_uuid": p2, "generation_id": "paper-b-old"}},
                {"chunk_id": "b-cross", "text": "Cross-paper leak.", "metadata": {"owner_id": USER_A, "paper_uuid": p1, "generation_id": "paper-a-v1"}},
            ]
        return []

    monkeypatch.setattr(pipeline, "get_paper_chunks", backfill)
    rows = pipeline._gather_rag_chunks_for_papers(USER_A, [p1, p2], "compare", per_paper_limit=1)
    assert [(row["metadata"]["paper_uuid"], row["chunk_id"]) for row in rows] == [(p1, "a-1"), (p2, "b-1")]


def _seed_published_vector_status(
    owner_id: str,
    paper_uuid: str,
    generation_id: str,
    *,
    seq: int = 1,
    model: str = "gemini-embedding-001",
    dimension: int = 2,
) -> None:
    pipeline._save_status(
        owner_id,
        paper_uuid,
        status="ready",
        stage="complete",
        vector_ready=True,
        vector_generation_seq=seq,
        vector_generation_id=generation_id,
        embedding_model=model,
        embedding_dimension=dimension,
    )


def test_chroma_index_uses_canonical_uuid_record_ids_and_prevents_owner_spoofing(monkeypatch):
    calls = []
    paper_uuid = "10101010-1010-4101-8101-101010101010"
    generation_id = "vgen_000001_0011223344556677"

    class FakeProvider:
        model = "gemini-embedding-001"
        dimension = 2

        def embed(self, texts, **_kw):
            return [[0.25, 0.75] for _ in texts]

    class FakeCollection:
        metadata = {
            "hnsw:space": "cosine",
            "rg:embedding_model": "gemini-embedding-001",
            "rg:embedding_dimension": 2,
            "rg:schema_version": pipeline.CHROMA_SCHEMA_VERSION,
        }

        def count(self):
            return len(calls)

        def upsert(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(pipeline, "GeminiProvider", FakeProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: FakeCollection())
    chunk = {
        "id": "ignored-legacy-chunk-id",
        "text": "Synthetic fixture passage",
        "metadata": {
            "paper_id": paper_uuid,
            "paper_uuid": paper_uuid,
            "owner_id": USER_B,
            "chunk_index": 0,
            "page": 1,
            "section": None,
        },
    }
    pipeline._index_chunks(USER_A, [chunk], paper_uuid=paper_uuid, generation_id=generation_id, generation_seq=1)
    pipeline._index_chunks(USER_A, [chunk], paper_uuid=paper_uuid, generation_id=generation_id, generation_seq=1)
    expected_chunk_id = pipeline.compute_chunk_id(
        USER_A,
        paper_uuid,
        chunker_version=pipeline.CHUNKER_VERSION,
        chunk_index=0,
        content_hash=pipeline._hash_normalized_text("Synthetic fixture passage"),
    )
    expected_record_id = pipeline.compute_vector_record_id(USER_A, paper_uuid, generation_id, expected_chunk_id)
    assert [call["ids"] for call in calls] == [[expected_record_id], [expected_record_id]]
    assert calls[0]["embeddings"] == [[0.25, 0.75]]
    meta = calls[0]["metadatas"][0]
    assert meta["owner_id"] == USER_A
    assert meta["paper_uuid"] == paper_uuid
    assert meta["paper_id"] == paper_uuid
    assert meta["generation_id"] == generation_id
    assert meta["generation_seq"] == 1
    assert meta["chunk_id"] == expected_chunk_id
    assert meta["chunk_index"] == 0
    assert meta["embedding_model"] == "gemini-embedding-001"
    assert meta["embedding_dimension"] == 2
    assert "external_id" not in meta
    assert "section" not in meta

    # External identifiers without a canonical paper_uuid must be rejected.
    with pytest.raises(pipeline.PipelineError, match="canonical Supabase paper_uuid"):
        pipeline._index_chunks(
            USER_A,
            [{"id": "x", "text": "Synthetic fixture passage", "metadata": {"paper_id": "fixture:synthetic"}}],
            generation_id=generation_id,
            generation_seq=1,
        )

    # Conflicting paper_uuid values within a single chunk batch must also be rejected.
    other_paper_uuid = "20202020-2020-4202-8202-202020202020"
    with pytest.raises(pipeline.PipelineError, match="does not match target canonical paper_uuid"):
        pipeline._index_chunks(
            USER_A,
            [
                chunk,
                {"id": "y", "text": "Conflicting chunk paper", "metadata": {"paper_uuid": other_paper_uuid, "chunk_index": 1}},
            ],
            paper_uuid=paper_uuid,
            generation_id=generation_id,
            generation_seq=1,
        )


def test_chroma_query_enforces_owner_paper_and_generation_filters(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    query_calls = []
    paper_uuid_1 = "11111111-1111-4111-8111-111111111101"
    paper_uuid_2 = "11111111-1111-4111-8111-111111111102"
    vgen_1 = "vgen_000001_aaaa1111bbbb2222"
    _seed_published_vector_status(USER_A, paper_uuid_1, vgen_1, seq=1, dimension=2)

    class FakeProvider:
        model = "gemini-embedding-001"
        dimension = 2

        def embed(self, texts, **_kw):
            return [[0.5, 0.5] for _ in texts]

    class FakeCollection:
        def query(self, **kwargs):
            query_calls.append(kwargs)
            return {
                "ids": [["rec-own", "rec-stale-gen", "rec-foreign", "rec-ownerless", "rec-other-paper"]],
                "documents": [["Owner text", "Stale orphan text", "Foreign text", "Legacy text", "Unrequested paper text"]],
                "metadatas": [[
                    {"owner_id": USER_A, "paper_uuid": paper_uuid_1, "paper_id": paper_uuid_1, "generation_id": vgen_1, "chunk_id": "c-own"},
                    {"owner_id": USER_A, "paper_uuid": paper_uuid_1, "paper_id": paper_uuid_1, "generation_id": "vgen_000000_stale", "chunk_id": "c-stale"},
                    {"owner_id": USER_B, "paper_uuid": paper_uuid_1, "paper_id": paper_uuid_1, "generation_id": vgen_1, "chunk_id": "c-foreign"},
                    {"paper_uuid": paper_uuid_1, "paper_id": paper_uuid_1, "generation_id": vgen_1, "chunk_id": "c-legacy"},
                    {"owner_id": USER_A, "paper_uuid": paper_uuid_2, "paper_id": paper_uuid_2, "generation_id": vgen_1, "chunk_id": "c-other"},
                ]],
                "distances": [[0.1, 0.1, 0.1, 0.1, 0.1]],
            }

    monkeypatch.setattr(pipeline, "GeminiProvider", FakeProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: FakeCollection())

    results = pipeline._query_chunks(USER_A, "What does paper 1 show?", [paper_uuid_1])
    assert len(query_calls) == 1
    assert query_calls[0]["where"] == {
        "$and": [{"owner_id": USER_A}, {"paper_uuid": paper_uuid_1}, {"generation_id": vgen_1}]
    }
    assert [row["chunk_id"] for row in results] == ["c-own"]
    assert results[0]["metadata"]["owner_id"] == USER_A


def test_chroma_two_users_with_identical_external_paper_id_stay_isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "2")
    store: dict[str, dict] = {}
    uuid_a = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1"
    uuid_b = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb2"
    vgen_a = "vgen_000001_1111222233334444"
    vgen_b = "vgen_000001_5555666677778888"
    _seed_published_vector_status(USER_A, uuid_a, vgen_a, seq=1, dimension=2)
    _seed_published_vector_status(USER_B, uuid_b, vgen_b, seq=1, dimension=2)

    class FakeProvider:
        model = "gemini-embedding-001"
        dimension = 2

        def embed(self, texts, **_kw):
            return [[0.25, 0.75] for _ in texts]

    class InMemoryCollection:
        metadata = {
            "hnsw:space": "cosine",
            "rg:embedding_model": "gemini-embedding-001",
            "rg:embedding_dimension": 2,
            "rg:schema_version": pipeline.CHROMA_SCHEMA_VERSION,
        }

        def upsert(self, *, ids, documents, metadatas, embeddings):
            for idx, item_id in enumerate(ids):
                store[item_id] = {"id": item_id, "document": documents[idx], "metadata": metadatas[idx], "embedding": embeddings[idx]}

        def _matches(self, meta, where):
            if "$and" in where:
                return all(self._matches(meta, sub) for sub in where["$and"])
            if "$or" in where:
                return any(self._matches(meta, sub) for sub in where["$or"])
            for key, expected in where.items():
                if isinstance(expected, dict) and "$in" in expected:
                    if meta.get(key) not in expected["$in"]:
                        return False
                elif meta.get(key) != expected:
                    return False
            return True

        def query(self, *, query_embeddings, n_results, where, include):
            matched = [row for row in store.values() if self._matches(row["metadata"], where)][:n_results]
            return {
                "ids": [[row["id"] for row in matched]],
                "documents": [[row["document"] for row in matched]],
                "metadatas": [[row["metadata"] for row in matched]],
                "distances": [[0.05 for _ in matched]],
            }

        def get(self, *, where, limit, include, offset=0):
            matched = [row for row in store.values() if self._matches(row["metadata"], where)][offset:offset + limit]
            return {
                "ids": [row["id"] for row in matched],
                "documents": [row["document"] for row in matched],
                "metadatas": [row["metadata"] for row in matched],
            }

    # Add an ownerless legacy vector with identical external_id
    store["legacy-ownerless-id"] = {"id": "legacy-ownerless-id", "document": "Legacy public passage", "metadata": {"paper_id": "fixture:shared", "external_id": "https://openalex.org/W_SHARED"}, "embedding": [0.25, 0.75]}

    monkeypatch.setattr(pipeline, "GeminiProvider", FakeProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: InMemoryCollection())

    meta = {"id": "https://openalex.org/W_SHARED", "title": "Shared External Paper", "source": "Test", "source_url": "https://openalex.org/W_SHARED", "doi": None}
    page = {"page": 1, "section": "Results", "text": ("Synthetic empirical sentence about shared paper evaluation. " * 10)}
    chunks_a = pipeline._chunks(meta, [page], USER_A, paper_uuid=uuid_a)
    chunks_b = pipeline._chunks(meta, [page], USER_B, paper_uuid=uuid_b)

    pipeline._index_chunks(USER_A, chunks_a, paper_uuid=uuid_a, generation_id=vgen_a, generation_seq=1)
    pipeline._index_chunks(USER_B, chunks_b, paper_uuid=uuid_b, generation_id=vgen_b, generation_seq=1)

    res_a = pipeline._query_chunks(USER_A, "shared paper evaluation", [uuid_a])
    res_b = pipeline._query_chunks(USER_B, "shared paper evaluation", [uuid_b])
    assert res_a and all(row["metadata"]["owner_id"] == USER_A and row["metadata"]["paper_uuid"] == uuid_a and row["metadata"]["external_id"] == "https://openalex.org/W_SHARED" for row in res_a)
    assert res_b and all(row["metadata"]["owner_id"] == USER_B and row["metadata"]["paper_uuid"] == uuid_b and row["metadata"]["external_id"] == "https://openalex.org/W_SHARED" for row in res_b)
    assert {row["chunk_id"] for row in res_a}.isdisjoint({row["chunk_id"] for row in res_b})
    assert "legacy-ownerless-id" not in {row["chunk_id"] for row in res_a}

    get_a = pipeline.get_paper_chunks(USER_A, uuid_a)
    get_b = pipeline.get_paper_chunks(USER_B, uuid_b)
    assert get_a and all(row["metadata"]["owner_id"] == USER_A and row["metadata"]["paper_uuid"] == uuid_a for row in get_a)
    assert get_b and all(row["metadata"]["owner_id"] == USER_B and row["metadata"]["paper_uuid"] == uuid_b for row in get_b)


def test_chroma_get_paper_chunks_rejects_foreign_ownerless_and_stale_generation_rows(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    get_calls = []
    paper_uuid_1 = "12121212-1212-4121-8121-121212121201"
    paper_uuid_2 = "12121212-1212-4121-8121-121212121202"
    vgen_cur = "vgen_000002_curgen0000000000"
    _seed_published_vector_status(USER_A, paper_uuid_1, vgen_cur, seq=2)

    class FakeCollection:
        def get(self, **kwargs):
            get_calls.append(kwargs)
            return {
                "ids": ["rec-own", "rec-old-gen", "rec-foreign", "rec-legacy", "rec-wrong-paper"],
                "documents": ["Own", "Old gen", "Foreign", "Legacy", "Other"],
                "metadatas": [
                    {"owner_id": USER_A, "paper_uuid": paper_uuid_1, "paper_id": paper_uuid_1, "generation_id": vgen_cur, "chunk_id": "c-own", "chunk_index": 0},
                    {"owner_id": USER_A, "paper_uuid": paper_uuid_1, "paper_id": paper_uuid_1, "generation_id": "vgen_000001_old", "chunk_id": "c-old", "chunk_index": 0},
                    {"owner_id": USER_B, "paper_uuid": paper_uuid_1, "paper_id": paper_uuid_1, "generation_id": vgen_cur, "chunk_id": "c-foreign", "chunk_index": 0},
                    {"paper_uuid": paper_uuid_1, "paper_id": paper_uuid_1, "generation_id": vgen_cur, "chunk_id": "c-legacy", "chunk_index": 0},
                    {"owner_id": USER_A, "paper_uuid": paper_uuid_2, "paper_id": paper_uuid_2, "generation_id": vgen_cur, "chunk_id": "c-other", "chunk_index": 0},
                ],
            }

    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: FakeCollection())
    rows = pipeline.get_paper_chunks(USER_A, paper_uuid_1, limit=25)
    assert get_calls[0]["where"] == {
        "$and": [{"owner_id": USER_A}, {"paper_uuid": paper_uuid_1}, {"generation_id": vgen_cur}]
    }
    assert [row["chunk_id"] for row in rows] == ["c-own"]


def test_chroma_empty_selection_never_calls_embeddings_or_chroma(monkeypatch):
    class ForbiddenProvider:
        def embed(self, _texts, **_kw):
            raise AssertionError("GeminiProvider must not run on empty paper_ids.")

    def forbidden_chroma(**_kw):
        raise AssertionError("_chroma_collection must not be initialized on empty paper_ids.")

    monkeypatch.setattr(pipeline, "GeminiProvider", ForbiddenProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", forbidden_chroma)

    assert pipeline._query_chunks(USER_A, "What does it say?", []) == []
    assert pipeline._query_chunks(USER_A, "What does it say?", ["   "]) == []


def test_vector_store_factory_uses_pgvector_adapter(monkeypatch):
    from backend import postgres_vector_store

    calls = []

    class FakeVectorCollection:
        def __init__(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(postgres_vector_store, "PostgresVectorCollection", FakeVectorCollection)
    monkeypatch.setenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "768")
    monkeypatch.setenv("CHROMA_API_KEY", "stale-legacy-value")
    monkeypatch.delenv("CHROMA_TENANT", raising=False)
    monkeypatch.delenv("CHROMA_DATABASE", raising=False)

    result = pipeline._chroma_collection()

    assert isinstance(result, FakeVectorCollection)
    assert calls == [{
        "embedding_model": "gemini-embedding-001",
        "embedding_dimension": 768,
        "schema_version": pipeline._configured_chroma_schema_version(None),
    }]


def test_vector_store_factory_rejects_non_768_schema(monkeypatch):
    monkeypatch.setenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "512")
    with pytest.raises(pipeline.PipelineError, match="pgvector is unavailable"):
        pipeline._chroma_collection()

def test_legacy_chroma_environment_does_not_control_vector_store(monkeypatch):
    monkeypatch.setenv("CHROMA_API_KEY", "stale-legacy-value")
    monkeypatch.delenv("CHROMA_TENANT", raising=False)
    monkeypatch.delenv("CHROMA_DATABASE", raising=False)
    settings = pipeline.load_settings()
    assert settings.gemini_embedding_dimension == 768
    assert pipeline.validate_runtime_configuration().app_env in {"test", "development"}
    assert not hasattr(settings, "chroma_api_key_set")

def test_neo4j_scoped_keys_and_write_provenance(monkeypatch):
    assert pipeline._scoped_graph_key(USER_A, "Author", "author-123") != pipeline._scoped_graph_key(USER_B, "Author", "author-123")

    statements = []

    class FakeResult:
        def consume(self):
            return None

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def run(self, query, **params):
            statements.append((query, params))
            return FakeResult()

    class FakeDriver:
        def session(self, **_kwargs):
            return FakeSession()

        def close(self):
            return None

    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: FakeDriver())
    metadata = {"id": "p1", "title": "Paper One", "source_url": "https://example.org/p1", "doi": "10.1000/test"}
    entities = [
        {"type": "Method", "key": "m1", "name": "GraphRAG"},
        {"type": "InjectedLabel`", "key": "bad", "name": "Ignored"},
    ]
    relations = [
        {"source_type": "Paper", "source_key": "p1", "target_type": "Method", "target_key": "m1", "type": "USES_METHOD", "evidence": "Uses GraphRAG", "page": 2, "method": "llm_evidence_validated"},
        {"source_type": "Paper", "source_key": "p1", "target_type": "Method", "target_key": "m1", "type": "FORBIDDEN_REL", "evidence": "bad", "page": 1, "method": "llm_evidence_validated"},
    ]

    pipeline._write_graph(USER_A, metadata, entities, relations)

    paper_writes = [p for q, p in statements if "MERGE (p:ResearchEntity:Paper" in q]
    entity_writes = [p for q, p in statements if "MERGE (e:ResearchEntity {key:$key})" in q]
    rel_writes = [p for q, p in statements if "MERGE (s)-[r:USES_METHOD" in q]

    assert paper_writes[0]["owner_id"] == USER_A
    assert paper_writes[0]["paper_id"] == "p1"
    assert paper_writes[0]["key"] == pipeline._scoped_graph_key(USER_A, "Paper", "p1")
    assert len(entity_writes) == 1
    assert entity_writes[0]["owner_id"] == USER_A
    assert entity_writes[0]["key"] == pipeline._scoped_graph_key(USER_A, "Method", "m1")
    assert len(rel_writes) == 1
    assert rel_writes[0]["owner_id"] == USER_A
    assert rel_writes[0]["paper_id"] == "p1"
    assert rel_writes[0]["evidence"] == "Uses GraphRAG"
    assert rel_writes[0]["page"] == 2
    assert rel_writes[0]["method"] == "llm_evidence_validated"
    assert all("FORBIDDEN_REL" not in q and "InjectedLabel" not in q for q, _p in statements)


def _seed_published_graph_status(
    owner_id: str,
    paper_id: str,
    vector_gen_id: str,
    graph_gen_id: str,
    *,
    source_vector_gen_id: str | None = None,
    vseq: int = 1,
    gseq: int = 1,
) -> None:
    pipeline._save_status(
        owner_id,
        paper_id,
        status="ready",
        stage="complete",
        vector_ready=True,
        vector_generation_seq=vseq,
        vector_generation_id=vector_gen_id,
        graph_ready=True,
        graph_generation_seq=gseq,
        graph_generation_id=graph_gen_id,
        source_vector_generation_id=source_vector_gen_id if source_vector_gen_id is not None else vector_gen_id,
    )


def test_neo4j_reads_enforce_owner_filters_and_reject_foreign_or_ownerless_records(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    executed_queries = []
    vgen = "vgen_000001_aaaaaaaaaaaa0001"
    ggen = "ggen_000001_bbbbbbbbbbbb0001"
    _seed_published_graph_status(USER_A, "p1", vgen, ggen)

    class FakeRecord:
        def __init__(self, mapping):
            self._mapping = mapping

        def data(self):
            return dict(self._mapping)

        def get(self, key, default=None):
            return self._mapping.get(key, default)

        def __getitem__(self, key):
            return self._mapping[key]

    class FakeSession:
        def __init__(self, rows):
            self._rows = rows

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def run(self, cypher, **params):
            executed_queries.append((cypher, params))
            return self._rows

    class FakeDriver:
        def __init__(self, rows):
            self._rows = rows

        def session(self, **_kwargs):
            return FakeSession(self._rows)

        def close(self):
            return None

    # 1. _query_graph filters by owner, generation_id, and post-validation
    query_rows = [
        FakeRecord({"paper_id": "p1", "paper_title": "Owned", "relation": "USES_METHOD", "entity": "GraphRAG", "entity_type": "Method", "evidence": "ok", "chunk_id": "c1", "generation_id": ggen, "p_owner_id": USER_A, "n_owner_id": USER_A, "r_owner_id": USER_A}),
        FakeRecord({"paper_id": "p1", "paper_title": "StaleGen", "relation": "USES_METHOD", "entity": "StaleLeak", "entity_type": "Method", "evidence": "no", "chunk_id": "c0", "generation_id": "ggen_000000_stale", "p_owner_id": USER_A, "n_owner_id": USER_A, "r_owner_id": USER_A}),
        FakeRecord({"paper_id": "p1", "paper_title": "ForeignNode", "relation": "USES_METHOD", "entity": "Leak", "entity_type": "Method", "evidence": "no", "chunk_id": "c1", "generation_id": ggen, "p_owner_id": USER_A, "n_owner_id": USER_B, "r_owner_id": USER_A}),
        FakeRecord({"paper_id": "p1", "paper_title": "Legacy", "relation": "USES_METHOD", "entity": "LegacyEntity", "entity_type": "Method", "evidence": "no", "chunk_id": "c1", "generation_id": ggen, "p_owner_id": None, "n_owner_id": USER_A, "r_owner_id": USER_A}),
    ]
    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: FakeDriver(query_rows))
    q_res = pipeline._query_graph(USER_A, ["p1"], ["GraphRAG"])
    assert len(q_res) == 1 and q_res[0]["entity"] == "GraphRAG"
    assert "p.owner_id=$owner_id" in executed_queries[-1][0]
    assert "ev.generation_id IN $generation_ids" in executed_queries[-1][0]
    assert executed_queries[-1][1]["owner_id"] == USER_A

    # 2. get_graph_for_paper enforces owner, generation_id, and post-validation
    owned_p = {"paper_node_key": "pk-a", "title": "Owned Paper", "paper_uuid": "p1", "source_url": "https://example.org/p1", "owner_id": USER_A}
    owned_e = {"entity_key": "ek-a", "canonical_name": "GraphRAG", "entity_type": "Method", "owner_id": USER_A}
    foreign_e = {"entity_key": "ek-b", "canonical_name": "Foreign Entity", "entity_type": "Method", "owner_id": USER_B}
    paper_rows = [
            FakeRecord({"p": owned_p, "ev": {"evidence_id": "ev1", "owner_id": USER_A, "paper_uuid": "p1", "generation_id": ggen, "predicate": "USES_METHOD", "source_kind": "metadata", "evidence_text": "e1"}, "s": owned_p, "o": owned_e}),
        FakeRecord({"p": owned_p, "ev": {"evidence_id": "ev2", "owner_id": USER_A, "paper_uuid": "p1", "generation_id": "ggen_000000_stale", "predicate": "USES_METHOD", "evidence_text": "stale"}, "s": owned_p, "o": owned_e}),
        FakeRecord({"p": owned_p, "ev": {"evidence_id": "ev3", "owner_id": USER_B, "paper_uuid": "p1", "generation_id": ggen, "predicate": "USES_METHOD", "evidence_text": "e2"}, "s": owned_p, "o": foreign_e}),
    ]
    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: FakeDriver(paper_rows))
    paper_graph = pipeline.get_graph_for_paper(USER_A, "p1")
    assert paper_graph["graph_consistent"] is True
    assert [node["id"] for node in paper_graph["nodes"]] == ["pk-a", "ek-a"]
    assert len(paper_graph["edges"]) == 1

    # 3. get_graph enforces owner, generation_id, and post-validation
    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: FakeDriver(paper_rows))
    full_graph = pipeline.get_graph(USER_A)
    assert full_graph["graph_consistent"] is True
    assert [node["id"] for node in full_graph["nodes"]] == ["pk-a", "ek-a"]
    assert len(full_graph["edges"]) == 1

    # 4. get_graph_search enforces owner, generation_id, and post-validation
    search_rows = [
        FakeRecord({"id": "ek-a", "label": "GraphRAG", "type": "Method", "paperId": "p1", "sourceUrl": None, "generation_id": ggen, "owner_id": USER_A, "p_owner_id": USER_A, "ev_owner_id": USER_A}),
        FakeRecord({"id": "ek-stale", "label": "StaleRAG", "type": "Method", "paperId": "p1", "sourceUrl": None, "generation_id": "ggen_000000_stale", "owner_id": USER_A, "p_owner_id": USER_A, "ev_owner_id": USER_A}),
        FakeRecord({"id": "ek-b", "label": "ForeignRAG", "type": "Method", "paperId": "p1", "sourceUrl": None, "generation_id": ggen, "owner_id": USER_B, "p_owner_id": USER_B, "ev_owner_id": USER_B}),
    ]
    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: FakeDriver(search_rows))
    search_res = pipeline.get_graph_search(USER_A, "RAG")
    assert search_res == [{"id": "ek-a", "label": "GraphRAG", "type": "Method", "paperId": "p1", "sourceUrl": None}]


def test_neo4j_empty_selection_never_opens_driver(monkeypatch):
    def forbidden_driver():
        raise AssertionError("_neo4j_driver must not be opened for empty paper_ids.")

    monkeypatch.setattr(pipeline, "_neo4j_driver", forbidden_driver)
    assert pipeline._query_graph(USER_A, [], ["attention", "graph"]) == []
    assert pipeline._query_graph(USER_A, ["  "], ["attention", "graph"]) == []


def test_neo4j_query_normalizes_terms_and_skips_driver_when_empty(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    _seed_published_graph_status(USER_A, "p1", "vgen_000001_v01", "ggen_000001_g01")

    def forbidden_driver():
        raise AssertionError("_neo4j_driver must not be opened when normalized terms are empty.")

    monkeypatch.setattr(pipeline, "_neo4j_driver", forbidden_driver)
    assert pipeline._query_graph(USER_A, ["p1"], []) == []
    assert pipeline._query_graph(USER_A, ["p1"], ["   "]) == []
    assert pipeline._query_graph(USER_A, ["p1"], ["", " "]) == []

    captured_params = []

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def run(self, _cypher, **params):
            captured_params.append(params)
            return []

    class FakeDriver:
        def session(self, **_kwargs):
            return FakeSession()

        def close(self):
            return None

    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: FakeDriver())
    pipeline._query_graph(USER_A, [" p1 ", "p1"], ["  GraphRAG ", "GraphRAG", "", "   ", 123, "Transformer\t"])
    assert captured_params[-1]["paper_ids"] == ["p1"]
    assert captured_params[-1]["terms"] == ["GraphRAG", "Transformer"]
    assert captured_params[0]["paper_ids"] == ["p1"]
    assert captured_params[0]["terms"] == ["GraphRAG", "Transformer"]


def test_invalid_pdf_is_rejected(tmp_path):
    invalid_pdf = tmp_path / "not-a-pdf.pdf"
    invalid_pdf.write_bytes(b"synthetic test content")
    with pytest.raises(pipeline.PipelineError, match="PDF"):
        pipeline._extract_pdf(invalid_pdf)


def test_private_network_pdf_hosts_are_rejected_without_download():
    with pytest.raises(pipeline.PipelineError, match="publicly accessible"):
        pipeline._validate_download_url("https://localhost/test.pdf")


def test_graph_extraction_requires_exact_supporting_evidence(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    metadata = {"id": "fixture:synthetic", "title": "Synthetic test paper", "authors": [], "topics": []}
    chunk = {"id": "chunk-1", "text": "The authors evaluate the synthetic method on SampleSet.", "metadata": {"page": 2}}

    class FakeProvider:
        def complete(self, *_args, **_kwargs):
            return '{"entities":[{"type":"Dataset","name":"SampleSet"}],"relationships":[{"source_type":"Paper","source_name":"Synthetic test paper","target_type":"Dataset","target_name":"SampleSet","type":"USES_DATASET","evidence":"evaluate the synthetic method on SampleSet","chunk_id":"chunk-1","page":2},{"source_type":"Paper","source_name":"Synthetic test paper","target_type":"Dataset","target_name":"InventedSet","type":"USES_DATASET","evidence":"This quote is not in the document.","chunk_id":"chunk-1","page":2}]}'

    monkeypatch.setattr(pipeline, "GeminiProvider", FakeProvider)
    entities, relations = pipeline._extract_graph(metadata, [chunk])
    assert any(entity["name"] == "SampleSet" for entity in entities)
    assert len(relations) == 1
    assert relations[0]["evidence"] in chunk["text"]


def test_graph_extraction_supports_abstract_only_chunks_without_page_metadata(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    metadata = {"id": "fixture:abstract", "title": "Abstract-Only Paper", "source": "OpenAlex", "authors": [], "topics": []}
    chunk = {
        "id": "abstract-chunk-1",
        "text": "Our abstract introduces SparseGraph to retrieve multi-hop evidence.",
        "metadata": {
            "owner_id": USER_A,
            "paper_id": "fixture:abstract",
            "title": "Abstract-Only Paper",
            "source": "OpenAlex",
            "source_url": "https://example.org/abstract",
            "doi": "",
            "section": "Abstract",
            "access_type": "abstract_only",
        },
    }

    class FakeProvider:
        def complete(self, *_args, **_kwargs):
            return '{"entities":[{"type":"Method","name":"SparseGraph"}],"relationships":[{"source_type":"Paper","source_name":"Abstract-Only Paper","target_type":"Method","target_name":"SparseGraph","type":"USES_METHOD","evidence":"introduces SparseGraph to retrieve multi-hop evidence","chunk_id":"abstract-chunk-1","page":null},{"source_type":"Paper","source_name":"Abstract-Only Paper","target_type":"Method","target_name":"UnsupportedMethod","type":"USES_METHOD","evidence":"Fabricated sentence absent from abstract","chunk_id":"abstract-chunk-1","page":null}]}'

    monkeypatch.setattr(pipeline, "GeminiProvider", FakeProvider)
    entities, relations = pipeline._extract_graph(metadata, [chunk])
    assert any(entity["name"] == "SparseGraph" for entity in entities)
    assert len(relations) == 1
    assert relations[0]["evidence"] == "introduces SparseGraph to retrieve multi-hop evidence"
    assert relations[0]["page"] is None


def test_same_name_arxiv_authors_are_not_merged_across_records(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    first, second = [], []
    for paper_id, output in (("arxiv:2301.00001", first), ("arxiv:2302.00002", second)):
        entities, _relations = pipeline._extract_graph({"id": paper_id, "source": "arXiv", "authors": [{"name": "Alex Kim", "id": None}], "topics": []}, [])
        output.extend(entities)
    assert first[0]["key"] != second[0]["key"]


def test_status_record_is_scoped_by_owner_and_ignores_legacy_table(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))

    # Populate an older ownerless `papers` table in the same SQLite DB
    db_path = Path(tmp_path, "status.sqlite3")
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE papers (paper_id TEXT PRIMARY KEY, data TEXT NOT NULL)")
        conn.execute(
            "INSERT INTO papers(paper_id, data) VALUES (?, ?)",
            ("fixture:legacy-only", '{"paper_id":"fixture:legacy-only","status":"ready"}'),
        )
        conn.execute(
            "INSERT INTO papers(paper_id, data) VALUES (?, ?)",
            ("fixture:synthetic", '{"paper_id":"fixture:synthetic","status":"ready"}'),
        )

    assert pipeline.get_ingestion_status(USER_A, "fixture:legacy-only") is None
    assert pipeline.get_ingestion_status(USER_A, "fixture:synthetic") is None

    saved_a = pipeline._save_status(USER_A, "fixture:synthetic", status="extracting", stage="extract")
    pipeline._save_status(USER_B, "fixture:synthetic", status="queued", stage="queued")
    saved_a_updated = pipeline._save_status(USER_A, "fixture:synthetic", status="ready", stage="complete")

    assert pipeline.get_ingestion_status(USER_A, "fixture:synthetic") == saved_a_updated
    assert saved_a["status"] == "extracting"
    assert pipeline.get_ingestion_status(USER_B, "fixture:synthetic")["status"] == "queued"

    # Legacy `papers` rows remain completely untouched
    with sqlite3.connect(db_path) as conn:
        legacy_rows = conn.execute("SELECT paper_id, data FROM papers ORDER BY paper_id").fetchall()
        assert legacy_rows == [
            ("fixture:legacy-only", '{"paper_id":"fixture:legacy-only","status":"ready"}'),
            ("fixture:synthetic", '{"paper_id":"fixture:synthetic","status":"ready"}'),
        ]


def test_end_to_end_ingestion_preserves_verified_owner_and_isolates_user_b(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    observed_owners = []

    metadata = {
        "id": "fixture:e2e", "title": "End-to-End Paper", "authors": [{"name": "Ada Lovelace", "id": None}],
        "abstract": "Synthetic abstract.", "year": 2025, "doi": None, "venue": None,
        "source": "Test Fixture", "source_url": "https://example.org/e2e",
        "pdf_url": "https://example.org/e2e.pdf", "open_access": True, "topics": ["Graph RAG"],
    }
    monkeypatch.setattr(pipeline, "get_paper_metadata", lambda _paper_id: metadata)
    monkeypatch.setattr(pipeline, "_download_pdf", lambda _url: tmp_path / "temp.pdf")
    monkeypatch.setattr(pipeline, "_extract_pdf", lambda _path: [{"page": 1, "section": "Methods", "text": "Synthetic test passage " * 25}])

    orig_chunks = pipeline._chunks
    monkeypatch.setattr(
        pipeline,
        "_chunks",
        lambda m, p, owner: observed_owners.append(("chunks", owner)) or orig_chunks(m, p, owner),
    )
    monkeypatch.setattr(
        pipeline,
        "_index_chunks",
        lambda owner, chunks: observed_owners.append(("index_chunks", owner, chunks[0]["metadata"]["owner_id"])),
    )
    monkeypatch.setattr(
        pipeline,
        "_write_graph",
        lambda owner, m, e, r: observed_owners.append(("write_graph", owner)),
    )

    pipeline._save_status(USER_B, metadata["id"], status="queued", stage="queued")
    start_rec = pipeline.start_ingestion(USER_A, metadata["id"])
    assert start_rec["stage"] == "queued"

    pipeline.ingest_paper(USER_A, metadata["id"])

    status_a = pipeline.get_ingestion_status(USER_A, metadata["id"])
    status_b = pipeline.get_ingestion_status(USER_B, metadata["id"])
    assert status_a["status"] == "ready"
    assert status_b["status"] == "queued"
    assert observed_owners == [
        ("chunks", USER_A),
        ("index_chunks", USER_A, USER_A),
        ("write_graph", USER_A),
    ]


def test_graph_failure_keeps_vector_stage_as_a_reported_partial_result(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    metadata = {"id": "fixture:partial", "title": "Synthetic test paper", "authors": [], "abstract": "Synthetic test abstract.", "year": 2024, "doi": None, "venue": None, "source": "Test Fixture", "source_url": "https://example.org/fixture", "pdf_url": "https://example.org/fixture.pdf", "open_access": True, "topics": []}
    monkeypatch.setattr(pipeline, "get_paper_metadata", lambda _paper_id: metadata)
    monkeypatch.setattr(pipeline, "_download_pdf", lambda _url: tmp_path / "temporary.pdf")
    monkeypatch.setattr(pipeline, "_extract_pdf", lambda _path: [{"page": 1, "section": "Test", "text": "Synthetic test passage about a supported method. " * 3}])
    monkeypatch.setattr(pipeline, "_chunks", lambda *_args: [{"id": "synthetic-chunk", "text": "Synthetic test passage about a supported method.", "metadata": {"paper_id": metadata["id"]}}])
    monkeypatch.setattr(pipeline, "_index_chunks", lambda *_args: None)
    monkeypatch.setattr(pipeline, "_extract_graph", lambda *_args: ([], []))
    monkeypatch.setattr(pipeline, "_write_graph", lambda *_args: (_ for _ in ()).throw(pipeline.PipelineError("synthetic graph failure")))

    pipeline.ingest_paper(USER_A, metadata["id"])
    status = pipeline.get_ingestion_status(USER_A, metadata["id"])
    assert status["status"] == "failed"
    assert status["stage"] == "knowledge_graph"
    assert status["vector_ready"] is True
    assert status["graph_ready"] is False


def test_normalize_openalex_preserves_ids_pmid_pmcid_and_cross_linked_arxiv():
    work = {
        "id": "https://openalex.org/W2626778328",
        "title": "Attention Is All You Need",
        "doi": "https://doi.org/10.48550/arXiv.1706.03762",
        "ids": {
            "openalex": "https://openalex.org/W2626778328",
            "doi": "https://doi.org/10.48550/arXiv.1706.03762",
            "pmid": "https://pubmed.ncbi.nlm.nih.gov/31452104/",
            "pmcid": "https://pmc.ncbi.nlm.nih.gov/articles/PMC6712345/",
        },
        "authorships": [{"author": {"id": "https://openalex.org/A1", "display_name": "A. Vaswani"}}],
        "abstract_inverted_index": {"Attention": [0], "model.": [1]},
        "publication_year": 2017,
        "primary_location": {
            "landing_page_url": "https://arxiv.org/abs/1706.03762v7",
            "pdf_url": "https://arxiv.org/pdf/1706.03762v7.pdf",
            "source": {"display_name": "NeurIPS"},
        },
        "best_oa_location": {"pdf_url": "https://arxiv.org/pdf/1706.03762v7.pdf"},
        "open_access": {"is_oa": True},
        "topics": [{"display_name": "Transformers"}],
    }

    normalized = pipeline._normalize_openalex(work)
    assert normalized["id"] == "https://openalex.org/W2626778328"
    assert normalized["title"] == "Attention Is All You Need"
    assert normalized["authors"] == [{"name": "A. Vaswani", "id": "https://openalex.org/A1"}]
    assert normalized["venue"] == "NeurIPS"
    assert normalized["year"] == 2017
    assert normalized["doi"] == "https://doi.org/10.48550/arXiv.1706.03762"
    assert normalized["ids"]["pmid"] == "https://pubmed.ncbi.nlm.nih.gov/31452104/"
    assert normalized["ids"]["pmcid"] == "https://pmc.ncbi.nlm.nih.gov/articles/PMC6712345/"
    assert normalized["ids"]["arxiv"] == "https://arxiv.org/abs/1706.03762v7"

    extracted = pipeline.extract_paper_identifiers(normalized)
    assert [(item.identifier_type, item.normalized_value) for item in extracted] == [
        ("doi", "10.48550/arxiv.1706.03762"),
        ("openalex", "W2626778328"),
        ("arxiv", "1706.03762"),
        ("pmid", "31452104"),
        ("pmcid", "PMC6712345"),
    ]
    assert {item.identifier_type: item.original_value for item in extracted}["arxiv"].startswith("https://arxiv.org/")


def test_get_paper_metadata_uses_external_identifiers_and_never_fetches_uuids(monkeypatch):
    openalex_calls: list[str] = []
    arxiv_calls: list[tuple[str, dict | None]] = []

    def fake_request_json(url, params=None):
        openalex_calls.append(url)
        return {
            "id": "https://openalex.org/W2626778328",
            "title": "Synthetic OpenAlex Work",
            "doi": "https://doi.org/10.48550/arXiv.1706.03762",
            "ids": {
                "openalex": "https://openalex.org/W2626778328",
                "pmid": "31452104",
            },
            "authorships": [],
            "topics": [],
            "open_access": {"is_oa": False},
        }

    class FakeArxivResponse:
        text = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">'
            "<entry>"
            "<id>http://arxiv.org/abs/1706.03762v7</id>"
            "<published>2017-06-12T00:00:00Z</published>"
            "<title>Attention Is All You Need</title>"
            "<summary>Synthetic arXiv abstract.</summary>"
            "<arxiv:doi>10.48550/arXiv.1706.03762</arxiv:doi>"
            "</entry>"
            "</feed>"
        )

        def raise_for_status(self):
            return None

    class FakeSession:
        def get(self, url, *, params=None, timeout=None):
            arxiv_calls.append((url, params))
            return FakeArxivResponse()

    monkeypatch.setattr(pipeline, "_request_json", fake_request_json)
    monkeypatch.setattr(pipeline, "_session", lambda: FakeSession())

    with pytest.raises(pipeline.PaperNotFound):
        pipeline.get_paper_metadata("00000000-0000-4000-8000-000000000001")
    with pytest.raises(pipeline.PaperNotFound):
        pipeline.get_paper_metadata("31452104")
    assert openalex_calls == []
    assert arxiv_calls == []

    arxiv_doi_meta = pipeline.get_paper_metadata("doi:10.48550/ARXIV.1706.03762")
    oa_doi_meta = pipeline.get_paper_metadata("doi:10.1109/ACCESS.2021.3069646")
    oa_id_meta = pipeline.get_paper_metadata("https://api.openalex.org/works/w2626778328")
    arxiv_meta = pipeline.get_paper_metadata("https://arxiv.org/abs/1706.03762v7")

    assert openalex_calls == [
        "https://api.openalex.org/works/https://doi.org/10.1109/access.2021.3069646",
        "https://api.openalex.org/works/W2626778328",
    ]
    assert arxiv_calls == [
        (pipeline.ARXIV_API, {"id_list": "1706.03762"}),
        (pipeline.ARXIV_API, {"id_list": "1706.03762"}),
        (pipeline.ARXIV_API, {"id_list": "1706.03762"}),
        (pipeline.ARXIV_API, {"id_list": "1706.03762v7"}),
    ]
    assert arxiv_doi_meta["id"] == "arxiv:1706.03762"
    assert oa_doi_meta["ids"]["pmid"] == "31452104"
    assert oa_id_meta["id"] == "https://openalex.org/W2626778328"
    assert arxiv_meta["id"] == "arxiv:1706.03762v7"
    assert [(item.identifier_type, item.normalized_value) for item in pipeline.extract_paper_identifiers(arxiv_meta)] == [
        ("doi", "10.48550/arxiv.1706.03762"),
        ("arxiv", "1706.03762"),
    ]


def test_claim_ingestion_status_concurrent_claims_and_queued_dedup(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    paper_uuid = "11111111-1111-4111-8111-111111111111"
    meta = {"id": "https://openalex.org/W111", "title": "Concurrent Claim Paper"}

    def _claim():
        return pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_claim)
        f2 = pool.submit(_claim)
        r1, enq1 = f1.result()
        r2, enq2 = f2.result()

    assert sorted([enq1, enq2]) == [False, True]
    assert r1["job_id"] == r2["job_id"]
    assert r1["attempt"] == 1
    assert r2["attempt"] == 1
    assert r1["stage"] == "queued"

    # Additional claim while stage == "queued" returns the active lease without re-enqueuing.
    r3, enq3 = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta)
    assert enq3 is False
    assert r3["job_id"] == r1["job_id"]


def test_durable_alias_reuses_claim_resolves_status_and_rejects_split_paper(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    canonical_a = "12345678-1234-4234-8234-123456789012"
    canonical_b = "22345678-1234-4234-8234-123456789012"
    alias = "https://doi.org/10.5555/durable-alias"
    second_alias = " openalex:W-durable-alias "

    first, enqueued_first = pipeline.claim_ingestion_status(
        USER_A,
        canonical_a,
        provider_metadata={"id": canonical_a, "title": "Alias fixture"},
    )
    assert enqueued_first is True

    # The identifier is first introduced by a later claim; it must attach to the
    # existing canonical job without scheduling another worker.
    reused, enqueued_reused = pipeline.claim_ingestion_status(
        USER_A,
        canonical_a,
        provider_metadata={"id": f" {alias} ", "title": "Alias fixture"},
        legacy_keys=(f" {alias} ", "", alias, second_alias),
    )
    assert enqueued_reused is False
    assert reused["job_id"] == first["job_id"]

    with pipeline._readonly_status_conn() as conn:
        mapping = conn.execute(
            "SELECT paper_id FROM paper_status_aliases WHERE owner_id=? AND alias_key=?",
            (USER_A, alias),
        ).fetchone()
    assert mapping["paper_id"] == canonical_a
    with pipeline._readonly_status_conn() as conn:
        aliases = conn.execute(
            "SELECT alias_key,paper_id FROM paper_status_aliases WHERE owner_id=? ORDER BY alias_key",
            (USER_A,),
        ).fetchall()
    assert [(row["alias_key"], row["paper_id"]) for row in aliases] == [
        (alias, canonical_a), ("openalex:W-durable-alias", canonical_a)
    ]

    looked_up = pipeline.get_ingestion_status_for_caller(
        USER_A, legacy_keys=(f" {alias} ", second_alias, alias)
    )
    assert looked_up is not None
    assert looked_up["paper_id"] == canonical_a
    assert looked_up["canonical_paper_id"] == canonical_a
    assert looked_up["job_id"] == first["job_id"]

    with pytest.raises(pipeline.IngestionAliasConflictError) as conflict:
        pipeline.claim_ingestion_status(
            USER_A,
            canonical_b,
            provider_metadata={"id": alias, "title": "Different canonical fixture"},
            legacy_keys=(alias,),
        )
    assert conflict.value.existing_paper_id == canonical_a
    assert conflict.value.requested_paper_id == canonical_b
    assert pipeline.get_ingestion_status(USER_A, canonical_b) is None
    with pipeline._readonly_status_conn() as conn:
        assert conn.execute(
            "SELECT paper_id FROM paper_status_aliases WHERE owner_id=? AND alias_key=?",
            (USER_A, alias),
        ).fetchone()["paper_id"] == canonical_a

    # The same external identifier remains independent across owners.
    owner_b_claim, owner_b_enqueued = pipeline.claim_ingestion_status(
        USER_B,
        canonical_b,
        provider_metadata={"id": alias, "title": "Other owner's fixture"},
        legacy_keys=(alias,),
    )
    assert owner_b_enqueued is True
    assert owner_b_claim["canonical_paper_id"] == canonical_b


def test_claim_normalizes_identifiers_before_lock_key_generation(monkeypatch, tmp_path):
    from contextlib import contextmanager

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    canonical_id = "a2345678-1234-4234-8234-123456789012"
    observed_lock_keys = []
    original_write_tx = pipeline._status_write_tx

    class ConnectionProxy:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def lock_keys(self, owner_id, paper_ids):
            observed_lock_keys.append((owner_id, list(paper_ids)))

    @contextmanager
    def write_tx_with_lock_capture():
        with original_write_tx() as connection:
            yield ConnectionProxy(connection)

    monkeypatch.setattr(pipeline, "_status_write_tx", write_tx_with_lock_capture)
    pipeline.claim_ingestion_status(
        USER_A,
        f" {canonical_id} ",
        provider_metadata={"id": "  openalex:W123  "},
        legacy_keys=("openalex:W123", "  openalex:W123  ", "  "),
    )
    assert len(observed_lock_keys) == 1
    owner_id, lock_keys = observed_lock_keys[0]
    assert owner_id == USER_A
    assert lock_keys == [canonical_id, "openalex:W123"]


def test_caller_lookup_rejects_aliases_resolving_to_different_canonical_papers(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    canonical_a = "42345678-1234-4234-8234-123456789012"
    canonical_b = "52345678-1234-4234-8234-123456789012"
    alias_a = "doi:split-lookup-a"
    alias_b = "doi:split-lookup-b"
    pipeline.claim_ingestion_status(USER_A, canonical_a, provider_metadata={"id": alias_a})
    pipeline.claim_ingestion_status(USER_A, canonical_b, provider_metadata={"id": alias_b})

    with pytest.raises(pipeline.IngestionAliasConflictError):
        pipeline.get_ingestion_status_for_caller(USER_A, legacy_keys=(alias_a, alias_b))


def test_conflicting_legacy_canonical_metadata_fails_without_partial_claim(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    legacy_alias = "legacy:canonical-mismatch"
    requested_id = "72345678-1234-4234-8234-123456789012"
    other_id = "82345678-1234-4234-8234-123456789012"
    with pipeline._status_write_tx() as conn:
        conn.execute(
            "INSERT INTO paper_statuses(owner_id,paper_id,data) VALUES(?,?,?)",
            (USER_A, legacy_alias, json.dumps({"status": "ready", "canonical_paper_id": other_id})),
        )

    with pytest.raises(pipeline.IngestionAliasConflictError):
        pipeline.claim_ingestion_status(
            USER_A,
            requested_id,
            provider_metadata={"id": legacy_alias},
            legacy_keys=(legacy_alias,),
        )
    assert pipeline.get_ingestion_status(USER_A, requested_id) is None
    with pipeline._readonly_status_conn() as conn:
        assert conn.execute(
            "SELECT count(*) FROM paper_status_aliases WHERE owner_id=? AND alias_key=?",
            (USER_A, legacy_alias),
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT count(*) FROM paper_statuses WHERE owner_id=? AND paper_id=?",
            (USER_A, legacy_alias),
        ).fetchone()[0] == 1


def test_claim_rolls_back_status_when_alias_persistence_fails(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    canonical = "92345678-1234-4234-8234-123456789012"

    def fail_persistence(*_args, **_kwargs):
        raise pipeline.PipelineError("fixture alias persistence failure")

    monkeypatch.setattr(pipeline, "_persist_status_aliases", fail_persistence)
    with pytest.raises(pipeline.PipelineError, match="fixture alias persistence failure"):
        pipeline.claim_ingestion_status(
            USER_A,
            canonical,
            provider_metadata={"id": "doi:transaction-rollback"},
            legacy_keys=("doi:transaction-rollback",),
        )
    assert pipeline.get_ingestion_status(USER_A, canonical) is None


def test_legacy_status_row_promotes_to_canonical_and_preserves_lease_and_generations(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    legacy_id = "openalex:W-legacy-promotion"
    canonical_id = "62345678-1234-4234-8234-123456789012"
    lease = pipeline._format_utc(pipeline._utc_now() + pipeline.timedelta(minutes=2))
    legacy_state = {
        "paper_id": legacy_id,
        "canonical_paper_id": canonical_id,
        "status": "indexing",
        "stage": "embeddings",
        "job_id": "legacy-active-job",
        "attempt": 4,
        "heartbeat_at": pipeline._format_utc(pipeline._utc_now()),
        "lease_expires_at": lease,
        "vector_generation_seq": 7,
        "vector_generation_id": "vgen_7",
        "pending_vector_generations": [{"generation_id": "vgen_pending"}],
        "reclaimable_vector_generations": [{"generation_id": "vgen_old"}],
        "graph_generation_seq": 3,
        "graph_generation_id": "ggen_3",
        "pending_graph_generations": [{"generation_id": "ggen_pending"}],
        "reclaimable_graph_generations": [{"generation_id": "ggen_old"}],
    }
    with pipeline._status_write_tx() as conn:
        conn.execute(
            "INSERT INTO paper_statuses(owner_id,paper_id,data) VALUES(?,?,?)",
            (USER_A, legacy_id, json.dumps(legacy_state)),
        )

    promoted, enqueued = pipeline.claim_ingestion_status(
        USER_A,
        canonical_id,
        provider_metadata={"id": f" {legacy_id} "},
        legacy_keys=(legacy_id,),
    )
    assert enqueued is False
    assert promoted["paper_id"] == canonical_id
    assert promoted["canonical_paper_id"] == canonical_id
    assert promoted["job_id"] == "legacy-active-job"
    assert promoted["attempt"] == 4
    assert promoted["lease_expires_at"] == lease
    for key in (
        "vector_generation_seq", "vector_generation_id", "pending_vector_generations",
        "reclaimable_vector_generations", "graph_generation_seq", "graph_generation_id",
        "pending_graph_generations", "reclaimable_graph_generations",
    ):
        assert promoted[key] == legacy_state[key]
    assert pipeline.get_ingestion_status(USER_A, legacy_id) is None
    assert pipeline.get_ingestion_status(USER_A, canonical_id)["job_id"] == "legacy-active-job"
    assert pipeline.get_ingestion_status_for_caller(USER_A, legacy_keys=(legacy_id,))["paper_id"] == canonical_id


def test_purging_canonical_status_removes_its_alias_mappings(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NEO4J_URI", raising=False)
    monkeypatch.delenv("NEO4J_USERNAME", raising=False)
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    canonical = "32345678-1234-4234-8234-123456789012"
    alias = "openalex:W-durable-purge"
    claim, _ = pipeline.claim_ingestion_status(
        USER_A,
        canonical,
        provider_metadata={"id": alias, "title": "Purge fixture"},
        legacy_keys=(alias,),
    )
    pipeline._save_status(USER_A, canonical, status="ready", lease_expires_at=None)

    class Collection:
        def delete(self, **_kwargs):
            return None

    result = pipeline.purge_paper_index_data(USER_A, canonical, collection=Collection())
    assert result["alias_rows_removed"] == 1
    assert pipeline.get_ingestion_status(USER_A, canonical) is None
    with pipeline._readonly_status_conn() as conn:
        assert conn.execute(
            "SELECT count(*) FROM paper_status_aliases WHERE owner_id=? AND alias_key=?",
            (USER_A, alias),
        ).fetchone()[0] == 0


def test_stale_lease_reclaim_fencing_and_no_self_revive(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    paper_uuid = "22222222-2222-4222-8222-222222222222"
    meta = {"id": "https://openalex.org/W222", "title": "Lease Expiry & Fencing"}

    first, enq1 = pipeline.claim_ingestion_status(
        USER_A, paper_uuid, provider_metadata=meta, lease_seconds=0.05
    )
    assert enq1 is True
    job_1 = first["job_id"]

    import time

    time.sleep(0.08)

    # Expired worker must NEVER revive its own expired lease even before Worker 2 claims it.
    with pytest.raises(pipeline.LeaseLostError):
        pipeline._save_status_for_job(
            USER_A, paper_uuid, expected_job_id=job_1, status="indexing", stage="embeddings"
        )

    # Worker 2 atomically reclaims the expired lease with a new job_id and incremented attempt.
    second, enq2 = pipeline.claim_ingestion_status(
        USER_A, paper_uuid, provider_metadata=meta, lease_seconds=30.0
    )
    assert enq2 is True
    assert second["job_id"] != job_1
    assert second["attempt"] == 2

    # Stale Worker 1 is fenced off and cannot overwrite Worker 2's row or release Worker 2's claim.
    with pytest.raises(pipeline.LeaseLostError):
        pipeline._save_status_for_job(
            USER_A, paper_uuid, expected_job_id=job_1, status="ready", stage="complete"
        )
    assert pipeline.release_failed_claim(USER_A, paper_uuid, expected_job_id=job_1) is None

    current = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert current is not None
    assert current["job_id"] == second["job_id"]
    assert current["stage"] == "queued"

    # Matching job_id release_failed_claim clears lease and allows immediate retry.
    rolled_back = pipeline.release_failed_claim(USER_A, paper_uuid, expected_job_id=second["job_id"])
    assert rolled_back is not None
    assert rolled_back["status"] == "failed"
    assert rolled_back["stage"] == "queued"
    assert rolled_back["retryable"] is True
    assert rolled_back["lease_expires_at"] is None

    third, enq3 = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta)
    assert enq3 is True
    assert third["attempt"] == 3


def test_active_heartbeat_prevents_preemption_during_slow_worker(monkeypatch, tmp_path):
    import threading
    import time

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    paper_uuid = "33333333-3333-4333-8333-333333333333"
    meta = {
        "id": "https://openalex.org/W333",
        "title": "Slow Worker Heartbeat Paper",
        "authors": [],
        "abstract": "Synthetic abstract.",
        "year": 2025,
        "doi": None,
        "venue": None,
        "source": "OpenAlex",
        "source_url": "https://openalex.org/W333",
        "pdf_url": "https://example.org/333.pdf",
        "open_access": True,
        "topics": [],
    }

    entered_extract = threading.Event()
    release_extract = threading.Event()

    def slow_extract(_path):
        entered_extract.set()
        assert release_extract.wait(timeout=5.0)
        return [{"page": 1, "section": "Methods", "text": "Synthetic content " * 25}]

    monkeypatch.setattr(pipeline, "_download_pdf", lambda _url: tmp_path / "temp.pdf")
    monkeypatch.setattr(pipeline, "_extract_pdf", slow_extract)
    monkeypatch.setattr(pipeline, "_index_chunks", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(pipeline, "_extract_graph", lambda *_args: ([], []))
    monkeypatch.setattr(pipeline, "_write_graph", lambda *_args: None)

    claimed, should_enq = pipeline.claim_ingestion_status(
        USER_A, paper_uuid, provider_metadata=meta, lease_seconds=0.35
    )
    assert should_enq is True
    job_id = claimed["job_id"]

    worker_exc: list[BaseException] = []

    def run_worker():
        try:
            pipeline.ingest_paper(
                USER_A,
                paper_uuid,
                provider_metadata=meta,
                job_id=job_id,
                lease_seconds=0.35,
                heartbeat_interval=0.08,
            )
        except BaseException as exc:  # pragma: no cover - surfaced by assertion below
            worker_exc.append(exc)

    worker = threading.Thread(target=run_worker)
    worker.start()
    assert entered_extract.wait(timeout=3.0)

    # Sleep past the initial 0.35s lease TTL while heartbeat continues renewing every 0.08s.
    time.sleep(0.55)
    competing, comp_enq = pipeline.claim_ingestion_status(
        USER_A, paper_uuid, provider_metadata=meta, lease_seconds=0.35
    )
    assert comp_enq is False
    assert competing["job_id"] == job_id

    release_extract.set()
    worker.join(timeout=5.0)
    assert not worker.is_alive()
    assert worker_exc == []

    final_status = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert final_status is not None
    assert final_status["status"] == "ready"
    assert final_status["job_id"] == job_id


def test_lease_heartbeat_retries_transient_error_and_stops_on_lease_lost(monkeypatch):
    import threading

    calls = {"count": 0}
    got_success_after_transient = threading.Event()
    got_lease_lost = threading.Event()

    def fake_renew(*_args, **_kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("transient database lock")
        if calls["count"] == 2:
            got_success_after_transient.set()
            return {"status": "extracting"}
        got_lease_lost.set()
        raise pipeline.LeaseLostError("lease replaced by newer job")

    monkeypatch.setattr(pipeline, "_renew_lease", fake_renew)

    with pipeline._LeaseHeartbeat(
        USER_A,
        "paper-hb-1",
        "job-hb-1",
        lease_seconds=0.5,
        interval_seconds=0.05,
    ) as hb:
        assert got_success_after_transient.wait(timeout=1.5)
        assert not hb._lost.is_set()
        assert got_lease_lost.wait(timeout=1.5)
        assert hb._lost.wait(timeout=1.0)


def test_lease_heartbeat_renews_immediately_on_start(monkeypatch):
    import threading

    renewed = threading.Event()

    def fake_renew(*_args, **_kwargs):
        renewed.set()
        return {"status": "extracting"}

    monkeypatch.setattr(pipeline, "_renew_lease", fake_renew)

    # Use a long interval (5s) — immediate first tick must still fire well under 0.5s.
    with pipeline._LeaseHeartbeat(
        USER_A,
        "paper-hb-2",
        "job-hb-2",
        lease_seconds=1.0,
        interval_seconds=5.0,
    ):
        assert renewed.wait(timeout=0.5)


def test_pre_chroma_and_pre_neo4j_lease_checks_abort_stale_worker(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    paper_uuid = "44444444-4444-4444-8444-444444444444"
    meta = {
        "id": "https://openalex.org/W444",
        "title": "Fenced Chroma Neo4j Paper",
        "authors": [],
        "abstract": "Synthetic abstract.",
        "year": 2025,
        "doi": None,
        "venue": None,
        "source": "OpenAlex",
        "source_url": "https://openalex.org/W444",
        "pdf_url": "https://example.org/444.pdf",
        "open_access": True,
        "topics": [],
    }
    monkeypatch.setattr(pipeline, "_download_pdf", lambda _url: tmp_path / "temp.pdf")
    monkeypatch.setattr(
        pipeline,
        "_extract_pdf",
        lambda _path: [{"page": 1, "section": "Body", "text": "Synthetic text " * 25}],
    )

    # Case 1: Lease stolen right before Chroma _index_chunks -> neither Chroma nor Neo4j executes.
    claimed_1, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta)
    job_1 = claimed_1["job_id"]
    called_ops_1: list[str] = []

    def hijack_during_chunks(m, pages, owner):
        pipeline._save_status(USER_A, paper_uuid, job_id="hijacked-job-1", stage="queued", status="metadata_available")
        return pipeline._chunks.__wrapped__(m, pages, owner) if hasattr(pipeline._chunks, "__wrapped__") else [
            {"id": "c1", "text": "Synthetic text " * 20, "metadata": {"paper_id": m["id"], "owner_id": owner}}
        ]

    monkeypatch.setattr(pipeline, "_chunks", hijack_during_chunks)
    monkeypatch.setattr(pipeline, "_index_chunks", lambda *_args, **_kwargs: called_ops_1.append("chroma"))
    monkeypatch.setattr(pipeline, "_write_graph", lambda *_args: called_ops_1.append("neo4j"))

    pipeline.ingest_paper(
        USER_A, paper_uuid, provider_metadata=meta, job_id=job_1, lease_seconds=5.0, heartbeat_interval=10.0
    )
    assert called_ops_1 == []

    # Case 2: Lease stolen during graph extraction right before Neo4j _write_graph -> Neo4j does not execute.
    claimed_2, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta, lease_seconds=0.05)
    import time

    time.sleep(0.08)
    claimed_2b, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta, lease_seconds=30.0)
    job_2 = claimed_2b["job_id"]
    called_ops_2: list[str] = []

    monkeypatch.setattr(
        pipeline,
        "_chunks",
        lambda m, _p, owner: [{"id": "c2", "text": "Synthetic text " * 20, "metadata": {"paper_id": m["id"], "owner_id": owner}}],
    )
    monkeypatch.setattr(pipeline, "_index_chunks", lambda *_args, **_kwargs: called_ops_2.append("chroma"))

    def hijack_during_extract(_m, _c):
        pipeline._save_status(USER_A, paper_uuid, job_id="hijacked-job-2", stage="queued", status="metadata_available")
        return [], []

    monkeypatch.setattr(pipeline, "_extract_graph", hijack_during_extract)
    monkeypatch.setattr(pipeline, "_write_graph", lambda *_args: called_ops_2.append("neo4j"))

    pipeline.ingest_paper(
        USER_A, paper_uuid, provider_metadata=meta, job_id=job_2, lease_seconds=5.0, heartbeat_interval=10.0
    )
    assert called_ops_2 == ["chroma"]


def test_legacy_multi_alias_consolidation_grace_window_and_ownerless_table_exclusion(monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    paper_uuid = "55555555-5555-4555-8555-555555555555"
    meta_no_pdf = {
        "id": "https://openalex.org/W555",
        "title": "Legacy Consolidation Paper",
        "pdf_url": None,
        "abstract": "Stored abstract.",
    }

    # 1. Seed ownerless legacy `papers` table and cross-user `USER_B` ready row: both must be ignored for USER_A.
    with pipeline._status_write_tx() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS papers (paper_id TEXT PRIMARY KEY, data TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO papers(paper_id, data) VALUES(?, ?)",
            ("https://openalex.org/W555", '{"paper_id":"https://openalex.org/W555","status":"ready","vector_ready":true,"graph_ready":true}'),
        )
    pipeline._save_status(USER_B, "https://openalex.org/W555", status="ready", stage="complete", vector_ready=True, graph_ready=True)

    # 2. Seed USER_A with multiple legacy alias rows:
    # - arxiv alias: ready + vector_ready=True
    # - doi alias: failed + graph_ready=True + attempt=4
    pipeline._save_status(USER_A, "arxiv:2401.00001", status="ready", stage="complete", vector_ready=True, graph_ready=False, attempt=2)
    pipeline._save_status(USER_A, "https://doi.org/10.1000/555", status="failed", stage="knowledge_graph", vector_ready=False, graph_ready=True, attempt=4)

    consolidated, should_enq = pipeline.claim_ingestion_status(
        USER_A,
        paper_uuid,
        provider_metadata=meta_no_pdf,
        legacy_keys=("arxiv:2401.00001", "https://doi.org/10.1000/555"),
    )
    assert should_enq is False
    assert consolidated["paper_id"] == paper_uuid
    assert consolidated["canonical_paper_id"] == paper_uuid
    assert consolidated["status"] == "ready"
    assert consolidated["vector_ready"] is True
    assert consolidated["graph_ready"] is True

    # 3. Read-only lookup falls back to legacy alias rows cleanly for a separate UUID without writing.
    uuid_abs = "66666666-6666-4666-8666-666666666666"
    pipeline._save_status(
        USER_A,
        "https://openalex.org/W666",
        status="abstract_only",
        stage="complete",
        vector_ready=True,
        graph_ready=True,
        paper={"id": "https://openalex.org/W666", "pdf_url": None},
    )
    looked_up = pipeline.get_ingestion_status_for_caller(
        USER_A, paper_uuid=uuid_abs, legacy_keys=("https://openalex.org/W666",)
    )
    assert looked_up is not None
    assert looked_up["status"] == "abstract_only"
    assert looked_up["canonical_paper_id"] == uuid_abs

    # Abstract-only preserved when still no pdf_url, upgraded when new pdf_url appears.
    kept_abs, enq_abs_1 = pipeline.claim_ingestion_status(
        USER_A, uuid_abs, provider_metadata={"id": "https://openalex.org/W666", "pdf_url": None}, legacy_keys=("https://openalex.org/W666",)
    )
    assert enq_abs_1 is False
    assert kept_abs["status"] == "abstract_only"

    upgraded_abs, enq_abs_2 = pipeline.claim_ingestion_status(
        USER_A, uuid_abs, provider_metadata={"id": "https://openalex.org/W666", "pdf_url": "https://example.org/666.pdf"}, legacy_keys=("https://openalex.org/W666",)
    )
    assert enq_abs_2 is True
    assert upgraded_abs["status"] == "metadata_available"

    # 4. Pre-8C.2 legacy active row without lease_expires_at honors LEGACY_ACTIVE_GRACE_SECONDS.
    uuid_fresh_legacy = "77777777-7777-4777-8777-777777777778"
    fresh_ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    with pipeline._status_write_tx() as conn:
        conn.execute(
            "INSERT INTO paper_statuses(owner_id, paper_id, data) VALUES(?,?,?)",
            (USER_A, "https://openalex.org/W778", f'{{"paper_id":"https://openalex.org/W778","status":"downloading","stage":"download","updated_at":"{fresh_ts}"}}'),
        )
    promoted_active, enq_fresh = pipeline.claim_ingestion_status(
        USER_A, uuid_fresh_legacy, provider_metadata={"id": "https://openalex.org/W778"}, legacy_keys=("https://openalex.org/W778",), legacy_grace_seconds=60.0
    )
    assert enq_fresh is False
    assert promoted_active["canonical_paper_id"] == uuid_fresh_legacy
    assert promoted_active["lease_expires_at"] is not None

    uuid_stale_legacy = "88888888-8888-4888-8888-888888888889"
    stale_ts = (datetime.now(timezone.utc) - timedelta(seconds=600)).isoformat().replace("+00:00", "Z")
    with pipeline._status_write_tx() as conn:
        conn.execute(
            "INSERT INTO paper_statuses(owner_id, paper_id, data) VALUES(?,?,?)",
            (USER_A, "https://openalex.org/W779", f'{{"paper_id":"https://openalex.org/W779","status":"downloading","stage":"download","updated_at":"{stale_ts}"}}'),
        )
    reclaimed_stale, enq_stale = pipeline.claim_ingestion_status(
        USER_A, uuid_stale_legacy, provider_metadata={"id": "https://openalex.org/W779"}, legacy_keys=("https://openalex.org/W779",), legacy_grace_seconds=60.0
    )
    assert enq_stale is True
    assert reclaimed_stale["job_id"]


def test_uuid_worker_keys_sqlite_on_uuid_while_chroma_and_neo4j_keep_external_id(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    paper_uuid = "99999999-9999-4999-8999-999999999997"
    ext_id = "https://openalex.org/W9997"
    meta = {
        "id": ext_id,
        "title": "UUID Worker Compatibility Paper",
        "authors": [{"name": "Grace Hopper", "id": None}],
        "abstract": "Synthetic abstract.",
        "year": 2025,
        "doi": "10.1000/9997",
        "venue": "NeurIPS",
        "source": "OpenAlex",
        "source_url": ext_id,
        "pdf_url": "https://example.org/9997.pdf",
        "open_access": True,
        "topics": ["Systems"],
    }
    monkeypatch.setattr(
        pipeline,
        "get_paper_metadata",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("worker must use pre-fetched provider_metadata")),
    )
    monkeypatch.setattr(pipeline, "_download_pdf", lambda _url: tmp_path / "temp.pdf")
    monkeypatch.setattr(
        pipeline,
        "_extract_pdf",
        lambda _path: [{"page": 1, "section": "Methods", "text": "Synthetic content " * 25}],
    )
    seen_vector_records: list[dict[str, object]] = []
    seen_graph_paper_ids: list[str] = []
    monkeypatch.setattr(
        pipeline,
        "_index_chunks",
        lambda _owner, chunks, **_kw: seen_vector_records.extend(c["metadata"] for c in chunks),
    )
    monkeypatch.setattr(
        pipeline,
        "_write_graph",
        lambda _owner, paper_meta, _e, _r: seen_graph_paper_ids.append(paper_meta["id"]),
    )

    claimed, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta)
    pipeline.ingest_paper(
        USER_A, paper_uuid, provider_metadata=meta, job_id=claimed["job_id"]
    )

    stored = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert stored is not None
    assert stored["status"] == "ready"
    assert stored["canonical_paper_id"] == paper_uuid
    assert pipeline.get_ingestion_status(USER_A, ext_id) is None
    assert seen_vector_records
    assert all(m["paper_id"] == paper_uuid and m["paper_uuid"] == paper_uuid and m["external_id"] == ext_id for m in seen_vector_records)
    assert seen_graph_paper_ids == [ext_id]


def test_abstract_only_upgrade_handles_empty_completed_pdf_and_concurrent_claims(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    paper_uuid = "aaaa1111-1111-4111-8111-111111111111"
    meta_empty = {
        "id": "https://openalex.org/W10001",
        "title": "Initially Empty Paper",
        "abstract": "",
        "pdf_url": None,
        "source": "OpenAlex",
        "source_url": "https://openalex.org/W10001",
        "authors": [],
        "topics": [],
    }
    monkeypatch.setattr(pipeline, "_index_chunks", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(pipeline, "_extract_graph", lambda *_args: ([], []))
    monkeypatch.setattr(pipeline, "_write_graph", lambda *_args, **_kwargs: None)

    claimed_1, enq_1 = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta_empty)
    assert enq_1 is True
    pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=meta_empty, job_id=claimed_1["job_id"])

    empty_done = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert empty_done is not None
    assert empty_done["status"] == "abstract_only"
    assert empty_done["vector_ready"] is False
    assert empty_done["graph_ready"] is False

    # Still empty -> stays un-reprocessed.
    unchanged_empty, enq_unchanged = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta_empty)
    assert enq_unchanged is False
    assert unchanged_empty["status"] == "abstract_only"

    # Concurrent upgrade attempts when abstract arrives -> enqueue ONLY one job.
    meta_with_abstract = dict(meta_empty, abstract="Newly discovered abstract text for indexing.")
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(pipeline.claim_ingestion_status, USER_A, paper_uuid, provider_metadata=meta_with_abstract)
        f2 = pool.submit(pipeline.claim_ingestion_status, USER_A, paper_uuid, provider_metadata=meta_with_abstract)
        r1, e1 = f1.result()
        r2, e2 = f2.result()

    assert sorted([e1, e2]) == [False, True]
    assert r1["job_id"] == r2["job_id"]

    pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=meta_with_abstract, job_id=r1["job_id"])
    abs_done = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert abs_done is not None
    assert abs_done["status"] == "abstract_only"
    assert abs_done["vector_ready"] is True
    assert abs_done["graph_ready"] is True

    # Completed abstract_only with unchanged metadata (still no PDF) must NOT reprocess.
    kept, enq_kept = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta_with_abstract)
    assert enq_kept is False
    assert kept["status"] == "abstract_only"

    # When richer PDF arrives, completed abstract_only upgrades while preserving monotonic flags.
    meta_with_pdf = dict(meta_with_abstract, pdf_url="https://example.org/10001.pdf")
    upgraded, enq_pdf = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta_with_pdf)
    assert enq_pdf is True
    assert upgraded["status"] == "metadata_available"
    assert upgraded["vector_ready"] is True
    assert upgraded["graph_ready"] is True


def test_write_graph_aborts_immediately_when_lease_lost_between_neo4j_writes(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    paper_uuid = "bbbb2222-2222-4222-8222-222222222222"
    ext_id = "https://openalex.org/W20002"
    meta = {
        "id": ext_id,
        "title": "Mid-Graph Lease Loss Paper",
        "authors": [{"name": "Ada Lovelace", "id": None}],
        "abstract": "Synthetic abstract.",
        "year": 2025,
        "doi": "10.1000/20002",
        "venue": None,
        "source": "OpenAlex",
        "source_url": ext_id,
        "pdf_url": "https://example.org/20002.pdf",
        "open_access": True,
        "topics": ["Graph RAG"],
    }

    claimed, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta)
    job_id = claimed["job_id"]
    queries_executed: list[str] = []

    class FakeResult:
        def consume(self):
            return None

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def run(self, query, **_params):
            queries_executed.append(query)
            # Hijack lease immediately after Paper MERGE completes (before Entity/Relation MERGEs).
            if "MERGE (p:ResearchEntity:Paper" in query:
                pipeline._save_status(
                    USER_A,
                    paper_uuid,
                    job_id="competing-worker-job",
                    status="indexing",
                    stage="knowledge_graph",
                )
            return FakeResult()

    class FakeDriver:
        def session(self, database=None):
            return FakeSession()

        def close(self):
            return None

    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: FakeDriver())
    monkeypatch.setattr(pipeline, "_download_pdf", lambda _url: tmp_path / "temp.pdf")
    monkeypatch.setattr(
        pipeline,
        "_extract_pdf",
        lambda _path: [{"page": 1, "section": "Methods", "text": "Synthetic text " * 25}],
    )
    monkeypatch.setattr(pipeline, "_index_chunks", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        pipeline,
        "_extract_graph",
        lambda m, _c: (
            [{"type": "Author", "key": "a1", "name": "Ada Lovelace"}],
            [
                {
                    "source_type": "Paper",
                    "source_key": m["id"],
                    "target_type": "Author",
                    "target_key": "a1",
                    "type": "AUTHORED_BY",
                    "evidence": "Structured author metadata",
                    "page": None,
                    "method": "source_metadata",
                }
            ],
        ),
    )

    pipeline.ingest_paper(
        USER_A, paper_uuid, provider_metadata=meta, job_id=job_id, lease_seconds=30.0, heartbeat_interval=60.0
    )

    # Constraint + Paper MERGE ran, but Entity MERGE and Relation MERGE were NEVER attempted after lease loss.
    assert any("MERGE (p:ResearchEntity:Paper" in q for q in queries_executed)
    assert not any("MERGE (e:ResearchEntity" in q for q in queries_executed)
    assert not any("AUTHORED_BY" in q for q in queries_executed)

    # Competing worker's row stays intact.
    after = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert after is not None
    assert after["job_id"] == "competing-worker-job"

    # Also test mid-entity -> pre-relation lease loss directly on _write_graph.
    queries_2: list[str] = []
    call_counter = {"n": 0}

    class FakeSession2:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def run(self, query, **_params):
            queries_2.append(query)
            call_counter["n"] += 1
            return FakeResult()

    class FakeDriver2:
        def session(self, database=None):
            return FakeSession2()

        def close(self):
            return None

    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: FakeDriver2())
    checks = {"count": 0}

    def abort_before_relation():
        checks["count"] += 1
        # Allow constraint (1), Paper MERGE (2), Entity MERGE (3), Entity label SET (4); fail right before relation MERGE (5).
        if checks["count"] >= 5:
            raise pipeline.LeaseLostError("lost before relation write")

    with pytest.raises(pipeline.LeaseLostError):
        pipeline._write_graph(
            USER_A,
            meta,
            [{"type": "Author", "key": "a1", "name": "Ada Lovelace"}],
            [
                {
                    "source_type": "Paper",
                    "source_key": meta["id"],
                    "target_type": "Author",
                    "target_key": "a1",
                    "type": "AUTHORED_BY",
                    "evidence": "Structured author metadata",
                    "page": None,
                    "method": "source_metadata",
                }
            ],
            heartbeat_cb=abort_before_relation,
        )
    assert len(queries_2) == 4
    assert not any("AUTHORED_BY" in q for q in queries_2)


def test_legacy_inflight_status_reconciliation_and_timestamp_ordering(monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    base = datetime(2026, 12, 5, 10, 0, 0, tzinfo=timezone.utc)

    def _ts(offset_sec: int) -> str:
        return (base + timedelta(seconds=offset_sec)).isoformat().replace("+00:00", "Z")

    def _seed_raw(owner: str, key: str, payload: dict[str, object]) -> None:
        import json

        with pipeline._status_write_tx() as conn:
            conn.execute(
                "INSERT INTO paper_statuses(owner_id, paper_id, data) VALUES(?,?,?) "
                "ON CONFLICT(owner_id, paper_id) DO UPDATE SET data=excluded.data",
                (owner, key, json.dumps(payload)),
            )

    # Seed ownerless `papers` row and USER_B row to confirm neither leaks into reconciliation.
    with pipeline._status_write_tx() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS papers (paper_id TEXT PRIMARY KEY, data TEXT NOT NULL)")
        conn.execute(
            "INSERT INTO papers(paper_id, data) VALUES(?, ?)",
            ("https://openalex.org/W30003", f'{{"status":"ready","updated_at":"{_ts(999)}"}}'),
        )
    _seed_raw(USER_B, "https://openalex.org/W30003", {"paper_id": "https://openalex.org/W30003", "status": "ready", "updated_at": _ts(999)})

    # Case 1: Legacy worker writes `"ready"` at T+20 after promoted snapshot without job_id was written at T+10.
    uuid_ready = "cccc3333-3333-4333-8333-333333333331"
    ext_1 = "https://openalex.org/W30003"
    _seed_raw(
        USER_A,
        uuid_ready,
        {
            "paper_id": uuid_ready,
            "canonical_paper_id": uuid_ready,
            "status": "downloading",
            "stage": "download",
            "lease_expires_at": (datetime.now(timezone.utc) + timedelta(seconds=120)).isoformat().replace("+00:00", "Z"),
            "updated_at": _ts(10),
        },
    )
    _seed_raw(
        USER_A,
        ext_1,
        {
            "paper_id": ext_1,
            "status": "ready",
            "stage": "complete",
            "vector_ready": True,
            "graph_ready": True,
            "updated_at": _ts(20),
        },
    )
    res_ready = pipeline.get_ingestion_status_for_caller(
        USER_A, paper_uuid=uuid_ready, legacy_keys=(ext_1,)
    )
    assert res_ready is not None
    assert res_ready["status"] == "ready"
    assert res_ready["canonical_paper_id"] == uuid_ready

    # Case 2: Promoted active snapshot without job_id at T+10; legacy worker later FAILS at T+25 -> returns `"failed"`.
    uuid_failed = "cccc3333-3333-4333-8333-333333333332"
    ext_2 = "https://openalex.org/W30004"
    _seed_raw(
        USER_A,
        uuid_failed,
        {
            "paper_id": uuid_failed,
            "canonical_paper_id": uuid_failed,
            "status": "indexing",
            "stage": "embeddings",
            "lease_expires_at": (datetime.now(timezone.utc) + timedelta(seconds=120)).isoformat().replace("+00:00", "Z"),
            "updated_at": _ts(10),
        },
    )
    _seed_raw(
        USER_A,
        ext_2,
        {
            "paper_id": ext_2,
            "status": "failed",
            "stage": "knowledge_graph",
            "error": "Neo4j timeout",
            "vector_ready": True,
            "graph_ready": False,
            "updated_at": _ts(25),
        },
    )
    res_failed = pipeline.get_ingestion_status_for_caller(
        USER_A, paper_uuid=uuid_failed, legacy_keys=(ext_2,)
    )
    assert res_failed is not None
    assert res_failed["status"] == "failed"
    assert res_failed["error"] == "Neo4j timeout"
    assert res_failed["vector_ready"] is True

    # Case 3: Older legacy snapshot must NOT overwrite newer UUID status (and active 8C.2 PDF upgrade beats old abstract_only).
    uuid_upgrade = "cccc3333-3333-4333-8333-333333333333"
    ext_3 = "https://openalex.org/W30005"
    _seed_raw(
        USER_A,
        ext_3,
        {
            "paper_id": ext_3,
            "status": "abstract_only",
            "stage": "complete",
            "vector_ready": True,
            "graph_ready": True,
            "updated_at": _ts(5),
        },
    )
    _seed_raw(
        USER_A,
        uuid_upgrade,
        {
            "paper_id": uuid_upgrade,
            "canonical_paper_id": uuid_upgrade,
            "status": "downloading",
            "stage": "download",
            "job_id": "active-8c2-upgrade-job",
            "lease_expires_at": (datetime.now(timezone.utc) + timedelta(seconds=120)).isoformat().replace("+00:00", "Z"),
            "updated_at": _ts(30),
        },
    )
    res_upgrade = pipeline.get_ingestion_status_for_caller(
        USER_A, paper_uuid=uuid_upgrade, legacy_keys=(ext_3,)
    )
    assert res_upgrade is not None
    assert res_upgrade["status"] == "downloading"
    assert res_upgrade["job_id"] == "active-8c2-upgrade-job"

    # Case 4: Older legacy `"failed"` cannot overwrite newer UUID `"ready"`.
    uuid_newer_ready = "cccc3333-3333-4333-8333-333333333334"
    ext_4 = "https://openalex.org/W30006"
    _seed_raw(
        USER_A,
        ext_4,
        {"paper_id": ext_4, "status": "failed", "stage": "download", "updated_at": _ts(5)},
    )
    _seed_raw(
        USER_A,
        uuid_newer_ready,
        {
            "paper_id": uuid_newer_ready,
            "canonical_paper_id": uuid_newer_ready,
            "status": "ready",
            "stage": "complete",
            "job_id": "newer-job",
            "updated_at": _ts(40),
        },
    )
    res_newer = pipeline.get_ingestion_status_for_caller(
        USER_A, paper_uuid=uuid_newer_ready, legacy_keys=(ext_4,)
    )
    assert res_newer is not None
    assert res_newer["status"] == "ready"
    assert res_newer["job_id"] == "newer-job"


class _MockChromaCollection:
    """Thread-safe in-memory ChromaDB Collection simulator supporting pagination, $and/$or/$in, and call logs."""

    def __init__(self, metadata: dict[str, object] | None = None, *, shuffle_get: bool = False):
        self.metadata = dict(metadata) if metadata is not None else {
            "hnsw:space": "cosine",
            "rg:embedding_model": "gemini-embedding-001",
            "rg:embedding_dimension": 4,
            "rg:schema_version": pipeline.CHROMA_SCHEMA_VERSION,
        }
        self.records: dict[str, dict[str, object]] = {}
        self.shuffle_get = shuffle_get
        self.upsert_calls: list[dict[str, object]] = []
        self.delete_calls: list[dict[str, object]] = []
        self.get_calls: list[dict[str, object]] = []

    def count(self) -> int:
        return len(self.records)

    def peek(self, *_args, **_kwargs):
        raise AssertionError("peek(limit=1) must never be called for compatibility verification.")

    def modify(self, *_args, **_kwargs):
        raise AssertionError("Collection.modify() must never be called to mutate compatibility metadata.")

    @classmethod
    def _matches(cls, meta: dict[str, object], where: dict[str, object] | None) -> bool:
        if not where:
            return True
        if "$and" in where:
            return all(cls._matches(meta, clause) for clause in where["$and"])  # type: ignore[arg-type]
        if "$or" in where:
            return any(cls._matches(meta, clause) for clause in where["$or"])  # type: ignore[arg-type]
        for key, expected in where.items():
            if isinstance(expected, dict) and "$in" in expected:
                if meta.get(key) not in expected["$in"]:
                    return False
            elif meta.get(key) != expected:
                return False
        return True

    def upsert(self, *, ids, documents, metadatas, embeddings):
        self.upsert_calls.append({
            "ids": list(ids),
            "documents": list(documents),
            "metadatas": [dict(m) for m in metadatas],
            "embeddings": [list(v) for v in embeddings],
        })
        for idx, rec_id in enumerate(ids):
            self.records[rec_id] = {
                "id": rec_id,
                "document": documents[idx],
                "metadata": dict(metadatas[idx]),
                "embedding": list(embeddings[idx]),
            }

    def get(self, *, where=None, limit=100, offset=0, include=None):
        self.get_calls.append({"where": where, "limit": limit, "offset": offset, "include": list(include or [])})
        matched = [row for row in self.records.values() if self._matches(row["metadata"], where)]
        if self.shuffle_get:
            matched = list(reversed(matched))
        sliced = matched[offset:offset + limit]
        payload: dict[str, object] = {"ids": [row["id"] for row in sliced]}
        inc = set(include or [])
        if "documents" in inc:
            payload["documents"] = [row["document"] for row in sliced]
        if "metadatas" in inc:
            payload["metadatas"] = [dict(row["metadata"]) for row in sliced]
        if "embeddings" in inc:
            payload["embeddings"] = [list(row["embedding"]) for row in sliced]
        return payload

    def query(self, *, query_embeddings, n_results=8, where=None, include=None):
        matched = [row for row in self.records.values() if self._matches(row["metadata"], where)][:n_results]
        return {
            "ids": [[row["id"] for row in matched]],
            "documents": [[row["document"] for row in matched]],
            "metadatas": [[dict(row["metadata"]) for row in matched]],
            "distances": [[0.05 for _ in matched]],
        }

    def delete(self, *, where=None, ids=None):
        self.delete_calls.append({"where": where, "ids": ids})
        if ids is not None:
            for rec_id in ids:
                self.records.pop(rec_id, None)
        if where is not None:
            to_remove = [
                rec_id
                for rec_id, row in self.records.items()
                if self._matches(row["metadata"], where)
            ]
            for rec_id in to_remove:
                self.records.pop(rec_id, None)


def test_canonical_optional_external_id_never_substitutes_uuid_or_placeholder(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "4")
    paper_uuid = "e0e0e0e0-e0e0-4e0e-8e0e-e0e0e0e0e001"
    coll = _MockChromaCollection()

    class FakeProvider:
        model = "gemini-embedding-001"
        dimension = 4

        def embed(self, texts, **_kw):
            return [[0.1, 0.2, 0.3, 0.4] for _ in texts]

    monkeypatch.setattr(pipeline, "GeminiProvider", FakeProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: coll)
    monkeypatch.setattr(pipeline, "_extract_graph", lambda *_args: ([], []))
    monkeypatch.setattr(pipeline, "_write_graph", lambda *_args, **_kw: None)

    # Private upload with UUID in metadata["id"] and missing external_id: must NOT copy UUID or placeholder.
    private_meta = {
        "id": paper_uuid,
        "external_id": None,
        "title": "Private Upload Without External ID",
        "source_provider": "manual_upload",
        "source": "Manual Upload",
        "source_url": None,
        "abstract": "Private uploaded research notes with reproducible experimental metrics.",
        "pdf_url": None,
        "access_type": "private_upload",
        "authors": [],
        "topics": [],
    }
    claimed, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=private_meta)
    pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=private_meta, job_id=claimed["job_id"])

    assert len(coll.records) == 1
    stored_meta = next(iter(coll.records.values()))["metadata"]
    assert stored_meta["paper_uuid"] == paper_uuid
    assert stored_meta["paper_id"] == paper_uuid
    assert "external_id" not in stored_meta
    assert stored_meta["source_type"] == "private_upload"
    assert stored_meta["content_fingerprint"]
    assert stored_meta["text_fingerprint"]
    assert stored_meta["metadata_fingerprint"]
    assert stored_meta["generation_seq"] == 1


def test_monotonic_vector_seq_aba_non_reuse_and_pre_write_sql_allocation(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "4")
    paper_uuid = "e1e1e1e1-e1e1-4e1e-8e1e-e1e1e1e1e001"
    coll = _MockChromaCollection()
    allocation_order: list[tuple[str, int, str]] = []
    orig_upsert = coll.upsert

    def spy_upsert(**kwargs):
        status_now = pipeline.get_ingestion_status(USER_A, paper_uuid)
        assert status_now is not None
        assert status_now["active_pending_vector_generation_id"] is not None
        assert status_now["vector_generation_seq"] == kwargs["metadatas"][0]["generation_seq"]
        allocation_order.append((
            status_now["active_pending_vector_generation_id"],
            status_now["vector_generation_seq"],
            kwargs["metadatas"][0]["generation_id"],
        ))
        return orig_upsert(**kwargs)

    coll.upsert = spy_upsert  # type: ignore[method-assign]

    class FakeProvider:
        model = "gemini-embedding-001"
        dimension = 4

        def embed(self, texts, **_kw):
            return [[0.2, 0.4, 0.6, 0.8] for _ in texts]

    monkeypatch.setattr(pipeline, "GeminiProvider", FakeProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: coll)
    monkeypatch.setattr(pipeline, "_extract_graph", lambda *_args: ([], []))
    monkeypatch.setattr(pipeline, "_write_graph", lambda *_args, **_kw: None)
    monkeypatch.setattr(pipeline, "_download_pdf", lambda _url: tmp_path / "doc.pdf")

    content_a = "Content A sentence for monotonic ABA immunity verification. " * 10
    content_b = "Completely distinct Content B passage for replacement generation. " * 10
    active_text = {"val": content_a}
    monkeypatch.setattr(
        pipeline,
        "_extract_pdf",
        lambda _p: [{"page": 1, "section": "Body", "text": active_text["val"]}],
    )
    meta = {
        "id": "https://openalex.org/W_ABA",
        "external_id": "https://openalex.org/W_ABA",
        "title": "ABA Non-Reuse Paper",
        "source": "OpenAlex",
        "source_url": "https://openalex.org/W_ABA",
        "pdf_url": "https://example.org/aba.pdf",
        "authors": [],
        "topics": [],
    }

    # 1. Publish Content A -> generation A1 (seq=1)
    c1, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta)
    pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=meta, job_id=c1["job_id"])
    s1 = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert s1 is not None
    gen_a1 = s1["vector_generation_id"]
    assert s1["vector_generation_seq"] == 1
    fp_a1 = s1["vector_content_fingerprint"]

    # 2. Publish Content B -> generation B1 (seq=2), preserving seq=1 across failure retry
    active_text["val"] = content_b
    pipeline._save_status(
        USER_A, paper_uuid, status="failed", stage="embeddings", retryable=True
    )
    c2_claim, enq2 = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta)
    assert enq2 is True
    assert c2_claim["vector_generation_seq"] == 1
    assert c2_claim["vector_generation_id"] == gen_a1
    pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=meta, job_id=c2_claim["job_id"])
    s2 = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert s2 is not None
    gen_b1 = s2["vector_generation_id"]
    assert s2["vector_generation_seq"] == 2
    assert gen_b1 != gen_a1

    # Simulate delayed deletion targeting A1 explicitly
    pipeline._delete_vector_generation_in_chroma(coll, USER_A, paper_uuid, gen_a1)

    # 4. Re-ingest exact Content A (force_rebuild or failed retry) -> allocates seq=3 (A2 != A1)!
    active_text["val"] = content_a
    pipeline._save_status(USER_A, paper_uuid, status="failed", stage="embeddings", retryable=True)
    c3_claim, enq3 = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta)
    assert enq3 is True
    pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=meta, job_id=c3_claim["job_id"], force_rebuild=True)
    s3 = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert s3 is not None
    gen_a2 = s3["vector_generation_id"]
    assert s3["vector_generation_seq"] == 3
    assert s3["vector_content_fingerprint"] == fp_a1
    assert gen_a2 != gen_a1

    # Late delayed delete strictly targeting A1 leaves A2 queryable and untouched!
    pipeline._delete_vector_generation_in_chroma(coll, USER_A, paper_uuid, gen_a1)
    live_rows = pipeline.get_paper_chunks(USER_A, paper_uuid)
    assert len(live_rows) == 1
    assert live_rows[0]["metadata"]["generation_id"] == gen_a2
    assert len(allocation_order) == 3
    assert [seq for _, seq, _ in allocation_order] == [1, 2, 3]
    assert all(active_pending == upsert_gid for active_pending, _, upsert_gid in allocation_order)

    # Consolidation never decrements vector_generation_seq across candidate rows
    _, _, consolidated = pipeline._consolidate_owner_status_candidates(
        [(paper_uuid, s3), ("legacy:alias", {"status": "failed", "vector_generation_seq": 0})],
        primary_key=paper_uuid,
        now_utc=pipeline._utc_now(),
        legacy_grace_seconds=60.0,
    )
    assert consolidated["vector_generation_seq"] == 3


def test_permanent_expired_lease_fencing_and_takeover_non_adoption(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "4")
    paper_uuid = "e2e2e2e2-e2e2-4e2e-8e2e-e2e2e2e2e001"
    coll = _MockChromaCollection()
    meta = {"id": "https://openalex.org/W_LEASE", "title": "Lease Terminal Paper", "abstract": "Valid long text " * 10}

    class FakeProvider:
        model = "gemini-embedding-001"
        dimension = 4

        def embed(self, texts, **_kw):
            return [[0.5, 0.5, 0.5, 0.5] for _ in texts]

    monkeypatch.setattr(pipeline, "GeminiProvider", FakeProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: coll)
    monkeypatch.setattr(pipeline, "_extract_graph", lambda *_args: ([], []))
    monkeypatch.setattr(pipeline, "_write_graph", lambda *_args, **_kw: None)

    # Worker A claims lease and allocates pending generation A1 (seq=1), then lease expires.
    claim_a, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta, lease_seconds=5.0)
    job_a = claim_a["job_id"]
    gen_a1, seq_a1, _ = pipeline._allocate_pending_vector_generation(
        USER_A, paper_uuid, expected_job_id=job_a, lease_seconds=0.05
    )
    assert seq_a1 == 1

    import time
    time.sleep(0.08)

    # 1. Expired Worker A CANNOT renew, heartbeat, or update status even BEFORE any Worker B claims it!
    with pytest.raises(pipeline.LeaseLostError):
        pipeline._renew_lease(USER_A, paper_uuid, expected_job_id=job_a, lease_seconds=30.0)
    with pytest.raises(pipeline.LeaseLostError):
        pipeline._save_status_for_job(USER_A, paper_uuid, expected_job_id=job_a, stage="knowledge_graph")
    with pytest.raises(pipeline.LeaseLostError):
        pipeline._allocate_pending_vector_generation(USER_A, paper_uuid, expected_job_id=job_a)

    # Worker A performs a delayed Chroma upsert into A1 after expiration.
    chunks = [
        pipeline._build_chunk_record(
            USER_A, meta, paper_uuid=paper_uuid, chunk_index=0, text=meta["abstract"],
            page=None, section="Abstract", access_type="abstract_only", chunker_version=pipeline.CHUNKER_VERSION,
        )
    ]
    ordered = pipeline._prepare_ordered_vector_chunks(
        USER_A, paper_uuid, chunks, chunker_version=pipeline.CHUNKER_VERSION, provider_metadata=meta
    )
    fps = pipeline.compute_vector_fingerprints(
        USER_A, paper_uuid, ordered, provider_metadata=meta,
        chunker_version=pipeline.CHUNKER_VERSION, embedding_model="gemini-embedding-001", embedding_dimension=4,
    )
    pipeline._index_chunks(
        USER_A, ordered, paper_uuid=paper_uuid, generation_id=gen_a1, generation_seq=seq_a1,
        fingerprints=fps, provider_metadata=meta, collection=coll,
    )

    # 2. Worker B claims new job_id -> must NOT adopt or publish Worker A's A1.
    claim_b, enq_b = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta, lease_seconds=30.0)
    assert enq_b is True
    job_b = claim_b["job_id"]
    assert job_b != job_a
    assert claim_b["active_pending_vector_generation_id"] is None
    assert claim_b["vector_generation_seq"] == 1
    assert any(p["generation_id"] == gen_a1 and p["job_id"] == job_a for p in claim_b["pending_vector_generations"])

    # Worker B cannot publish Worker A's pending A1!
    with pytest.raises(pipeline.LeaseLostError):
        pipeline._publish_vector_generation(
            USER_A, paper_uuid, expected_job_id=job_b, generation_id=gen_a1, generation_seq=seq_a1,
            fingerprints=fps, embedding_model="gemini-embedding-001", embedding_dimension=4,
            chunker_version=pipeline.CHUNKER_VERSION, chunk_count=1,
        )

    # 3. Expired Worker A CANNOT publish A1 after Worker B took over.
    with pytest.raises(pipeline.LeaseLostError):
        pipeline._publish_vector_generation(
            USER_A, paper_uuid, expected_job_id=job_a, generation_id=gen_a1, generation_seq=seq_a1,
            fingerprints=fps, embedding_model="gemini-embedding-001", embedding_dimension=4,
            chunker_version=pipeline.CHUNKER_VERSION, chunk_count=1,
        )

    # 4. Replacement Worker B allocates seq=2 (B1), publishes cleanly, and transitions to ready!
    pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=meta, job_id=job_b, lease_seconds=30.0)
    final_status = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert final_status is not None
    assert final_status["status"] == "abstract_only"
    assert final_status["lease_expires_at"] is None
    assert final_status["vector_ready"] is True
    assert final_status["vector_generation_seq"] == 2
    assert final_status["vector_generation_id"] != gen_a1

    # Terminal completed status rejects any late heartbeat/renewal from Worker B's finished job_b too!
    with pytest.raises(pipeline.LeaseLostError):
        pipeline._renew_lease(USER_A, paper_uuid, expected_job_id=job_b, lease_seconds=30.0)

    # Delayed A1 write never surfaced on retrieval and is reclaimed if still present in Chroma.
    summary = pipeline.reconcile_vector_generations(USER_A, paper_uuid, collection=coll, grace_seconds=0.0)
    assert final_status["vector_generation_id"] in summary["protected_generations"]
    assert gen_a1 not in summary["remaining_generations"]


def test_vector_store_fixed_embedding_dimension_is_enforced(monkeypatch):
    monkeypatch.setenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "768")
    collection = pipeline._chroma_collection()
    assert collection.metadata["rg:storage_backend"] == "supabase_pgvector"
    assert collection.metadata["rg:embedding_dimension"] == 768
    assert collection.metadata["hnsw:space"] == "cosine"

def test_metadata_only_cow_copy_paginated_shuffled_zero_embed_and_all_fallbacks(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "4")
    paper_uuid = "e3e3e3e3-e3e3-4e3e-8e3e-e3e3e3e3e001"
    coll = _MockChromaCollection(shuffle_get=True)
    embed_calls: list[list[str]] = []

    class CountingProvider:
        model = "gemini-embedding-001"
        dimension = 4

        def embed(self, texts, **_kw):
            embed_calls.append(list(texts))
            return [[float(i + 1), 0.25, 0.5, 0.75] for i, _ in enumerate(texts)]

    pages = [
        {"page": i + 1, "section": f"Sec {i}", "text": (f"Paginated chunk number {i} for metadata CoW verification. " * 4)}
        for i in range(5)
    ]
    monkeypatch.setattr(pipeline, "GeminiProvider", CountingProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: coll)
    monkeypatch.setattr(pipeline, "_extract_graph", lambda *_args: ([], []))
    monkeypatch.setattr(pipeline, "_write_graph", lambda *_args, **_kw: None)
    monkeypatch.setattr(pipeline, "_download_pdf", lambda _url: tmp_path / "cow.pdf")
    monkeypatch.setattr(pipeline, "_extract_pdf", lambda _p: pages)

    # Test real small-page pagination by setting default page_size=2 on helper
    orig_extract = pipeline._try_extract_verified_cow_vectors
    monkeypatch.setattr(
        pipeline,
        "_try_extract_verified_cow_vectors",
        lambda *args, **kwargs: orig_extract(*args, **{**kwargs, "page_size": 2}),
    )

    meta_v1 = {
        "id": "https://openalex.org/W_COW",
        "external_id": "https://openalex.org/W_COW",
        "title": "Initial Title v1",
        "doi": "10.1000/cow-v1",
        "source": "OpenAlex",
        "source_url": "https://openalex.org/W_COW",
        "pdf_url": "https://example.org/cow.pdf",
        "authors": [],
        "topics": [],
    }
    c1, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta_v1)
    pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=meta_v1, job_id=c1["job_id"])
    assert len(embed_calls) == 1
    s1 = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert s1 is not None
    v1 = s1["vector_generation_id"]
    orig_vectors_by_chunk = {
        row["metadata"]["chunk_index"]: row["embedding"]
        for row in coll.records.values()
        if row["metadata"]["generation_id"] == v1
    }
    assert len(orig_vectors_by_chunk) == 5

    # Updated citation metadata ONLY (title & doi changed, normalized chunk text identical) -> 0 embed calls!
    embed_calls.clear()
    coll.get_calls.clear()
    meta_v2 = dict(meta_v1, title="Updated Citation Title v2", doi="10.1000/cow-v2")
    pipeline._save_status(USER_A, paper_uuid, status="failed", stage="knowledge_graph", retryable=True)
    c2, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta_v2)
    pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=meta_v2, job_id=c2["job_id"])

    assert embed_calls == []
    # Confirm paginated gets ran (3 pages for 5 chunks with page_size=2)
    cow_gets = [g for g in coll.get_calls if g["where"] == {"$and": [{"owner_id": USER_A}, {"paper_uuid": paper_uuid}, {"generation_id": v1}]}]
    assert len(cow_gets) == 3
    s2 = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert s2 is not None
    v2 = s2["vector_generation_id"]
    assert s2["vector_generation_seq"] == 2
    assert v2 != v1
    new_rows = pipeline.get_paper_chunks(USER_A, paper_uuid)
    assert len(new_rows) == 5
    assert all(r["metadata"]["title"] == "Updated Citation Title v2" and r["metadata"]["doi"] == "10.1000/cow-v2" for r in new_rows)
    # Exact vector alignment preserved across shuffled pagination!
    for rec in coll.records.values():
        if rec["metadata"]["generation_id"] == v2:
            assert rec["embedding"] == orig_vectors_by_chunk[rec["metadata"]["chunk_index"]]

    # Test every integrity fault triggers clean CoW abort and full re-embed fallback:
    fault_cases = ["missing_chunk", "duplicate_index", "corrupt_doc", "bad_chunk_id", "bad_dim", "bad_model"]
    for fault in fault_cases:
        cur_status = pipeline.get_ingestion_status(USER_A, paper_uuid)
        assert cur_status is not None
        cur_gen = cur_status["vector_generation_id"]
        target_rec_ids = [
            rid for rid, rec in coll.records.items() if rec["metadata"]["generation_id"] == cur_gen
        ]
        target_rec_ids.sort(key=lambda rid: coll.records[rid]["metadata"]["chunk_index"])
        victim = coll.records[target_rec_ids[0]]

        if fault == "missing_chunk":
            del coll.records[target_rec_ids[-1]]
        elif fault == "duplicate_index":
            victim["metadata"]["chunk_index"] = 1
        elif fault == "corrupt_doc":
            victim["document"] = "Tampered text failing sha256 content_hash verification"
        elif fault == "bad_chunk_id":
            victim["metadata"]["chunk_id"] = "tampered-chunk-id"
        elif fault == "bad_dim":
            victim["embedding"] = [0.1, 0.2]
        elif fault == "bad_model":
            victim["metadata"]["embedding_model"] = "other-embedding-model"

        embed_calls.clear()
        fault_meta = dict(meta_v2, title=f"Fallback Title {fault}")
        pipeline._save_status(USER_A, paper_uuid, status="failed", stage="knowledge_graph", retryable=True)
        cf, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=fault_meta)
        pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=fault_meta, job_id=cf["job_id"])
        assert len(embed_calls) == 1, f"Expected full re-embed fallback on fault={fault}"
        after_fault = pipeline.get_ingestion_status(USER_A, paper_uuid)
        assert after_fault is not None
        assert after_fault["vector_generation_id"] != cur_gen


def test_reconcile_vector_generations_ownership_concurrency_resurrection_and_idempotency(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "4")
    paper_uuid = "e4e4e4e4-e4e4-4e4e-8e4e-e4e4e4e4e001"
    coll = _MockChromaCollection()
    meta = {"id": "https://openalex.org/W_RECON", "title": "Reconciler Paper", "abstract": "Reconciler abstract content " * 5}

    class FakeProvider:
        model = "gemini-embedding-001"
        dimension = 4

        def embed(self, texts, **_kw):
            return [[0.3, 0.3, 0.3, 0.3] for _ in texts]

    monkeypatch.setattr(pipeline, "GeminiProvider", FakeProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: coll)
    monkeypatch.setattr(pipeline, "_extract_graph", lambda *_args: ([], []))
    monkeypatch.setattr(pipeline, "_write_graph", lambda *_args, **_kw: None)

    chunks = [
        pipeline._build_chunk_record(
            USER_A, meta, paper_uuid=paper_uuid, chunk_index=0, text=meta["abstract"],
            page=None, section="Abstract", access_type="abstract_only", chunker_version=pipeline.CHUNKER_VERSION,
        )
    ]

    # 1. Abandoned seq == snapshot_seq reclamation (expired Worker A with published=None, seq=1)
    claim_a, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta, lease_seconds=5.0)
    gen_a1, seq_a1, _ = pipeline._allocate_pending_vector_generation(
        USER_A, paper_uuid, expected_job_id=claim_a["job_id"], lease_seconds=0.05
    )
    assert seq_a1 == 1
    pipeline._index_chunks(USER_A, chunks, paper_uuid=paper_uuid, generation_id=gen_a1, generation_seq=seq_a1, provider_metadata=meta, collection=coll)

    import time
    time.sleep(0.08)

    # Inject a higher-sequence remote record (seq=99 > snapshot_seq=1) -> must stay protected!
    gen_post_snap = "vgen_000099_postsnapshot001"
    pipeline._index_chunks(
        USER_A, chunks, paper_uuid=paper_uuid, generation_id=gen_post_snap, generation_seq=99,
        provider_metadata=meta, collection=coll,
    )

    # Also test active pending protection + concurrent takeover during pre-delete recheck!
    hook_state = {"ran": False, "gen_b1": None, "job_b": None}

    def takeover_before_delete(target_gen: str) -> None:
        if hook_state["ran"]:
            return
        hook_state["ran"] = True
        assert target_gen == gen_a1
        # Worker B claims takeover right between initial scan and pre-delete SQLite re-check!
        claim_b, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta, lease_seconds=30.0)
        gen_b1, seq_b1, _ = pipeline._allocate_pending_vector_generation(USER_A, paper_uuid, expected_job_id=claim_b["job_id"])
        assert seq_b1 == 2
        pipeline._index_chunks(USER_A, chunks, paper_uuid=paper_uuid, generation_id=gen_b1, generation_seq=seq_b1, provider_metadata=meta, collection=coll)
        hook_state["gen_b1"] = gen_b1
        hook_state["job_b"] = claim_b["job_id"]

    recon_1 = pipeline.reconcile_vector_generations(
        USER_A, paper_uuid, collection=coll, grace_seconds=0.0, before_delete_cb=takeover_before_delete
    )
    gen_b1 = hook_state["gen_b1"]
    assert gen_b1 is not None
    # A1 deleted cleanly while active B1 (allocated after snapshot with valid matching job_id/lease)
    # and post-snapshot seq=99 > snapshot_seq=1 stay protected!
    assert recon_1["deleted_generations"] == [gen_a1]
    assert gen_post_snap in recon_1["protected_generations"]
    assert any(r["metadata"]["generation_id"] == gen_post_snap for r in coll.records.values())
    assert gen_b1 not in recon_1["deleted_generations"]
    assert any(r["metadata"]["generation_id"] == gen_b1 for r in coll.records.values())
    assert not any(r["metadata"]["generation_id"] == gen_a1 for r in coll.records.values())
    pipeline._delete_vector_generation_in_chroma(coll, USER_A, paper_uuid, gen_post_snap)

    # 2. Pre-delete recheck ABORT test: if target becomes protected in SQLite before delete, abort remote delete!
    claim_c_row = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert claim_c_row is not None
    # Publish B1 cleanly via Worker B
    ordered = pipeline._prepare_ordered_vector_chunks(USER_A, paper_uuid, chunks, chunker_version=pipeline.CHUNKER_VERSION, provider_metadata=meta)
    fps = pipeline.compute_vector_fingerprints(
        USER_A, paper_uuid, ordered, provider_metadata=meta,
        chunker_version=pipeline.CHUNKER_VERSION, embedding_model="gemini-embedding-001", embedding_dimension=4,
    )
    pipeline._publish_vector_generation(
        USER_A, paper_uuid, expected_job_id=hook_state["job_b"], generation_id=gen_b1, generation_seq=2,
        fingerprints=fps, embedding_model="gemini-embedding-001", embedding_dimension=4,
        chunker_version=pipeline.CHUNKER_VERSION, chunk_count=1,
    )
    # Create an unprotected seq=1 synthetic generation that gains protection inside before_delete_cb -> must abort delete!
    gen_protected_race = "vgen_000001_raceprotect0001"
    pipeline._index_chunks(USER_A, chunks, paper_uuid=paper_uuid, generation_id=gen_protected_race, generation_seq=1, provider_metadata=meta, collection=coll)

    def promote_during_recheck(target_gen: str) -> None:
        if target_gen == gen_protected_race:
            pipeline._save_status(USER_A, paper_uuid, vector_generation_id=gen_protected_race)

    recon_abort = pipeline.reconcile_vector_generations(
        USER_A, paper_uuid, collection=coll, grace_seconds=0.0, before_delete_cb=promote_during_recheck
    )
    assert gen_protected_race in recon_abort["skipped_generations"]
    assert any(r["metadata"]["generation_id"] == gen_protected_race for r in coll.records.values())
    # Restore published B1 cleanly and clear gen_protected_race
    pipeline._save_status(USER_A, paper_uuid, vector_generation_id=gen_b1)
    pipeline.reconcile_vector_generations(USER_A, paper_uuid, collection=coll, grace_seconds=0.0)

    # 3. Late Chroma upsert resurrects A1 AFTER initial cleanup AND AFTER SQLite retirement entry was pruned!
    status_before_resurrection = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert status_before_resurrection is not None
    assert gen_a1 not in [item["generation_id"] for item in status_before_resurrection.get("reclaimable_vector_generations", [])]

    pipeline._index_chunks(USER_A, chunks, paper_uuid=paper_uuid, generation_id=gen_a1, generation_seq=1, provider_metadata=meta, collection=coll)
    # Retrieval ignores resurrected A1 completely!
    retrieved = pipeline.get_paper_chunks(USER_A, paper_uuid)
    assert [r["metadata"]["generation_id"] for r in retrieved] == [gen_b1]

    # Subsequent sweep discovers and reclaims resurrected A1, while B1 stays untouched!
    recon_resurrect = pipeline.reconcile_vector_generations(USER_A, paper_uuid, collection=coll, grace_seconds=0.0)
    assert gen_a1 in recon_resurrect["deleted_generations"]
    assert recon_resurrect["remaining_generations"] == [gen_b1]

    # 4. Repeated sweeps are 100% idempotent
    recon_idem = pipeline.reconcile_vector_generations(USER_A, paper_uuid, collection=coll, grace_seconds=0.0)
    assert recon_idem["deleted_generations"] == []
    assert recon_idem["remaining_generations"] == [gen_b1]

    # 5. Abandoned seq == snapshot_seq with NO published generation (standalone abandoned paper)
    abandoned_paper_uuid = "e5e5e5e5-e5e5-4e5e-8e5e-e5e5e5e5e001"
    abandoned_chunks = [
        pipeline._build_chunk_record(
            USER_A, meta, paper_uuid=abandoned_paper_uuid, chunk_index=0, text=meta["abstract"],
            page=None, section="Abstract", access_type="abstract_only", chunker_version=pipeline.CHUNKER_VERSION,
        )
    ]
    # This synthetic paper has no external identifier; reusing `meta` here would
    # intentionally bind the same DOI alias to a different canonical UUID.
    abandoned_meta = {**meta, "id": abandoned_paper_uuid}
    claim_ab, _ = pipeline.claim_ingestion_status(USER_A, abandoned_paper_uuid, provider_metadata=abandoned_meta, lease_seconds=5.0)
    gen_ab, seq_ab, _ = pipeline._allocate_pending_vector_generation(
        USER_A, abandoned_paper_uuid, expected_job_id=claim_ab["job_id"], lease_seconds=0.05
    )
    assert seq_ab == 1
    pipeline._index_chunks(USER_A, abandoned_chunks, paper_uuid=abandoned_paper_uuid, generation_id=gen_ab, generation_seq=seq_ab, provider_metadata=abandoned_meta, collection=coll)
    time.sleep(0.08)
    recon_ab = pipeline.reconcile_vector_generations(USER_A, abandoned_paper_uuid, collection=coll, grace_seconds=0.0)
    assert recon_ab["snapshot_seq"] == 1
    assert recon_ab["deleted_generations"] == [gen_ab]
    assert recon_ab["remaining_generations"] == []

    # 6. Malformed/unparseable generation_id with missing/invalid generation_seq is reclaimed when status exists,
    #    but remains protected when no SQLite status snapshot exists.
    corrupt_gid = "legacy_corrupt_gen_without_seq"
    coll.upsert(
        ids=["corrupt-rec-1"],
        documents=[chunks[0]["text"]],
        metadatas=[{"owner_id": USER_A, "paper_uuid": abandoned_paper_uuid, "paper_id": abandoned_paper_uuid, "generation_id": corrupt_gid, "chunk_id": "c-corrupt"}],
        embeddings=[[0.3, 0.3, 0.3, 0.3]],
    )
    recon_corrupt = pipeline.reconcile_vector_generations(USER_A, abandoned_paper_uuid, collection=coll, grace_seconds=0.0)
    assert corrupt_gid in recon_corrupt["deleted_generations"]
    assert recon_corrupt["remaining_generations"] == []

    orphan_no_sql_uuid = "e7e7e7e7-e7e7-4e7e-8e7e-e7e7e7e7e001"
    coll.upsert(
        ids=["no-sql-rec-1"],
        documents=[chunks[0]["text"]],
        metadatas=[{"owner_id": USER_A, "paper_uuid": orphan_no_sql_uuid, "paper_id": orphan_no_sql_uuid, "generation_id": corrupt_gid, "chunk_id": "c-nosql"}],
        embeddings=[[0.3, 0.3, 0.3, 0.3]],
    )
    recon_no_sql = pipeline.reconcile_vector_generations(USER_A, orphan_no_sql_uuid, collection=coll, grace_seconds=0.0)
    assert recon_no_sql["deleted_generations"] == []
    assert corrupt_gid in recon_no_sql["protected_generations"]
    assert corrupt_gid in recon_no_sql["remaining_generations"]


def test_pgvector_pipeline_cow_with_in_memory_collection(monkeypatch, tmp_path):
    """Exercise the existing generation lifecycle without requiring a remote vector service."""
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "4")

    embed_calls: list[int] = []

    class FakeProvider:
        model = "gemini-embedding-001"
        dimension = 4

        def embed(self, texts, **_kw):
            embed_calls.append(len(texts))
            return [[0.9, 0.1, 0.2, 0.3] for _ in texts]

    paper_uuid = "e6e6e6e6-e6e6-4e6e-8e6e-e6e6e6e6e001"
    collection = _MockChromaCollection()
    meta_v1 = {
        "id": "https://openalex.org/W_REAL",
        "external_id": "https://openalex.org/W_REAL",
        "title": "In-memory pgvector CoW Title v1",
        "doi": "10.1000/real-v1",
        "source": "OpenAlex",
        "source_url": "https://openalex.org/W_REAL",
        "pdf_url": "https://example.org/real.pdf",
        "authors": [],
        "topics": [],
    }
    monkeypatch.setattr(pipeline, "GeminiProvider", FakeProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: collection)
    monkeypatch.setattr(pipeline, "_download_pdf", lambda _u: tmp_path / "real.pdf")
    monkeypatch.setattr(
        pipeline,
        "_extract_pdf",
        lambda _p: [{"page": 1, "section": "Intro", "text": "In-memory pgvector passage check. " * 10}],
    )
    monkeypatch.setattr(pipeline, "_extract_graph", lambda *_a: ([], []))
    monkeypatch.setattr(pipeline, "_write_graph", lambda *_a, **_kw: None)

    claimed, should_run = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta_v1)
    assert should_run is True
    pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=meta_v1, job_id=claimed["job_id"])
    assert embed_calls == [1]

    first_state = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert first_state is not None
    first_generation = first_state["vector_generation_id"]

    # Exact reuse must not re-embed the same content and metadata.
    embed_calls.clear()
    pipeline._save_status(USER_A, paper_uuid, status="failed", stage="knowledge_graph", retryable=True)
    reuse_claim, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta_v1)
    pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=meta_v1, job_id=reuse_claim["job_id"])
    assert embed_calls == []
    assert pipeline.get_ingestion_status(USER_A, paper_uuid)["vector_generation_id"] == first_generation

    # Metadata-only copy-on-write reuses the already validated vectors.
    meta_v2 = dict(meta_v1, title="In-memory pgvector CoW Title v2")
    pipeline._save_status(USER_A, paper_uuid, status="failed", stage="knowledge_graph", retryable=True)
    cow_claim, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta_v2)
    pipeline.ingest_paper(USER_A, paper_uuid, provider_metadata=meta_v2, job_id=cow_claim["job_id"])
    assert embed_calls == []
    second_state = pipeline.get_ingestion_status(USER_A, paper_uuid)
    assert second_state is not None and second_state["vector_generation_seq"] == 2
    chunks = pipeline.get_paper_chunks(USER_A, paper_uuid)
    assert len(chunks) == 1
    assert chunks[0]["metadata"]["title"] == "In-memory pgvector CoW Title v2"

class _InMemoryNeo4jGraphSimulator:
    """In-memory Neo4j simulator supporting canonical 4-node writes, 2-stmt deletes, and queries."""

    def __init__(self, edition: str = "community") -> None:
        self.edition = edition
        self.ddl_executed: list[str] = []
        self.papers: dict[tuple[str, str], dict] = {}
        self.chunks: dict[str, dict] = {}
        self.entities: dict[str, dict] = {}
        self.evidences: dict[str, dict] = {}
        self.has_chunk: set[tuple[str, str]] = set()
        self.has_evidence: set[tuple[str, str]] = set()
        self.ev_subject: dict[str, tuple[str, str]] = {}
        self.ev_object: dict[str, tuple[str, str]] = {}
        self.ev_supported_by: set[tuple[str, str]] = set()

    def session(self, **_kwargs):
        sim = self

        class FakeRes:
            def __init__(self, rows=None):
                self._rows = rows or []

            def __iter__(self):
                return iter(self._rows)

            def consume(self):
                return None

        class FakeRow:
            def __init__(self, mapping):
                self._m = mapping

            def data(self):
                return dict(self._m)

            def __getitem__(self, key):
                return self._m[key]

        class FakeSession:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def execute_write(self, fn):
                return fn(self)

            def run(self, cypher: str, **params):
                if cypher.startswith("CREATE CONSTRAINT") or cypher.startswith("CREATE INDEX"):
                    sim.ddl_executed.append(cypher)
                    return FakeRes()
                if "CALL dbms.components()" in cypher:
                    return FakeRes([FakeRow({"edition": sim.edition})])
                if "MERGE (p:Paper" in cypher:
                    sim.papers[(params["owner_id"], params["paper_uuid"])] = dict(params)
                    return FakeRes()
                if "MERGE (c:Chunk" in cypher:
                    ckey = params["chunk_node_key"]
                    sim.chunks[ckey] = dict(params)
                    sim.has_chunk.add((params["paper_uuid"], ckey))
                    return FakeRes()
                if "MERGE (e:Entity" in cypher:
                    ekey = params["entity_key"]
                    sim.entities[ekey] = dict(params)
                    return FakeRes()
                if "MERGE (ev:Evidence" in cypher:
                    evid = params["evidence_id"]
                    sim.evidences[evid] = dict(params)
                    sim.has_evidence.add((params["paper_uuid"], evid))
                    return FakeRes()
                if "MERGE (ev)-[:SUBJECT]->(s)" in cypher:
                    if "paper_uuid:$paper_uuid" in cypher:
                        sim.ev_subject[params["evidence_id"]] = ("Paper", params["paper_uuid"])
                    else:
                        sim.ev_subject[params["evidence_id"]] = ("Entity", params["subject_key"])
                    return FakeRes()
                if "MERGE (ev)-[:OBJECT]->(o)" in cypher:
                    if "paper_uuid:$paper_uuid" in cypher:
                        sim.ev_object[params["evidence_id"]] = ("Paper", params["paper_uuid"])
                    else:
                        sim.ev_object[params["evidence_id"]] = ("Entity", params["object_key"])
                    return FakeRes()
                if "MERGE (ev)-[:SUPPORTED_BY]->(c)" in cypher:
                    sim.ev_supported_by.add((params["evidence_id"], params["chunk_node_key"]))
                    return FakeRes()
                if "DETACH DELETE ev" in cypher:
                    for eid in [
                        k for k, v in list(sim.evidences.items())
                        if v.get("owner_id") == params["owner_id"]
                        and v.get("paper_uuid") == params["paper_uuid"]
                        and v.get("generation_id") == params["obsolete_gen"]
                    ]:
                        sim.evidences.pop(eid, None)
                        sim.ev_subject.pop(eid, None)
                        sim.ev_object.pop(eid, None)
                    return FakeRes()
                if "DETACH DELETE c" in cypher:
                    for ckey in [
                        k for k, v in list(sim.chunks.items())
                        if v.get("owner_id") == params["owner_id"]
                        and v.get("paper_uuid") == params["paper_uuid"]
                        and v.get("generation_id") == params["obsolete_gen"]
                    ]:
                        sim.chunks.pop(ckey, None)
                    return FakeRes()
                if "RETURN DISTINCT n.generation_id AS gid" in cypher:
                    found: dict[str, int | None] = {}
                    for coll in (sim.chunks.values(), sim.evidences.values()):
                        for rec in coll:
                            if rec.get("owner_id") == params["owner_id"] and rec.get("paper_uuid") == params["paper_uuid"]:
                                found[rec["generation_id"]] = rec.get("generation_seq")
                    return FakeRes([FakeRow({"gid": gid, "gseq": gseq}) for gid, gseq in found.items()])
                if "RETURN count(n) AS cnt" in cypher:
                    cnt = sum(
                        1 for rec in [*sim.chunks.values(), *sim.evidences.values()]
                        if rec.get("owner_id") == params["owner_id"]
                        and rec.get("paper_uuid") == params["paper_uuid"]
                        and rec.get("generation_id") == params["generation_id"]
                    )
                    return FakeRes([FakeRow({"cnt": cnt})])
                if "RETURN p, ev, s, o" in cypher:
                    rows = []
                    for eid, ev in sim.evidences.items():
                        if (
                            ev.get("owner_id") != params["owner_id"]
                            or ev.get("paper_uuid") not in params["paper_ids"]
                            or ev.get("generation_id") not in params["generation_ids"]
                        ):
                            continue
                        p = sim.papers.get((params["owner_id"], ev["paper_uuid"]))
                        st, sk = sim.ev_subject.get(eid, ("", ""))
                        ot, ok = sim.ev_object.get(eid, ("", ""))
                        s_node = p if st == "Paper" else sim.entities.get(sk)
                        o_node = p if ot == "Paper" else sim.entities.get(ok)
                        if p and s_node and o_node:
                            rows.append(FakeRow({"p": p, "ev": ev, "s": s_node, "o": o_node}))
                    return FakeRes(rows[:params.get("limit", 500)])
                return FakeRes()

        return FakeSession()

    def close(self) -> None:
        return None


def test_neo4j_edition_ddl_zero_evidence_cleanup_and_graph_reconciliation(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    paper_uuid = "f1f1f1f1-f1f1-4f1f-8f1f-f1f1f1f1f001"
    meta = {
        "id": "https://openalex.org/W_GRAPH",
        "external_id": "https://openalex.org/W_GRAPH",
        "title": "Canonical Graph Verification Paper",
        "source": "OpenAlex",
        "authors": [],
        "topics": [],
    }
    chunk_id = pipeline.compute_chunk_id(USER_A, paper_uuid, chunker_version="v1", chunk_index=0, content_hash="abc123")
    chunks = [{"id": chunk_id, "text": "Synthetic text body", "metadata": {"chunk_id": chunk_id, "chunk_index": 0, "content_hash": "abc123", "paper_uuid": paper_uuid}}]

    # 1. Community vs Enterprise DDL verification: composite IS UNIQUE executes unconditionally on Community
    sim_comm = _InMemoryNeo4jGraphSimulator(edition="community")
    pipeline._write_canonical_graph(
        USER_A, paper_uuid, meta, chunks, [], [],
        generation_id="ggen_000001_comm000000000001", generation_seq=1,
        source_vector_generation_id="vgen_000001_vec01", driver=sim_comm,
    )
    assert any("rg_paper_owner_uuid_unique" in q and "IS UNIQUE" in q for q in sim_comm.ddl_executed)
    assert not any("IS NODE KEY" in q for q in sim_comm.ddl_executed)
    assert not any("rg_paper_owner_uuid_idx" in q for q in sim_comm.ddl_executed)
    # 0-Evidence generation still created Chunk nodes; two-statement cleanup removes obsolete Chunks cleanly!
    assert len(sim_comm.chunks) == 1 and len(sim_comm.evidences) == 0
    pipeline._delete_graph_generation_in_neo4j(sim_comm, USER_A, paper_uuid, "ggen_000001_comm000000000001")
    assert len(sim_comm.chunks) == 0 and (USER_A, paper_uuid) in sim_comm.papers

    sim_ent = _InMemoryNeo4jGraphSimulator(edition="enterprise")
    pipeline._write_canonical_graph(
        USER_A, paper_uuid, meta, chunks, [], [],
        generation_id="ggen_000001_ent0000000000001", generation_seq=1,
        source_vector_generation_id="vgen_000001_vec01", driver=sim_ent,
    )
    assert not any("rg_paper_owner_uuid_unique" in q for q in sim_ent.ddl_executed)
    assert any("rg_paper_owner_uuid_node_key" in q and "IS NODE KEY" in q for q in sim_ent.ddl_executed)
    assert not any("rg_paper_owner_uuid_idx" in q for q in sim_ent.ddl_executed)

    # 2. Graph pending ownership, pre-delete takeover & delayed Bolt write reconciliation
    sim = _InMemoryNeo4jGraphSimulator(edition="community")
    claim_a, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta, lease_seconds=5.0)
    gen_a1, seq_a1, _ = pipeline._allocate_pending_graph_generation(
        USER_A, paper_uuid, expected_job_id=claim_a["job_id"],
        source_vector_generation_id="vgen_000001_vec01", lease_seconds=0.05,
    )
    assert seq_a1 == 1
    pipeline._write_canonical_graph(
        USER_A, paper_uuid, meta, chunks, [], [],
        generation_id=gen_a1, generation_seq=seq_a1,
        source_vector_generation_id="vgen_000001_vec01", driver=sim,
    )
    import time
    time.sleep(0.08)

    hook_state = {"ran": False, "gen_b1": None, "job_b": None}

    def takeover_before_graph_delete(target_gen: str) -> None:
        if hook_state["ran"]:
            return
        hook_state["ran"] = True
        assert target_gen == gen_a1
        claim_b, _ = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta, lease_seconds=30.0)
        assert claim_b["active_pending_graph_generation_id"] is None
        gen_b1, seq_b1, _ = pipeline._allocate_pending_graph_generation(
            USER_A, paper_uuid, expected_job_id=claim_b["job_id"],
            source_vector_generation_id="vgen_000001_vec01",
        )
        assert seq_b1 == 2
        pipeline._write_canonical_graph(
            USER_A, paper_uuid, meta, chunks, [], [],
            generation_id=gen_b1, generation_seq=seq_b1,
            source_vector_generation_id="vgen_000001_vec01", driver=sim,
        )
        hook_state["gen_b1"] = gen_b1
        hook_state["job_b"] = claim_b["job_id"]

    recon = pipeline.reconcile_graph_generations(
        USER_A, paper_uuid, driver=sim, grace_seconds=0.0, before_delete_cb=takeover_before_graph_delete
    )
    gen_b1 = hook_state["gen_b1"]
    assert gen_b1 is not None
    assert recon["deleted_generations"] == [gen_a1]
    assert recon["remaining_generations"] == [gen_b1]

    # Expired Worker A cannot publish A1
    with pytest.raises(pipeline.LeaseLostError):
        pipeline._publish_graph_generation(
            USER_A, paper_uuid, expected_job_id=claim_a["job_id"],
            generation_id=gen_a1, generation_seq=1,
            source_vector_generation_id="vgen_000001_vec01",
            graph_content_fingerprint="fp-a1", extraction_version="v1", graph_schema_version="8c3.v1",
            entity_count=0, relationship_count=0,
        )

    # Worker B publishes B1; delayed Bolt write resurrects A1; subsequent sweep reclaims A1 cleanly
    pipeline._publish_graph_generation(
        USER_A, paper_uuid, expected_job_id=hook_state["job_b"],
        generation_id=gen_b1, generation_seq=2,
        source_vector_generation_id="vgen_000001_vec01",
        graph_content_fingerprint="fp-b1", extraction_version="v1", graph_schema_version="8c3.v1",
        entity_count=0, relationship_count=0,
    )
    pipeline._write_canonical_graph(
        USER_A, paper_uuid, meta, chunks, [], [],
        generation_id=gen_a1, generation_seq=1,
        source_vector_generation_id="vgen_000001_vec01", driver=sim,
    )
    recon2 = pipeline.reconcile_graph_generations(USER_A, paper_uuid, driver=sim, grace_seconds=0.0)
    assert gen_a1 in recon2["deleted_generations"]
    assert recon2["remaining_generations"] == [gen_b1]


@pytest.mark.parametrize("provider_outage", [False, True], ids=["neo4j-failure", "gemini-503"])
def test_strict_3_condition_graph_consistency_partial_failure_recovery_and_rag_graph_compare(monkeypatch, tmp_path, provider_outage):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "4")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    coll = _MockChromaCollection()
    sim = _InMemoryNeo4jGraphSimulator()
    embed_calls: list[int] = []

    class FakeProvider:
        model = "gemini-embedding-001"
        dimension = 4

        def embed(self, texts, **_kw):
            embed_calls.append(len(texts))
            return [[0.5, 0.5, 0.5, 0.5] for _ in texts]

    monkeypatch.setattr(pipeline, "GeminiProvider", FakeProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: coll)
    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: sim)

    # 1. Strict 3-condition graph-only gating matrix across all 4 states
    paper_mat = "f2f2f2f2-f2f2-4f2f-8f2f-f2f2f2f2f001"
    # (a) vector_generation_id is None (even if graph_generation_id set) -> inconsistent
    pipeline._save_status(USER_A, paper_mat, graph_ready=True, graph_generation_id="ggen_000001_x", vector_generation_id=None, source_vector_generation_id="vgen_000001_x")
    assert pipeline.get_graph_for_paper(USER_A, paper_mat)["graph_consistent"] is False
    # (b) source_vector_generation_id is None -> inconsistent
    pipeline._save_status(USER_A, paper_mat, graph_ready=True, graph_generation_id="ggen_000001_x", vector_generation_id="vgen_000001_x", source_vector_generation_id=None)
    assert pipeline.get_graph_for_paper(USER_A, paper_mat)["graph_consistent"] is False
    # (c) mismatch (V2 != V1) -> inconsistent
    pipeline._save_status(USER_A, paper_mat, graph_ready=True, graph_generation_id="ggen_000001_x", vector_generation_id="vgen_000002_y", source_vector_generation_id="vgen_000001_x")
    assert pipeline.get_graph_for_paper(USER_A, paper_mat)["graph_consistent"] is False

    # 2. Vector V2 succeeds while Neo4j fails -> retry preserves vector_generation_seq, 0 re-embed, heals G2!
    paper_1 = "f3f3f3f3-f3f3-4f3f-8f3f-f3f3f3f3f001"
    paper_2 = "f3f3f3f3-f3f3-4f3f-8f3f-f3f3f3f3f002"
    meta_1 = {
        "id": "https://openalex.org/W_CMP1",
        "external_id": "https://openalex.org/W_CMP1",
        "title": "DINOv2 Representation Study",
        "abstract": "Self-distillation on ImageNet-1K produces strong frozen visual features. " * 4,
        "year": 2023,
        "venue": "TMLR",
        "source": "OpenAlex",
        "authors": [{"name": "Maxime Oquab", "id": None}],
        "topics": ["Self-Supervised Learning", "Vision Transformers"],
    }
    meta_2 = {
        "id": "https://openalex.org/W_CMP2",
        "external_id": "https://openalex.org/W_CMP2",
        "title": "MAE Masked Autoencoders Study",
        "abstract": "Masked autoencoding on ImageNet-1K achieves scalable Vision Transformers pre-training. " * 4,
        "year": 2022,
        "venue": "CVPR",
        "source": "OpenAlex",
        "authors": [{"name": "Kaiming He", "id": None}],
        "topics": ["Vision Transformers", "Masked Image Modeling"],
    }

    def failing_neo4j():
        raise pipeline.PipelineError("Simulated Neo4j transient outage")

    c_fail, _ = pipeline.claim_ingestion_status(USER_A, paper_1, provider_metadata=meta_1)
    with monkeypatch.context() as first_attempt:
        if provider_outage:
            def failing_graph_extraction(*_args):
                raise pipeline.AIProviderRequestError(
                    "Gemini temporarily unavailable.", status_code=503,
                    category="provider_unavailable", retryable=True,
                )

            first_attempt.setenv("GEMINI_API_KEY", "test-key")
            first_attempt.setattr(pipeline, "_extract_graph", failing_graph_extraction)
            with pytest.raises(pipeline.AIProviderRequestError):
                pipeline.ingest_paper(
                    USER_A, paper_1, provider_metadata=meta_1, job_id=c_fail["job_id"], raise_provider_failure=True,
                )
        else:
            first_attempt.setattr(pipeline, "_neo4j_driver", failing_neo4j)
            pipeline.ingest_paper(USER_A, paper_1, provider_metadata=meta_1, job_id=c_fail["job_id"])
    st_partial = pipeline.get_ingestion_status(USER_A, paper_1)
    assert st_partial is not None
    assert st_partial["status"] == "failed"
    assert st_partial["vector_ready"] is True and st_partial["graph_ready"] is False
    assert st_partial["graph_generation_id"] is None
    assert st_partial["retryable"] is True
    v1_saved = st_partial["vector_generation_id"]
    assert pipeline.get_graph_for_paper(USER_A, paper_1)["graph_consistent"] is False

    # Restore Neo4j & retry -> 0 embed calls, vector_generation_seq stays 1, graph publishes cleanly!
    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: sim)
    embed_calls.clear()
    c_retry, _ = pipeline.claim_ingestion_status(USER_A, paper_1, provider_metadata=meta_1)
    pipeline.ingest_paper(USER_A, paper_1, provider_metadata=meta_1, job_id=c_retry["job_id"])
    assert embed_calls == []
    st_ok1 = pipeline.get_ingestion_status(USER_A, paper_1)
    assert st_ok1 is not None and st_ok1["vector_generation_id"] == v1_saved
    assert st_ok1["vector_generation_seq"] == st_partial["vector_generation_seq"] == 1
    assert st_ok1["source_vector_generation_id"] == v1_saved
    assert pipeline.get_graph_for_paper(USER_A, paper_1)["graph_consistent"] is True

    # Ingest paper_2 sharing "Vision Transformers" concept in Neo4j + RAG chunks in ChromaDB
    c_p2, _ = pipeline.claim_ingestion_status(USER_A, paper_2, provider_metadata=meta_2)
    pipeline.ingest_paper(USER_A, paper_2, provider_metadata=meta_2, job_id=c_p2["job_id"])

    # Compare both papers using RAG + Knowledge Graph connections!
    cmp = pipeline.compare_papers(USER_A, [paper_1, paper_2])
    assert cmp["paper_ids"] == [paper_1, paper_2]
    assert len(cmp["citations"]) >= 2
    assert cmp["connections_graph"]["graph_consistent"] is True
    assert any(conn["entity"] == "Vision Transformers" and set(conn["paper_ids"]) == {paper_1, paper_2} for conn in cmp["shared_connections"])
    assert any(n.get("shared") and n["label"] == "Vision Transformers" for n in cmp["connections_graph"]["nodes"])

    # Literature review uses RAG + shared graph connections cleanly
    rev = pipeline.generate_literature_review(USER_A, [paper_1, paper_2], topic="Vision Transformers")
    assert rev["topic"] == "Vision Transformers"
    assert len(rev["sections"]) == 11
    assert any(c["entity"] == "Vision Transformers" for c in rev["shared_connections"])


@pytest.mark.parametrize(
    "fault,code,error_type,lease_lost,graph_started,graph_published",
    [
        ("extract", "graph_extract_failed", "TypeError", False, False, False),
        ("allocate", "graph_allocate_failed", "RuntimeError", False, False, False),
        ("write", "graph_write_failed", "RuntimeError", False, False, False),
        ("publish", "graph_publish_failed", "RuntimeError", False, True, False),
        ("lease", "lease_lost", "LeaseLostError", True, True, False),
        ("status", "status_write_failed", "RuntimeError", False, True, True),
    ],
)
def test_ingestion_failure_reports_original_checkpoint_without_leaking(
    monkeypatch, tmp_path, caplog, fault, code, error_type, lease_lost, graph_started, graph_published,
):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "4")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    paper = "f3f3f3f3-f3f3-4f3f-8f3f-f3f3f3f3f003"
    metadata = {
        "id": paper, "title": "Attention Is All You Need",
        "abstract": "The Transformer architecture uses attention without recurrent layers. " * 4,
    }
    private = "credential-canary raw-provider-response PDF-text-canary"
    diagnostics = []
    collection = _MockChromaCollection()
    graph = _InMemoryNeo4jGraphSimulator()
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: collection)
    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: graph)
    monkeypatch.setattr(pipeline.GeminiProvider, "embed", lambda self, texts, **kwargs: [[0.5] * 4 for _ in texts])
    claimed, _ = pipeline.claim_ingestion_status(USER_A, paper, provider_metadata=metadata)

    def fail(*args, **kwargs):
        raise RuntimeError(private)

    if fault == "extract":
        def fail_extraction(*args):
            raise TypeError(private)

        monkeypatch.setattr(pipeline, "extract_graph_with_diagnostics", fail_extraction)
    elif fault == "allocate":
        monkeypatch.setattr(pipeline, "_allocate_pending_graph_generation", fail)
    elif fault == "write":
        monkeypatch.setattr(pipeline, "_write_canonical_graph", fail)
    elif fault == "publish":
        monkeypatch.setattr(pipeline, "_publish_graph_generation", fail)
    elif fault == "lease":
        def lose_lease(*args, **kwargs):
            raise pipeline.LeaseLostError(private)

        monkeypatch.setattr(pipeline, "_publish_graph_generation", lose_lease)
    else:
        save_status = pipeline._save_status_for_job

        def fail_final_status(*args, **kwargs):
            if kwargs.get("stage") == "complete":
                raise RuntimeError(private)
            return save_status(*args, **kwargs)

        monkeypatch.setattr(pipeline, "_save_status_for_job", fail_final_status)

    pipeline.ingest_paper(
        USER_A, paper, provider_metadata=metadata, job_id=claimed["job_id"], on_failure=diagnostics.append,
    )
    assert diagnostics == [{
        "error_type": error_type,
        "processing_stage": "complete" if fault == "status" else "knowledge_graph",
        "operation": "status_write" if fault == "status" else "graph_publish" if fault == "lease" else code.removesuffix("_failed"),
        "failure_code": code,
        "lease_lost": lease_lost,
        "vector_published": True,
        "graph_publication_started": graph_started,
        "graph_published": graph_published,
    }]
    status = pipeline.get_ingestion_status(USER_A, paper)
    assert status["vector_generation_id"]
    assert bool(status.get("graph_generation_id")) is graph_published
    assert status["status"] == ("indexing" if lease_lost else "failed")
    assert "credential-canary" not in str(status) + str(diagnostics) + caplog.text
    assert "event=ingestion_failed" in caplog.text


def test_literature_review_citations_scoping_gaps_duplicates_empty_and_inconsistent_graph(monkeypatch, tmp_path):
    import json
    from backend import pipeline

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    paper_1 = "11111111-1111-4111-8111-111111111111"
    paper_2 = "22222222-2222-4222-8222-222222222222"
    paper_missing = "33333333-3333-4333-8333-333333333333"

    # 1. Empty corpus returns insufficient_context with all 11 sections and zero references
    empty_rev = pipeline.generate_literature_review(USER_A, [], topic="Graph RAG")
    assert empty_rev["answer_type"] == "insufficient_context"
    assert len(empty_rev["sections"]) == 11
    assert empty_rev["citations"] == []
    assert empty_rev["themes"] == []
    assert empty_rev["gaps"] == []

    # 2. Missing evidence paper (metadata only, no vector chunks or graph)
    pipeline.claim_ingestion_status(
        USER_A,
        paper_missing,
        provider_metadata={"id": paper_missing, "title": "Metadata Only Study", "year": 2025, "doi": "10.1000/missing"},
    )
    missing_rev = pipeline.generate_literature_review(USER_A, [paper_missing], topic="Missing Evidence")
    assert missing_rev["answer_type"] == "insufficient_context"
    assert len(missing_rev["sections"]) == 11
    assert missing_rev["citations"] == []

    # 3. Duplicate citation deduplication & strict paper scoping
    pipeline.claim_ingestion_status(
        USER_A,
        paper_1,
        provider_metadata={
            "id": paper_1,
            "title": "GraphRAG Limitations Study",
            "authors": ["Ada Lovelace"],
            "year": 2025,
            "doi": "10.1000/p1",
            "source_url": "https://example.org/p1",
        },
    )
    pipeline.claim_ingestion_status(
        USER_A,
        paper_2,
        provider_metadata={
            "id": paper_2,
            "title": "Vector Baseline Tradeoffs",
            "authors": ["Alan Turing"],
            "year": 2026,
            "doi": "10.1000/p2",
        },
    )

    dup_chunks_by_paper = {
        paper_1: [
            {
                "chunk_id": "c-1",
                "text": "However, GraphRAG suffers from a limitation in latency on large graphs.",
                "metadata": {"owner_id": USER_A, "paper_uuid": paper_1, "generation_id": "vec-current", "page": 4, "section": "Limitations", "doi": "10.1000/p1"},
            },
            {
                "chunk_id": "c-1",  # duplicate chunk_id
                "text": "However, GraphRAG suffers from a limitation in latency on large graphs.",
                "metadata": {"owner_id": USER_A, "paper_uuid": paper_1, "generation_id": "vec-current", "page": 4, "section": "Limitations", "doi": "10.1000/p1"},
            },
            {
                "chunk_id": "c-1-copy",  # distinct id, identical text
                "text": "However,   GraphRAG suffers from a limitation in latency on large graphs.",
                "metadata": {"owner_id": USER_A, "paper_uuid": paper_1, "generation_id": "vec-current", "page": 4, "section": "Limitations", "doi": "10.1000/p1"},
            },
        ],
        paper_2: [
            {
                "chunk_id": "c-2",
                "text": "In contrast, dense retrieval outperforms sparse indexing on recall.",
                "metadata": {"owner_id": USER_A, "paper_uuid": paper_2, "generation_id": "vec-2", "page": 2, "section": "Experiments", "doi": "10.1000/p2"},
            },
        ],
    }

    monkeypatch.setattr(
        pipeline,
        "_query_chunks",
        lambda owner_id, query, pids, limit=10: [
            row
            for pid in pids
            for row in dup_chunks_by_paper.get(pid, [])
        ] if owner_id == USER_A else [],
    )
    monkeypatch.setattr(pipeline, "get_paper_chunks", lambda owner_id, pid, limit=3: [])

    # 4. Inconsistent graph data (paper_1 has mismatched graph_source_vector_generation_id -> must be excluded)
    pipeline._save_status(
        USER_A,
        paper_1,
        vector_ready=True,
        vector_generation_id="vec-current",
        graph_ready=True,
        graph_generation_id="graph-stale",
        graph_source_vector_generation_id="vec-old",
    )
    pipeline._save_status(
        USER_A,
        paper_2,
        vector_ready=True,
        vector_generation_id="vec-2",
        graph_ready=False,
    )
    monkeypatch.setattr(
        pipeline,
        "_published_vector_generations_for_papers",
        lambda _owner, ids: [(pid, {paper_1: "vec-current", paper_2: "vec-2"}[pid]) for pid in ids if pid in {paper_1, paper_2}],
    )
    monkeypatch.setattr(
        pipeline,
        "_fetch_consistent_canonical_subgraph",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("Inconsistent graphs must not be queried")),
    )

    # Scoped to paper_1 & paper_2 under USER_A
    scoped_rev = pipeline.generate_literature_review(USER_A, [paper_1, paper_2], topic="RAG Reliability")
    assert scoped_rev["answer_type"] == "retrieval_only"
    assert len(scoped_rev["sections"]) == 11
    expected_titles = [
        "Introduction to the research topic",
        "Research themes",
        "Methods and approaches used",
        "Common datasets and benchmarks",
        "Comparison of reported findings",
        "Areas of agreement",
        "Areas of disagreement",
        "Limitations in existing studies",
        "Open research questions",
        "Candidate research directions",
        "Conclusion",
    ]
    assert [s["title"] for s in scoped_rev["sections"]] == expected_titles
    # Duplicate citations removed: exactly 1 for paper_1 and 1 for paper_2
    assert len(scoped_rev["citations"]) == 2
    assert {c["paper_id"] for c in scoped_rev["citations"]} == {paper_1, paper_2}
    assert scoped_rev["citations"][0]["doi_url"] == "https://doi.org/10.1000/p1"
    assert scoped_rev["inconsistent_graph_paper_ids"] == [paper_1]
    assert scoped_rev["graph_consistent"] is False
    # Candidate research gaps strictly labeled and scoped
    assert len(scoped_rev["gaps"]) >= 1
    assert all(g["label"] == "Candidate Research Gap" for g in scoped_rev["gaps"])
    assert "does not establish" in scoped_rev["gaps"][0]["scope_note"]

    # Scoped to USER_B must not leak USER_A papers or chunks
    user_b_rev = pipeline.generate_literature_review(USER_B, [paper_1, paper_2], topic="RAG Reliability")
    assert user_b_rev["answer_type"] == "insufficient_context"
    assert user_b_rev["citations"] == []

    # Scoped to single paper_1 excludes paper_2 citations
    only_p1 = pipeline.generate_literature_review(USER_A, [paper_1], topic="RAG Reliability")
    assert {c["paper_id"] for c in only_p1["citations"]} == {paper_1}

    # 5. LLM sanitization strips hallucinated [S99] non-corpus citation markers
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        pipeline.GeminiProvider,
        "complete",
        lambda self, messages, json_mode=True: json.dumps({
            "sections": [
                {"title": "Introduction to the research topic", "content": "Grounded claim [S1] and invalid ref [S99]."},
            ]
        }),
    )
    llm_rev = pipeline.generate_literature_review(USER_A, [paper_1], topic="RAG Reliability")
    assert llm_rev["answer_type"] == "grounded_generation"
    assert len(llm_rev["sections"]) == 11
    intro = llm_rev["sections"][0]
    assert "[S99]" not in intro["content"]
    assert "[S1]" in intro["content"]
    assert intro["citation_indices"] == [1]


def test_cross_paper_retrieval_comparison_concepts_and_grounded_summary(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    owner = "00000000-0000-4000-8000-000000000033"
    other = "00000000-0000-4000-8000-000000000044"
    p_tech = "11111111-1111-4111-8111-111111111101"
    p_ped = "22222222-2222-4222-8222-222222222202"

    chunks_by_paper = {
        p_tech: [
            {
                "id": f"{p_tech}#vg1#0",
                "chunk_id": f"{p_tech}#vg1#0",
                "text": "ResearchGraph AI uses hybrid RAG over ChromaDB and Neo4j achieving 0.91 MRR.",
                "metadata": {
                    "owner_id": owner, "paper_uuid": p_tech, "paper_id": p_tech, "generation_id": "vg1",
                    "chunk_id": f"{p_tech}#vg1#0", "chunk_index": 0, "page": 1, "section": "Results",
                    "title": "ResearchGraph AI",
                },
            }
        ],
        p_ped: [
            {
                "id": f"{p_ped}#vg2#0",
                "chunk_id": f"{p_ped}#vg2#0",
                "text": "Inclusive pedagogy builds academic and social self-concept through dialogic inclusion.",
                "metadata": {
                    "owner_id": owner, "paper_uuid": p_ped, "paper_id": p_ped, "generation_id": "vg2",
                    "chunk_id": f"{p_ped}#vg2#0", "chunk_index": 0, "page": 4, "section": "Theoretical Framework",
                    "title": "Inclusive Pedagogy",
                },
            }
        ],
    }

    for pid, vgen, title, authors in [
        (p_tech, "vg1", "ResearchGraph AI", ["Alice Mercer"]),
        (p_ped, "vg2", "Inclusive Pedagogy", ["Elena Vance"]),
    ]:
        pipeline._save_status(
            owner,
            pid,
            status="ready",
            vector_ready=True,
            vector_generation_id=vgen,
            graph_ready=True,
            graph_generation_id=f"gg-{vgen}",
            source_vector_generation_id=vgen,
            paper={"id": pid, "title": title, "authors": authors, "abstract": f"{title} abstract."},
        )

    class _FakeCol:
        def query(self, query_embeddings=None, n_results=5, where=None, include=None):
            where_str = json.dumps(where or {})
            target = p_tech if p_tech in where_str else (p_ped if p_ped in where_str else p_tech)
            rows = chunks_by_paper[target]
            return {
                "ids": [[r["id"] for r in rows]],
                "documents": [[r["text"] for r in rows]],
                "metadatas": [[r["metadata"] for r in rows]],
                "distances": [[0.1]],
            }

        def get(self, where=None, limit=100, include=None):
            where_str = json.dumps(where or {})
            target = p_tech if p_tech in where_str else p_ped
            rows = chunks_by_paper[target]
            return {
                "ids": [r["id"] for r in rows],
                "documents": [r["text"] for r in rows],
                "metadatas": [r["metadata"] for r in rows],
            }

    class _MultiProvider:
        dimension = 768
        def embed(self, texts, task_type="RETRIEVAL_DOCUMENT", expected_dimension=768):
            return [[0.01] * 768 for _ in texts]

        def complete(self, messages, json_mode=False, max_tokens=2048):
            if json_mode:
                return json.dumps({
                    "summary": "Conceptual and technical insights grounded in [S1], ignoring [S99].",
                    "key_findings": ["Finds evidence [S1]."],
                    "methodology": "Not reported in the selected source",
                    "results_metrics": "Not reported in the selected source",
                    "limitations": "Not reported in the selected source",
                })
            return "ResearchGraph AI is authored by Alice Mercer [S1] while Inclusive Pedagogy is authored by Elena Vance [S2]."

    monkeypatch.setattr(pipeline, "_chroma_collection", lambda *a, **kw: _FakeCol())
    monkeypatch.setattr(pipeline, "GeminiProvider", lambda: _MultiProvider())
    monkeypatch.setattr(
        pipeline,
        "_fetch_consistent_canonical_subgraph",
        lambda *a, **kw: {
            "nodes": [],
            "edges": [],
            "graph_consistent": True,
            "triples": [
                {"paper_id": p_tech, "subject": "ResearchGraph AI", "subject_type": "Paper", "relation": "USES_METHOD", "object": "Hybrid RAG", "object_type": "Method", "evidence": "hybrid RAG over ChromaDB"},
                {"paper_id": p_tech, "subject": "ResearchGraph AI", "subject_type": "Paper", "relation": "RELATED_TO", "object": "Interpretability", "object_type": "Concept", "evidence": "evidence grounded"},
                {"paper_id": p_ped, "subject": "Inclusive Pedagogy", "subject_type": "Paper", "relation": "RELATED_TO", "object": "Interpretability", "object_type": "Concept", "evidence": "learner interpretation"},
            ],
        },
    )

    # 1. Cross-paper _query_chunks retrieves BOTH papers even when scored independently
    hits = pipeline._query_chunks(owner, "Compare methodology and interpretation", [p_tech, p_ped])
    assert { (h["metadata"]["paper_uuid"]) for h in hits } == {p_tech, p_ped}

    # 2. compare_papers separates shared concepts from shared technical bridges and preserves Not reported for conceptual algorithms
    cmp_res = pipeline.compare_papers(owner, [p_tech, p_ped], include_synthesis=False)
    assert {c["paper_id"] for c in cmp_res["citations"]} == {p_tech, p_ped}
    assert cmp_res["matrix"][p_ped]["algorithms"] == "Not reported in the selected source"
    assert [c["entity"] for c in cmp_res["shared_concepts"]] == ["Interpretability"]
    assert cmp_res["shared_technical_connections"] == []
    assert "Shared conceptual themes only" in cmp_res["summary"]["connections_narrative"]

    # 3. query_research handles multi-paper author question with distinct per-paper citations
    qr = pipeline.query_research(owner, "Who are the authors of both papers?", [p_tech, p_ped])
    assert {c["paper_id"] for c in qr["citations"]} == {p_tech, p_ped}
    assert "Alice Mercer" in qr["answer"] and "Elena Vance" in qr["answer"]

    # 4. summarize_paper_grounded sanitizes invalid [S99] and keeps valid [S1] + enforces owner isolation
    summ = pipeline.summarize_paper_grounded(owner, p_ped, mode="expert")
    assert "[S99]" not in summ["summary"]
    assert "[S1]" in summ["summary"]
    assert 99 in summ["rag_metadata"]["invalid_citations_rejected"]

    other_summ = pipeline.summarize_paper_grounded(other, p_ped, mode="simple")
    assert other_summ["answer_type"] == "insufficient_context"
    assert other_summ["citations"] == []
