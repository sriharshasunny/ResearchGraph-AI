from __future__ import annotations

import ast
from pathlib import Path
import uuid

import pytest

from backend import auth, metadata_resolution, observability, pipeline
from backend.postgres_vector_store import PgVectorStoreError, PostgresVectorCollection, _compile_where
from backend import postgres_vector_store


def test_secret_redaction_covers_gemini_keys_and_postgres_dsns():
    raw = (
        "key=AIzaSyDummySecretKeyValue1234567890 "
        "dsn=postgresql://researchgraph_login:SuperSecretPass99@db.example.com:5432/postgres "
        "pg=postgres://admin:AnotherPass!@host:6543/db "
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig "
        "event=ok status=200"
    )
    scrubbed = observability.redact_sensitive_text(raw)
    assert "AIzaSyDummySecretKeyValue1234567890" not in scrubbed
    assert "SuperSecretPass99" not in scrubbed
    assert "AnotherPass!" not in scrubbed
    assert "eyJhbGciOiJIUzI1NiJ9.payload.sig" not in scrubbed
    assert "[REDACTED_GEMINI_KEY]" in scrubbed
    assert "event=ok status=200" in scrubbed


def test_pgvector_collection_rejects_unscoped_and_cross_owner_filters():
    col = PostgresVectorCollection(
        embedding_model="gemini-embedding-001",
        embedding_dimension=768,
        schema_version="8c3.v1",
    )
    vec = [0.01] * 768
    owner_a = str(uuid.uuid4())
    owner_b = str(uuid.uuid4())

    with pytest.raises(PgVectorStoreError):
        col.query(query_embeddings=[vec], n_results=5, where={"paper_uuid": str(uuid.uuid4())})
    with pytest.raises(PgVectorStoreError):
        col.query(
            query_embeddings=[vec],
            n_results=5,
            where={"$or": [{"owner_id": owner_a}, {"owner_id": owner_b}]},
        )
    with pytest.raises(PgVectorStoreError):
        col.get(where={"paper_uuid": str(uuid.uuid4())})
    with pytest.raises(PgVectorStoreError):
        col.delete(where={"paper_uuid": str(uuid.uuid4())})


def test_pgvector_rejects_wrong_dimension_and_unallowlisted_filter_fields():
    with pytest.raises(PgVectorStoreError):
        PostgresVectorCollection(
            embedding_model="gemini-embedding-001",
            embedding_dimension=1536,
            schema_version="8c3.v1",
        )
    with pytest.raises(PgVectorStoreError):
        _compile_where({"owner_id": str(uuid.uuid4()), "1=1; DROP TABLE papers;--": "x"})


