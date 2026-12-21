from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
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

    calls: dict[str, int] = {"executemany": 0, "execute": 0, "rows": 0, "status_locks": 0}

    class _FakeBatchConn:
        def execute(self, _sql, _params=()):
            calls["execute"] += 1
            if _sql.startswith("SELECT state FROM app_private.paper_ingestion_runtime_state"):
                calls["status_locks"] += 1
                return SimpleNamespace(fetchone=lambda: None)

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
    assert calls["execute"] == 1
    assert calls["status_locks"] == 1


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


# ---------------------------------------------------------------------------
# Step 2: Mocked PostgreSQL pool regression coverage
# (These tests verify pool lifecycle/error handling without a live Postgres server.)
# ---------------------------------------------------------------------------


def _install_fake_psycopg_pool(monkeypatch, pool_cls):
    import sys
    import types

    fake_pool_mod = types.ModuleType("psycopg_pool")
    fake_pool_mod.ConnectionPool = pool_cls
    fake_psycopg_mod = types.ModuleType("psycopg")
    fake_rows_mod = types.ModuleType("psycopg.rows")
    fake_rows_mod.dict_row = object()
    monkeypatch.setitem(sys.modules, "psycopg_pool", fake_pool_mod)
    monkeypatch.setitem(sys.modules, "psycopg", fake_psycopg_mod)
    monkeypatch.setitem(sys.modules, "psycopg.rows", fake_rows_mod)


def test_mocked_pool_rejects_missing_dsn_and_invalid_config(monkeypatch):
    from backend import postgres_status_store

    postgres_status_store.close_pool()
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    with pytest.raises(RuntimeError, match="SUPABASE_DB_URL is required"):
        postgres_status_store._pool()

    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://user:pass@localhost:5432/testdb")
    monkeypatch.setenv("RG_STATUS_DB_POOL_SIZE", "not-an-int")
    try:
        with pytest.raises(ValueError):
            postgres_status_store._pool()
    finally:
        postgres_status_store.close_pool()


def test_mocked_pool_init_failure_and_stale_connection_check(monkeypatch):
    from backend import postgres_status_store

    created: list[dict] = []

    class _InitFailPool:
        check_connection = staticmethod(lambda _conn: None)

        def __init__(self, **kwargs):
            created.append(kwargs)
            self.closed = False

        def wait(self, timeout=10):
            raise RuntimeError("init connection failed")

        def close(self):
            self.closed = True

    _install_fake_psycopg_pool(monkeypatch, _InitFailPool)
    postgres_status_store.close_pool()
    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://user:pass@localhost:5432/testdb")
    monkeypatch.setenv("RG_STATUS_DB_POOL_SIZE", "4")
    monkeypatch.setenv("RG_STATUS_DB_POOL_TIMEOUT_SECONDS", "7")

    try:
        with pytest.raises(RuntimeError, match="init connection failed"):
            postgres_status_store.initialize_pool()
        assert len(created) == 1
        assert created[0]["check"] is _InitFailPool.check_connection
        assert created[0]["max_size"] == 4
        assert created[0]["timeout"] == 7.0
        assert created[0]["max_lifetime"] == 1800.0
        assert created[0]["max_idle"] == 300.0
    finally:
        postgres_status_store.close_pool()


def test_mocked_pool_recovers_after_interruption_shutdown_and_dsn_change(monkeypatch):
    from contextlib import contextmanager
    from backend import postgres_status_store

    instances: list = []

    class _RecoverablePool:
        check_connection = staticmethod(lambda _conn: None)

        def __init__(self, **kwargs):
            self.conninfo = kwargs["conninfo"]
            self.closed = False
            self.checkouts = 0
            instances.append(self)

        @contextmanager
        def connection(self):
            self.checkouts += 1
            if self.checkouts == 1:
                raise RuntimeError("temporary DB interruption")
            yield object()

        def close(self):
            self.closed = True

    _install_fake_psycopg_pool(monkeypatch, _RecoverablePool)
    postgres_status_store.close_pool()
    dsn1 = "postgresql://user:pass@host-a:5432/db1"
    dsn2 = "postgresql://user:pass@host-b:5432/db2"

    try:
        monkeypatch.setenv("SUPABASE_DB_URL", dsn1)
        # First checkout fails, second succeeds on the same pool instance
        with pytest.raises(RuntimeError, match="temporary DB interruption"):
            with postgres_status_store.readonly_connection():
                pass
        with postgres_status_store.readonly_connection() as conn:
            assert conn is not None
        assert len(instances) == 1
        assert not instances[0].closed

        # Explicit shutdown + recreation creates a fresh pool
        postgres_status_store.close_pool()
        assert instances[0].closed
        postgres_status_store._pool()
        assert len(instances) == 2
        assert instances[1].conninfo == dsn1

        # DSN change closes old pool and opens a new pool targeting the new DSN
        monkeypatch.setenv("SUPABASE_DB_URL", dsn2)
        postgres_status_store._pool()
        assert len(instances) == 3
        assert instances[1].closed
        assert instances[2].conninfo == dsn2
        assert not instances[2].closed
    finally:
        postgres_status_store.close_pool()


