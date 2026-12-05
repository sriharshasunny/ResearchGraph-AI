"""Unit tests use synthetic snippets; they are not real academic records."""
import sqlite3
from pathlib import Path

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
    monkeypatch.setenv("EMBEDDING_API_KEY", "test-key")
    provider = pipeline.EmbeddingProvider()
    provider._post = lambda *_args, **_kwargs: {"data": [{"index": 1, "embedding": [0.2, 0.8]}, {"index": 0, "embedding": [0.1, 0.9]}]}
    assert provider.embed(["first synthetic text", "second synthetic text"]) == [[0.1, 0.9], [0.2, 0.8]]


def test_embedding_provider_rejects_non_vector_response(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_KEY", "test-key")
    provider = pipeline.EmbeddingProvider()
    provider._post = lambda *_args, **_kwargs: {"data": [{"index": 0, "embedding": []}]}
    with pytest.raises(pipeline.PipelineError, match="invalid vector"):
        provider.embed(["synthetic"])


def test_chroma_index_uses_upsert_with_stable_ids_and_prevents_owner_spoofing(monkeypatch):
    calls = []

    class FakeProvider:
        def embed(self, texts):
            return [[0.25, 0.75] for _ in texts]

    class FakeCollection:
        def upsert(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(pipeline, "EmbeddingProvider", FakeProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda: FakeCollection())
    chunk = {
        "id": "stable-fixture-id",
        "text": "Synthetic fixture passage",
        "metadata": {"paper_id": "fixture:synthetic", "owner_id": USER_B, "page": 1, "section": None},
    }
    pipeline._index_chunks(USER_A, [chunk])
    pipeline._index_chunks(USER_A, [chunk])
    assert [call["ids"] for call in calls] == [["stable-fixture-id"], ["stable-fixture-id"]]
    assert calls[0]["embeddings"] == [[0.25, 0.75]]
    assert calls[0]["metadatas"][0]["owner_id"] == USER_A
    assert "section" not in calls[0]["metadatas"][0]


def test_chroma_query_enforces_owner_and_paper_filters_and_rejects_foreign_rows(monkeypatch):
    query_calls = []

    class FakeProvider:
        def embed(self, texts):
            return [[0.5, 0.5] for _ in texts]

    class FakeCollection:
        def query(self, **kwargs):
            query_calls.append(kwargs)
            return {
                "ids": [["c-own", "c-foreign", "c-ownerless", "c-other-paper"]],
                "documents": [["Owner text", "Foreign text", "Legacy text", "Unrequested paper text"]],
                "metadatas": [[
                    {"owner_id": USER_A, "paper_id": "p1"},
                    {"owner_id": USER_B, "paper_id": "p1"},
                    {"paper_id": "p1"},
                    {"owner_id": USER_A, "paper_id": "p2"},
                ]],
                "distances": [[0.1, 0.1, 0.1, 0.1]],
            }

    monkeypatch.setattr(pipeline, "EmbeddingProvider", FakeProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda: FakeCollection())

    results = pipeline._query_chunks(USER_A, "What does p1 show?", ["p1"])
    assert len(query_calls) == 1
    assert query_calls[0]["where"] == {"$and": [{"owner_id": USER_A}, {"paper_id": {"$in": ["p1"]}}]}
    assert [row["chunk_id"] for row in results] == ["c-own"]
    assert results[0]["metadata"]["owner_id"] == USER_A


def test_chroma_two_users_with_identical_external_paper_id_stay_isolated(monkeypatch):
    store: dict[str, dict] = {}

    class FakeProvider:
        def embed(self, texts):
            return [[0.25, 0.75] for _ in texts]

    class InMemoryCollection:
        def upsert(self, *, ids, documents, metadatas, embeddings):
            for idx, item_id in enumerate(ids):
                store[item_id] = {"id": item_id, "document": documents[idx], "metadata": metadatas[idx], "embedding": embeddings[idx]}

        def _matches(self, meta, where):
            clauses = where.get("$and", [])
            for clause in clauses:
                for key, expected in clause.items():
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

        def get(self, *, where, limit, include):
            matched = [row for row in store.values() if self._matches(row["metadata"], where)][:limit]
            return {
                "ids": [row["id"] for row in matched],
                "documents": [row["document"] for row in matched],
                "metadatas": [row["metadata"] for row in matched],
            }

    # Add an ownerless legacy vector for the exact same external paper_id
    store["legacy-ownerless-id"] = {"id": "legacy-ownerless-id", "document": "Legacy public passage", "metadata": {"paper_id": "fixture:shared"}, "embedding": [0.25, 0.75]}

    monkeypatch.setattr(pipeline, "EmbeddingProvider", FakeProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda: InMemoryCollection())

    meta = {"id": "fixture:shared", "title": "Shared External Paper", "source": "Test", "source_url": "https://example.org/shared", "doi": None}
    page = {"page": 1, "section": "Results", "text": ("Synthetic empirical sentence about shared paper evaluation. " * 10)}
    chunks_a = pipeline._chunks(meta, [page], USER_A)
    chunks_b = pipeline._chunks(meta, [page], USER_B)

    pipeline._index_chunks(USER_A, chunks_a)
    pipeline._index_chunks(USER_B, chunks_b)

    res_a = pipeline._query_chunks(USER_A, "shared paper evaluation", ["fixture:shared"])
    res_b = pipeline._query_chunks(USER_B, "shared paper evaluation", ["fixture:shared"])
    assert res_a and all(row["metadata"]["owner_id"] == USER_A for row in res_a)
    assert res_b and all(row["metadata"]["owner_id"] == USER_B for row in res_b)
    assert {row["chunk_id"] for row in res_a}.isdisjoint({row["chunk_id"] for row in res_b})
    assert "legacy-ownerless-id" not in {row["chunk_id"] for row in res_a}

    get_a = pipeline.get_paper_chunks(USER_A, "fixture:shared")
    get_b = pipeline.get_paper_chunks(USER_B, "fixture:shared")
    assert all(row["metadata"]["owner_id"] == USER_A for row in get_a)
    assert all(row["metadata"]["owner_id"] == USER_B for row in get_b)


def test_chroma_get_paper_chunks_rejects_foreign_and_ownerless_rows(monkeypatch):
    get_calls = []

    class FakeCollection:
        def get(self, **kwargs):
            get_calls.append(kwargs)
            return {
                "ids": ["c-own", "c-foreign", "c-legacy", "c-wrong-paper"],
                "documents": ["Own", "Foreign", "Legacy", "Other"],
                "metadatas": [
                    {"owner_id": USER_A, "paper_id": "p1"},
                    {"owner_id": USER_B, "paper_id": "p1"},
                    {"paper_id": "p1"},
                    {"owner_id": USER_A, "paper_id": "p2"},
                ],
            }

    monkeypatch.setattr(pipeline, "_chroma_collection", lambda: FakeCollection())
    rows = pipeline.get_paper_chunks(USER_A, "p1", limit=25)
    assert get_calls[0]["where"] == {"$and": [{"owner_id": USER_A}, {"paper_id": "p1"}]}
    assert [row["chunk_id"] for row in rows] == ["c-own"]


def test_chroma_empty_selection_never_calls_embeddings_or_chroma(monkeypatch):
    class ForbiddenProvider:
        def embed(self, _texts):
            raise AssertionError("EmbeddingProvider must not run on empty paper_ids.")

    def forbidden_chroma():
        raise AssertionError("_chroma_collection must not be initialized on empty paper_ids.")

    monkeypatch.setattr(pipeline, "EmbeddingProvider", ForbiddenProvider)
    monkeypatch.setattr(pipeline, "_chroma_collection", forbidden_chroma)

    assert pipeline._query_chunks(USER_A, "What does it say?", []) == []
    assert pipeline._query_chunks(USER_A, "What does it say?", ["   "]) == []


def test_chroma_cloud_client_uses_server_environment(monkeypatch):
    from types import SimpleNamespace

    calls = []
    collection = object()

    class FakeClient:
        def get_or_create_collection(self, **kwargs):
            calls.append(("collection", kwargs))
            return collection

    def cloud_client(**kwargs):
        calls.append(("client", kwargs))
        return FakeClient()

    import sys
    monkeypatch.setitem(sys.modules, "chromadb", SimpleNamespace(CloudClient=cloud_client))
    monkeypatch.setenv("CHROMA_API_KEY", "test-cloud-key")
    monkeypatch.setenv("CHROMA_TENANT", "test-tenant")
    monkeypatch.setenv("CHROMA_DATABASE", "test-database")
    monkeypatch.delenv("CHROMA_HOST", raising=False)

    assert pipeline._chroma_collection() is collection
    assert calls == [
        ("client", {"api_key": "test-cloud-key", "tenant": "test-tenant", "database": "test-database"}),
        ("collection", {"name": "researchgraph_public", "metadata": {"hnsw:space": "cosine"}}),
    ]


def test_chroma_cloud_requires_all_settings(monkeypatch):
    from types import SimpleNamespace
    import sys

    monkeypatch.setitem(sys.modules, "chromadb", SimpleNamespace())
    monkeypatch.setenv("CHROMA_API_KEY", "test-cloud-key")
    monkeypatch.delenv("CHROMA_TENANT", raising=False)
    monkeypatch.delenv("CHROMA_DATABASE", raising=False)
    with pytest.raises(pipeline.PipelineError, match="requires CHROMA_API_KEY"):
        pipeline._chroma_collection()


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


def test_neo4j_reads_enforce_owner_filters_and_reject_foreign_or_ownerless_records(monkeypatch):
    executed_queries = []

    class FakeRecord:
        def __init__(self, mapping):
            self._mapping = mapping

        def data(self):
            return dict(self._mapping)

        def get(self, key, default=None):
            return self._mapping.get(key, default)

        def __getitem__(self, key):
            return self._mapping[key]

    class FakeRel(dict):
        def __init__(self, rel_type, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.type = rel_type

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

    # 1. _query_graph filters & post-validation
    query_rows = [
        FakeRecord({"paper_id": "p1", "paper_title": "Owned", "relation": "USES_METHOD", "entity": "GraphRAG", "entity_type": "Method", "evidence": "ok", "page": 1, "p_owner_id": USER_A, "n_owner_id": USER_A, "r_owner_id": USER_A}),
        FakeRecord({"paper_id": "p1", "paper_title": "ForeignNode", "relation": "USES_METHOD", "entity": "Leak", "entity_type": "Method", "evidence": "no", "page": 1, "p_owner_id": USER_A, "n_owner_id": USER_B, "r_owner_id": USER_A}),
        FakeRecord({"paper_id": "p1", "paper_title": "Legacy", "relation": "USES_METHOD", "entity": "LegacyEntity", "entity_type": "Method", "evidence": "no", "page": 1, "p_owner_id": None, "n_owner_id": USER_A, "r_owner_id": USER_A}),
    ]
    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: FakeDriver(query_rows))
    q_res = pipeline._query_graph(USER_A, ["p1"], ["GraphRAG"])
    assert len(q_res) == 1 and q_res[0]["entity"] == "GraphRAG"
    assert "p.owner_id=$owner_id" in executed_queries[-1][0]
    assert "r.owner_id=$owner_id" in executed_queries[-1][0]
    assert executed_queries[-1][1]["owner_id"] == USER_A

    # 2. get_graph_for_paper filters & post-validation
    paper_rows = [
        FakeRecord({"p": {"key": "pk-a", "name": "Owned Paper", "paper_id": "p1", "source_url": "https://example.org/p1", "owner_id": USER_A}, "n": {"key": "ek-a", "name": "GraphRAG", "type": "Method", "owner_id": USER_A}, "relation": "USES_METHOD", "evidence": "e1", "page": 2, "r_owner_id": USER_A}),
        FakeRecord({"p": {"key": "pk-a", "name": "Owned Paper", "paper_id": "p1", "source_url": "https://example.org/p1", "owner_id": USER_A}, "n": {"key": "ek-b", "name": "Foreign Entity", "type": "Method", "owner_id": USER_B}, "relation": "USES_METHOD", "evidence": "e2", "page": 2, "r_owner_id": USER_B}),
    ]
    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: FakeDriver(paper_rows))
    paper_graph = pipeline.get_graph_for_paper(USER_A, "p1")
    assert [node["id"] for node in paper_graph["nodes"]] == ["pk-a", "ek-a"]
    assert len(paper_graph["edges"]) == 1

    # 3. get_graph filters & post-validation
    full_rows = [
        FakeRecord({"a": {"key": "pk-a", "name": "Owned", "type": "Paper", "paper_id": "p1", "owner_id": USER_A}, "r": FakeRel("USES_METHOD", owner_id=USER_A, evidence="ev1", page=1, evidence_id="evid1"), "b": {"key": "ek-a", "name": "GraphRAG", "type": "Method", "owner_id": USER_A}}),
        FakeRecord({"a": {"key": "pk-a", "name": "Owned", "type": "Paper", "paper_id": "p1", "owner_id": USER_A}, "r": FakeRel("USES_METHOD", owner_id=None, evidence="legacy", page=1, evidence_id="evid2"), "b": {"key": "ek-legacy", "name": "Legacy", "type": "Method"}}),
    ]
    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: FakeDriver(full_rows))
    full_graph = pipeline.get_graph(USER_A)
    assert [node["id"] for node in full_graph["nodes"]] == ["pk-a", "ek-a"]
    assert len(full_graph["edges"]) == 1

    # 4. get_graph_search filters & post-validation
    search_rows = [
        FakeRecord({"id": "ek-a", "label": "GraphRAG", "type": "Method", "paperId": None, "sourceUrl": None, "owner_id": USER_A}),
        FakeRecord({"id": "ek-b", "label": "ForeignRAG", "type": "Method", "paperId": None, "sourceUrl": None, "owner_id": USER_B}),
        FakeRecord({"id": "ek-legacy", "label": "LegacyRAG", "type": "Method", "paperId": None, "sourceUrl": None, "owner_id": None}),
    ]
    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: FakeDriver(search_rows))
    search_res = pipeline.get_graph_search(USER_A, "RAG")
    assert search_res == [{"id": "ek-a", "label": "GraphRAG", "type": "Method", "paperId": None, "sourceUrl": None}]