def test_auth_rejects_empty_malformed_and_oversized_tokens(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    for bad in ("", "not-a-jwt", "a" * 20000):
        with pytest.raises(auth.InvalidAccessToken):
            auth.verify_access_token(bad)


def test_no_openai_or_chromadb_imports_in_active_backend_modules():
    backend_dir = Path(__file__).resolve().parent.parent
    forbidden = {"openai", "chromadb"}
    offenders: list[str] = []
    for py_file in sorted(backend_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in forbidden:
                        offenders.append(f"{py_file.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in forbidden:
                    offenders.append(f"{py_file.name}: from {node.module} import ...")
    assert offenders == []


def test_pgvector_upsert_batches_with_executemany(monkeypatch):
    from contextlib import contextmanager

    calls: dict[str, int] = {"executemany": 0, "execute": 0, "rows": 0}

    class _FakeBatchConn:
        def execute(self, _sql, _params=()):
            calls["execute"] += 1

        def executemany(self, _sql, params_seq):
            calls["executemany"] += 1
            calls["rows"] += len(params_seq)

    @contextmanager
    def _fake_tx():
        yield _FakeBatchConn()

    monkeypatch.setattr(postgres_vector_store.database, "write_transaction", _fake_tx)
    col = PostgresVectorCollection(
        embedding_model="gemini-embedding-001",
        embedding_dimension=768,
        schema_version="8c3.v1",
    )
    owner = str(uuid.uuid4())
    paper = str(uuid.uuid4())
    metas = [
        {
            "owner_id": owner,
            "paper_uuid": paper,
            "generation_id": "g1",
            "generation_seq": 1,
            "chunk_id": f"c{i}",
            "chunk_index": i,
            "embedding_model": "gemini-embedding-001",
            "embedding_dimension": 768,
            "chunker_version": "v1",
            "content_fingerprint": "cf",
            "text_fingerprint": "tf",
            "metadata_fingerprint": "mf",
        }
        for i in range(3)
    ]
    col.upsert(
        ids=["r0", "r1", "r2"],
        documents=["doc 0", "doc 1", "doc 2"],
        metadatas=metas,
        embeddings=[[0.01] * 768 for _ in range(3)],
    )
    assert calls["executemany"] == 1
    assert calls["rows"] == 3
    assert calls["execute"] == 0


def test_pgvector_heartbeat_uses_single_connection_checkout(monkeypatch):
    from contextlib import contextmanager

    checkouts = {"count": 0}

    class _FakeCursorResult:
        def __init__(self, row):
            self._row = row

        def fetchone(self):
            return self._row

    class _FakeConn:
        def execute(self, sql, _params=()):
            if "extversion" in sql:
                return _FakeCursorResult(
                    {"vector_version": "0.8.0", "chunks_table": "app_private.paper_chunks", "embedding_type": "vector(768)"}
                )
            if "has_table_privilege" in sql:
                return _FakeCursorResult({"can_select": True, "can_use_schema": True})
            return _FakeCursorResult({"?column?": 1})

    @contextmanager
    def _fake_ro():
        checkouts["count"] += 1
        yield _FakeConn()

    monkeypatch.setattr(postgres_vector_store.database, "readonly_connection", _fake_ro)
    col = PostgresVectorCollection(
        embedding_model="gemini-embedding-001",
        embedding_dimension=768,
        schema_version="8c3.v1",
    )
    col.heartbeat()
    assert checkouts["count"] == 1


def test_metadata_and_arxiv_http_responses_are_always_closed(monkeypatch):
    closed = {"crossref": False, "openalex": False, "arxiv": False}

    class _ClosableResp:
        def __init__(self, key: str, status_code: int = 200, text: str = ""):
            self.key = key
            self.status_code = status_code
            self.text = text

        def json(self):
            return {}

        def raise_for_status(self):
            return None

        def close(self):
            closed[self.key] = True

    metadata_resolution.fetch_crossref_doi_metadata(
        "10.1109/ACCESS.2021.3069646",
        http_get=lambda _u, _h, _t: _ClosableResp("crossref", 404),
    )
    metadata_resolution.fetch_openalex_doi_metadata(
        "10.1109/ACCESS.2021.3069646",
        http_get=lambda _u, _h, _t: _ClosableResp("openalex", 404),
    )

    atom = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        "<entry><id>http://arxiv.org/abs/2512.09492</id>"
        "<title>Test</title><summary>Summary</summary>"
        "<published>2025-12-10T00:00:00Z</published></entry></feed>"
    )

    class _FakeSession:
        def get(self, _url, params=None, timeout=None):
            return _ClosableResp("arxiv", 200, atom)

    monkeypatch.setattr(pipeline, "_session", lambda: _FakeSession())
    pipeline._arxiv_metadata("arxiv:2512.09492")

    assert closed == {"crossref": True, "openalex": True, "arxiv": True}


def test_http_close_exception_never_overrides_result_or_error(monkeypatch):
    class _ExplodingCloseResp:
        def __init__(self, status_code: int = 200, text: str = ""):
            self.status_code = status_code
            self.text = text

        def json(self):
            return {
                "status": "ok",
                "message": {
                    "DOI": "10.1109/ACCESS.2021.3069646",
                    "title": ["Plant Disease Detection and Classification by Deep Learning—A Review"],
                },
            }

        def raise_for_status(self):
            return None

        def close(self):
            raise RuntimeError("socket close failed")

    rec = metadata_resolution.fetch_crossref_doi_metadata(
        "10.1109/ACCESS.2021.3069646",
        http_get=lambda _u, _h, _t: _ExplodingCloseResp(200),
    )
    assert rec is not None
    assert rec.doi == "10.1109/access.2021.3069646"

    atom = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        "<entry><id>http://arxiv.org/abs/2512.09492</id>"
        "<title>Safe Close</title><summary>Summary</summary>"
        "<published>2025-12-10T00:00:00Z</published></entry></feed>"
    )

    class _FakeSession:
        def get(self, _url, params=None, timeout=None):
            return _ExplodingCloseResp(200, atom)

    monkeypatch.setattr(pipeline, "_session", lambda: _FakeSession())
    arxiv_rec = pipeline._arxiv_metadata("arxiv:2512.09492")
    assert arxiv_rec is not None
    assert arxiv_rec["title"] == "Safe Close"