# ---------------------------------------------------------------------------
# Step 4: Exhaustive HTTP response cleanup coverage (Crossref, OpenAlex, arXiv)
# ---------------------------------------------------------------------------


def test_http_cleanup_on_errors_parse_failures_and_network_exceptions(monkeypatch):
    events: list[str] = []

    class _Resp:
        def __init__(self, tag: str, status_code: int, *, json_exc: Exception | None = None, text: str = "", close_exc: Exception | None = None):
            self.tag = tag
            self.status_code = status_code
            self._json_exc = json_exc
            self.text = text
            self._close_exc = close_exc

        def json(self):
            if self._json_exc is not None:
                raise self._json_exc
            return {}

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def close(self):
            events.append(f"close:{self.tag}")
            if self._close_exc is not None:
                raise self._close_exc

    # Crossref HTTP 500 with exploding close() -> must return None (not raise close error)
    assert (
        metadata_resolution.fetch_crossref_doi_metadata(
            "10.1109/ACCESS.2021.3069646",
            http_get=lambda _u, _h, _t: _Resp("crossref-500", 500, close_exc=RuntimeError("close boom")),
        )
        is None
    )
    # Crossref JSON parse failure with exploding close() -> must return None
    assert (
        metadata_resolution.fetch_crossref_doi_metadata(
            "10.1109/ACCESS.2021.3069646",
            http_get=lambda _u, _h, _t: _Resp("crossref-badjson", 200, json_exc=ValueError("bad json"), close_exc=RuntimeError("close boom")),
        )
        is None
    )
    # OpenAlex HTTP 503 with exploding close() -> must return None
    assert (
        metadata_resolution.fetch_openalex_doi_metadata(
            "10.1109/ACCESS.2021.3069646",
            http_get=lambda _u, _h, _t: _Resp("openalex-503", 503, close_exc=RuntimeError("close boom")),
        )
        is None
    )
    # OpenAlex JSON parse failure with exploding close() -> must return None
    assert (
        metadata_resolution.fetch_openalex_doi_metadata(
            "10.1109/ACCESS.2021.3069646",
            http_get=lambda _u, _h, _t: _Resp("openalex-badjson", 200, json_exc=ValueError("bad json"), close_exc=RuntimeError("close boom")),
        )
        is None
    )
    # Network exception during http_get -> returns None cleanly (Crossref/OpenAlex catch RequestException/OSError)
    def _raise_net(_u, _h, _t):
        raise OSError("network unreachable")

    assert metadata_resolution.fetch_crossref_doi_metadata("10.1109/ACCESS.2021.3069646", http_get=_raise_net) is None
    assert metadata_resolution.fetch_openalex_doi_metadata("10.1109/ACCESS.2021.3069646", http_get=_raise_net) is None

    # arXiv HTTP error with exploding close() -> original HTTP error must NOT be masked
    class _ArxivHttpErrSession:
        def get(self, _url, params=None, timeout=None):
            return _Resp("arxiv-503", 503, close_exc=RuntimeError("close boom"))

    monkeypatch.setattr(pipeline, "_session", lambda: _ArxivHttpErrSession())
    with pytest.raises(RuntimeError, match="HTTP 503"):
        pipeline._arxiv_metadata("arxiv:2512.09492")

    # arXiv malformed XML with exploding close() -> original XML parse error must NOT be masked
    class _ArxivBadXmlSession:
        def get(self, _url, params=None, timeout=None):
            return _Resp("arxiv-badxml", 200, text="<feed><unclosed", close_exc=RuntimeError("close boom"))

    monkeypatch.setattr(pipeline, "_session", lambda: _ArxivBadXmlSession())
    with pytest.raises(Exception) as xml_exc:
        pipeline._arxiv_metadata("arxiv:2512.09492")
    assert "close boom" not in str(xml_exc.value)

    # arXiv network exception propagates cleanly
    class _ArxivNetErrSession:
        def get(self, _url, params=None, timeout=None):
            raise ConnectionError("arxiv unreachable")

    monkeypatch.setattr(pipeline, "_session", lambda: _ArxivNetErrSession())
    with pytest.raises(ConnectionError, match="arxiv unreachable"):
        pipeline._arxiv_metadata("arxiv:2512.09492")

    assert events == [
        "close:crossref-500",
        "close:crossref-badjson",
        "close:openalex-503",
        "close:openalex-badjson",
        "close:arxiv-503",
        "close:arxiv-badxml",
    ]