def test_neo4j_empty_selection_never_opens_driver(monkeypatch):
    def forbidden_driver():
        raise AssertionError("_neo4j_driver must not be opened for empty paper_ids.")

    monkeypatch.setattr(pipeline, "_neo4j_driver", forbidden_driver)
    assert pipeline._query_graph(USER_A, [], ["attention", "graph"]) == []
    assert pipeline._query_graph(USER_A, ["  "], ["attention", "graph"]) == []


def test_neo4j_query_normalizes_terms_and_skips_driver_when_empty(monkeypatch):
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
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    metadata = {"id": "fixture:synthetic", "title": "Synthetic test paper", "authors": [], "topics": []}
    chunk = {"id": "chunk-1", "text": "The authors evaluate the synthetic method on SampleSet.", "metadata": {"page": 2}}

    class FakeProvider:
        def complete(self, *_args, **_kwargs):
            return '{"entities":[{"type":"Dataset","name":"SampleSet"}],"relationships":[{"source_type":"Paper","source_name":"Synthetic test paper","target_type":"Dataset","target_name":"SampleSet","type":"USES_DATASET","evidence":"evaluate the synthetic method on SampleSet","chunk_id":"chunk-1","page":2},{"source_type":"Paper","source_name":"Synthetic test paper","target_type":"Dataset","target_name":"InventedSet","type":"USES_DATASET","evidence":"This quote is not in the document.","chunk_id":"chunk-1","page":2}]}'

    monkeypatch.setattr(pipeline, "EmbeddingProvider", FakeProvider)
    entities, relations = pipeline._extract_graph(metadata, [chunk])
    assert any(entity["name"] == "SampleSet" for entity in entities)
    assert len(relations) == 1
    assert relations[0]["evidence"] in chunk["text"]


def test_graph_extraction_supports_abstract_only_chunks_without_page_metadata(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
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

    monkeypatch.setattr(pipeline, "EmbeddingProvider", FakeProvider)
    entities, relations = pipeline._extract_graph(metadata, [chunk])
    assert any(entity["name"] == "SparseGraph" for entity in entities)
    assert len(relations) == 1
    assert relations[0]["evidence"] == "introduces SparseGraph to retrieve multi-hop evidence"
    assert relations[0]["page"] is None


def test_same_name_arxiv_authors_are_not_merged_across_records(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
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

    oa_doi_meta = pipeline.get_paper_metadata("doi:10.48550/ARXIV.1706.03762")
    oa_id_meta = pipeline.get_paper_metadata("https://api.openalex.org/works/w2626778328")
    arxiv_meta = pipeline.get_paper_metadata("https://arxiv.org/abs/1706.03762v7")

    assert openalex_calls == [
        "https://api.openalex.org/works/https://doi.org/10.48550/arxiv.1706.03762",
        "https://openalex.org/W2626778328",
    ]
    assert arxiv_calls == [(pipeline.ARXIV_API, {"id_list": "1706.03762v7"})]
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
    seen_vector_paper_ids: list[str] = []
    seen_graph_paper_ids: list[str] = []
    monkeypatch.setattr(
        pipeline,
        "_index_chunks",
        lambda _owner, chunks, **_kw: seen_vector_paper_ids.extend(c["metadata"]["paper_id"] for c in chunks),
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
    assert seen_vector_paper_ids and all(pid == ext_id for pid in seen_vector_paper_ids)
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
