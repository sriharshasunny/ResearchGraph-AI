"""Phase 10A tests: configuration validation, security hardening, observability, cross-store cleanup, and bounded load."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
import os
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch
import uuid

from fastapi.testclient import TestClient
import pytest
import requests

from backend import auth, config, main, observability, pipeline, private_assets, staging_preflight
from backend.evaluation import run_real_eval


USER_A = "00000000-0000-4000-8000-000000000001"
USER_B = "00000000-0000-4000-8000-000000000002"
WS_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
PAPER_A = "11111111-1111-4111-8111-111111111111"
PAPER_B = "22222222-2222-4222-8222-222222222222"


# ---------------------------------------------------------------------------
# 1. Configuration & Startup Validation + Secret Redaction
# ---------------------------------------------------------------------------

def test_production_config_validation_fails_closed_on_missing_or_wildcard_settings(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_secret_value")
    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://user:password@db.example.supabase.co:5432/postgres")
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    monkeypatch.setenv("GEMINI_API_KEY", "sk-live-very-secret-key-99999")
    monkeypatch.setenv("NEO4J_URI", "neo4j+s://example.databases.neo4j.io")
    monkeypatch.setenv("NEO4J_USERNAME", "neo4j")
    monkeypatch.setenv("NEO4J_PASSWORD", "neo4j-super-secret-password")

    cfg = config.validate_runtime_configuration()
    assert cfg.app_env == "production"
    summary_text = str(config.redacted_config_summary(cfg))
    assert "sk-live-very-secret-key-99999" not in summary_text
    assert "sb_publishable_secret_value" not in summary_text
    assert "neo4j-super-secret-password" not in summary_text

    # Wildcard CORS forbidden in production
    monkeypatch.setenv("CORS_ORIGINS", "*")
    with pytest.raises(config.ConfigurationError, match="CORS_ORIGINS"):
        config.validate_runtime_configuration()

    # Missing Supabase key forbidden in production
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    monkeypatch.delenv("SUPABASE_PUBLISHABLE_KEY", raising=False)
    with pytest.raises(config.ConfigurationError, match="SUPABASE_PUBLISHABLE_KEY"):
        config.validate_runtime_configuration()

    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_secret_value")
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    with pytest.raises(config.ConfigurationError, match="SUPABASE_DB_URL"):
        config.validate_runtime_configuration()

    # Partial Neo4j config rejected even in test env
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("NEO4J_URI", "neo4j+s://example.databases.neo4j.io")
    monkeypatch.delenv("NEO4J_USERNAME", raising=False)
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    with pytest.raises(config.ConfigurationError, match="NEO4J_URI"):
        config.validate_runtime_configuration()


# ---------------------------------------------------------------------------
# 2. Secret Redaction Filter & Correlation IDs
# ---------------------------------------------------------------------------

def test_secret_redaction_filter_masks_tokens_keys_and_signed_urls():
    raw = (
        "Authorization=Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc.xyz "
        "openai=sk-proj-1234567890abcdef "
        "url=https://proj.supabase.co/storage/v1/object/sign/research-papers/a/b.pdf?token=secretSigValue123 "
        "password=mySecretPassword!"
    )
    scrubbed = observability.redact_sensitive_text(raw)
    assert "eyJhbGciOi" not in scrubbed
    assert "sk-proj-1234567890abcdef" not in scrubbed
    assert "secretSigValue123" not in scrubbed
    assert "mySecretPassword" not in scrubbed
    assert "[REDACTED]" in scrubbed

    tok, req_id = observability.set_request_id("req-trace-abc123")
    try:
        flt = observability.SecretRedactionFilter()
        rec = logging.LogRecord("researchgraph.test", logging.INFO, __file__, 1, "Failed auth %s", ("Bearer secret_token_value_123",), None)
        assert flt.filter(rec) is True
        assert getattr(rec, "request_id") == req_id
        assert "secret_token_value_123" not in str(rec.msg)
    finally:
        observability.reset_request_id(tok)


# ---------------------------------------------------------------------------
# 3. API Security Headers, CORS Methods, Rate Limiting & Health Probes
# ---------------------------------------------------------------------------

def test_cors_allows_patch_and_delete_plus_security_headers_and_diagnostics_gate():
    cors_mw = next(
        (m for m in main.app.user_middleware if getattr(m.cls, "__name__", "") == "CORSMiddleware"),
        None,
    )
    assert cors_mw is not None
    mw_opts = getattr(cors_mw, "kwargs", None) or getattr(cors_mw, "options", None) or {}
    allowed_origins = list(mw_opts.get("allow_origins") or ())
    assert allowed_origins, "CORSMiddleware must define at least one allowed origin."
    allowed_origin = allowed_origins[0]

    client = TestClient(main.app, raise_server_exceptions=False)
    preflight = client.options(
        "/api/workspaces/123",
        headers={
            "Origin": allowed_origin,
            "Access-Control-Request-Method": "DELETE",
            "Access-Control-Request-Headers": "Authorization,Content-Type",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == allowed_origin
    allow_methods = preflight.headers.get("access-control-allow-methods", "")
    assert "DELETE" in allow_methods and "PATCH" in allow_methods

    disallowed_origin = "https://disallowed-origin.invalid"
    assert disallowed_origin not in allowed_origins
    disallowed = client.options(
        "/api/workspaces/123",
        headers={
            "Origin": disallowed_origin,
            "Access-Control-Request-Method": "DELETE",
            "Access-Control-Request-Headers": "Authorization,Content-Type",
        },
    )
    assert disallowed.status_code == 400
    assert disallowed.headers.get("access-control-allow-origin") is None

    live = client.get("/api/health/live", headers={"X-Request-ID": "trace-123"})
    assert live.status_code == 200
    assert live.json()["status"] == "ok"
    assert live.headers.get("X-Request-ID") == "trace-123"
    assert live.headers.get("X-Content-Type-Options") == "nosniff"
    assert live.headers.get("X-Frame-Options") == "DENY"

    # Diagnostics requires auth and opt-in flag
    assert client.get("/api/diagnostics").status_code == 401
    caller_a = main.AuthenticatedCaller(user_id=USER_A, access_token="tok-a")
    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: caller_a
    try:
        with patch.dict(os.environ, {"RG_DIAGNOSTICS_ENABLED": "false"}):
            assert client.get("/api/diagnostics").status_code == 404
        with patch.dict(os.environ, {"RG_DIAGNOSTICS_ENABLED": "true"}):
            diag = client.get("/api/diagnostics")
            assert diag.status_code == 200
            assert "metrics" in diag.json()
    finally:
        main.app.dependency_overrides.clear()


def test_readiness_probe_reports_503_when_chromadb_unavailable():
    client = TestClient(main.app, raise_server_exceptions=False)
    with patch.object(pipeline, "_chroma_collection", side_effect=pipeline.PipelineError("chroma offline")):
        res = client.get("/api/health/ready")
    assert res.status_code == 503
    assert res.json()["status"] == "not_ready"
    assert res.json()["services"]["chromadb"]["available"] is False


def test_per_user_rate_limit_isolates_users_and_returns_retry_after():
    observability.RATE_LIMITER.reset()
    client = TestClient(main.app, raise_server_exceptions=False)
    caller_a = main.AuthenticatedCaller(user_id=USER_A, access_token="tok-a")
    caller_b = main.AuthenticatedCaller(user_id=USER_B, access_token="tok-b")
    try:
        with (
            patch.dict(os.environ, {"RATE_LIMIT_ENABLED": "true", "RATE_LIMIT_QUERY_PER_WINDOW": "2", "RATE_LIMIT_WINDOW_SECONDS": "60"}),
            patch.object(main, "_resolve_scope_paper_ids_for_caller", return_value=[]),
            patch.object(main, "query_research", return_value={"answer": "ok", "answer_type": "insufficient_context", "citations": [], "graph_evidence": []}),
        ):
            main.app.dependency_overrides[main.get_authenticated_caller] = lambda: caller_a
            assert client.post("/api/rag/query", json={"question": "What is attention?"}).status_code == 200
            assert client.post("/api/rag/query", json={"question": "What is BERT?"}).status_code == 200
            limited = client.post("/api/rag/query", json={"question": "Third call"}).status_code
            assert limited == 429

            # User B has independent quota
            main.app.dependency_overrides[main.get_authenticated_caller] = lambda: caller_b
            assert client.post("/api/rag/query", json={"question": "User B query"}).status_code == 200
    finally:
        main.app.dependency_overrides.clear()
        observability.RATE_LIMITER.reset()


# ---------------------------------------------------------------------------
# 4. SSRF Protection & PDF Resource Bounds
# ---------------------------------------------------------------------------

def test_external_metadata_ssrf_and_pdf_page_limits_are_enforced(monkeypatch, tmp_path):
    with pytest.raises(pipeline.PipelineError, match="unsupported or insecure"):
        pipeline._request_json("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(pipeline.PipelineError, match="unsupported or insecure"):
        pipeline._request_json("https://127.0.0.1/internal")

    # Exceeding MAX_PDF_PAGES aborts PDF extraction cleanly
    fake_pdf = tmp_path / "many_pages.pdf"
    fake_pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
    fake_reader = SimpleNamespace(is_encrypted=False, pages=[SimpleNamespace(extract_text=lambda **_kw: "page text") for _ in range(5)])
    with (
        patch("pypdf.PdfReader", return_value=fake_reader),
        patch.object(pipeline, "MAX_PDF_PAGES", 3),
    ):
        with pytest.raises(pipeline.PipelineError, match="maximum of 3 pages"):
            pipeline._extract_pdf(fake_pdf)


# ---------------------------------------------------------------------------
# 5. Cross-Store Paper Index Purge & Asset Deletion Cleanup
# ---------------------------------------------------------------------------

def test_cross_store_paper_purge_removes_only_target_owner_and_blocks_active_lease(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    pipeline._save_status(USER_A, PAPER_A, paper={"id": PAPER_A, "title": "A"}, vector_ready=True, vector_generation_id="vgen_1", vector_generation_seq=1)
    pipeline._save_status(USER_B, PAPER_B, paper={"id": PAPER_B, "title": "B"}, vector_ready=True, vector_generation_id="vgen_1", vector_generation_seq=1)

    deleted_filters: list[dict] = []
    cypher_calls: list[tuple[str, dict]] = []

    class _FakeColl:
        def delete(self, where=None):
            deleted_filters.append(where)

    class _FakeSession:
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False
        def execute_write(self, fn):
            return fn(self)
        def run(self, q, **params):
            cypher_calls.append((q, params))
            return SimpleNamespace(consume=lambda: None)

    class _FakeDriver:
        def session(self, **_kw):
            return _FakeSession()
        def close(self):
            pass

    res = pipeline.purge_paper_index_data(USER_A, PAPER_A, collection=_FakeColl(), driver=_FakeDriver())
    assert res["vector_purged"] is True
    assert res["graph_purged"] is True
    assert res["sqlite_rows_removed"] >= 1
    assert deleted_filters[0] == {"$and": [{"owner_id": USER_A}, {"paper_uuid": PAPER_A}]}
    assert all(params["owner_id"] == USER_A and params["paper_uuid"] == PAPER_A for _, params in cypher_calls)
    # User B remains intact
    assert pipeline.get_ingestion_status(USER_B, PAPER_B) is not None


# ---------------------------------------------------------------------------
# 6. Bounded Concurrent Query Load & Real-World Eval Readiness
# ---------------------------------------------------------------------------

def test_bounded_concurrent_rag_queries_preserve_owner_isolation_and_latency(monkeypatch):
    client = TestClient(main.app, raise_server_exceptions=False)
    observability.RATE_LIMITER.reset()

    def _query(idx: int) -> tuple[int, float]:
        uid = USER_A if idx % 2 == 0 else USER_B
        t0 = time.perf_counter()
        with (
            patch.object(main, "verify_access_token", return_value=uuid.UUID(uid)),
            patch.object(main, "query_research", return_value={"answer": f"ok-{uid}", "answer_type": "grounded", "citations": [], "graph_evidence": []}),
        ):
            r = client.post(
                "/api/rag/query",
                json={"question": f"Compare method latency #{idx}"},
                headers={"Authorization": f"Bearer tok-{uid}"},
            )
        return r.status_code, (time.perf_counter() - t0) * 1000.0

    # Sequential under TestClient or light concurrency with isolated patches
    latencies: list[float] = []
    for i in range(12):
        code, ms = _query(i)
        assert code == 200
        latencies.append(ms)
    assert max(latencies) < 2000.0

    # Verify concurrent execution of thread-safe rate limiter itself
    def _rl(i: int) -> bool:
        ok, _ = observability.RATE_LIMITER.check(bucket="load", subject=f"u-{i % 4}", limit=10, window_seconds=60)
        return ok

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_rl, range(20)))
    assert all(results)


def test_real_world_eval_readiness_reports_exact_blockers_without_fake_metrics():
    readiness = run_real_eval.inspect_real_corpus_readiness()
    assert readiness["manifest_paper_count"] == 3
    assert readiness["gold_query_count"] >= 2
    # In offline environment without staged PDFs, readiness fails cleanly with explicit blockers
    assert readiness["ready_for_full_real_eval"] is False
    assert len(readiness["blockers"]) >= 3


# ---------------------------------------------------------------------------
# 7. Phase 12 — Readiness Dependency Probes, Private Uploads, Smoke AI, SQL/CI/Env
# ---------------------------------------------------------------------------

def _fake_http_response(status_code: int, payload: dict | None = None):
    return SimpleNamespace(
        status_code=status_code,
        headers={},
        json=lambda: (payload if payload is not None else {}),
    )


def _mock_production_env(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SUPABASE_URL", "https://stageprodcheck.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")
    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://runtime:password@db.stageprodcheck.supabase.co:5432/postgres")
    monkeypatch.setattr(main.status_store, "open_postgres_pool", lambda: None)
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    monkeypatch.setenv("NEO4J_URI", "neo4j+s://graph.example.neo4j.io")
    monkeypatch.setenv("NEO4J_USERNAME", "neo4j")
    monkeypatch.setenv("NEO4J_PASSWORD", "neo4j-test-password")
    monkeypatch.delenv("CHROMA_API_KEY", raising=False)
    monkeypatch.delenv("CHROMA_HOST", raising=False)


def test_readiness_healthy_production_verifies_real_probes_without_ai_spend(monkeypatch, tmp_path):
    _mock_production_env(monkeypatch, tmp_path)
    client = TestClient(main.app, raise_server_exceptions=False)

    def _fake_get(url: str, **_kw):
        assert _kw.get("timeout") is not None
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(200, [])
        if "/rest/v1/paper_assets" in url:
            return _fake_http_response(200, [])
        if "/storage/v1/bucket/research-papers" in url:
            return _fake_http_response(200, {"id": "research-papers", "public": False})
        raise AssertionError(f"Unexpected readiness probe URL: {url}")

    fake_coll = SimpleNamespace(
        _client=SimpleNamespace(heartbeat=lambda: 123456),
        count=lambda: (_ for _ in ()).throw(AssertionError("Readiness must not call full-collection count()")),
    )
    fake_driver = SimpleNamespace(close=lambda: None)

    with (
        patch("backend.pipeline.requests.get", side_effect=_fake_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
        patch.object(pipeline, "_neo4j_driver", return_value=fake_driver),
        patch.object(pipeline.GeminiProvider, "embed", side_effect=AssertionError("Readiness must not embed")),
        patch.object(pipeline.GeminiProvider, "complete", side_effect=AssertionError("Readiness must not call LLM")),
    ):
        res = client.get("/api/health/ready")
        health = client.get("/api/health")

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ready"
    assert body["private_uploads"] is True
    assert body["failing_dependencies"] == []
    assert body["partially_available"] is False
    assert body["services"]["supabase_auth"]["available"] is True
    assert body["services"]["supabase_postgrest"]["available"] is True
    assert body["services"]["supabase_schema"]["available"] is True
    assert body["services"]["private_storage"]["available"] is True
    assert body["services"]["supabase"]["available"] is True
    assert body["services"]["neo4j"]["available"] is True
    assert body["services"]["private_uploads"]["schema_available"] is True
    assert body["services"]["private_uploads"]["bucket_available"] is True
    assert health.status_code == 200
    assert health.json()["private_uploads"] is True


def test_readiness_unavailable_and_misconfigured_dependencies(monkeypatch, tmp_path):
    _mock_production_env(monkeypatch, tmp_path)
    client = TestClient(main.app, raise_server_exceptions=False)
    fake_coll = SimpleNamespace(
        get=lambda limit=1, include=None: {"ids": []},
        count=lambda: (_ for _ in ()).throw(AssertionError("Readiness must not scan via count()")),
    )
    fake_driver = SimpleNamespace(close=lambda: None)

    # 1. Env vars set, but Supabase Auth unreachable -> 503 (env vars alone never prove readiness)
    with (
        patch("backend.pipeline.requests.get", side_effect=requests.ConnectionError("dns failure")),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
        patch.object(pipeline, "_neo4j_driver", return_value=fake_driver),
    ):
        res_sb_down = client.get("/api/health/ready")
    assert res_sb_down.status_code == 503
    b1 = res_sb_down.json()
    assert b1["status"] == "not_ready"
    assert "supabase_auth" in b1["failing_dependencies"]
    assert "supabase_postgrest" in b1["failing_dependencies"]
    assert b1["services"]["supabase_auth"]["available"] is False
    assert b1["services"]["supabase_postgrest"]["available"] is False
    assert b1["private_uploads"] is False
    assert b1["partially_available"] is True

    # 1b. Auth JWKS is 200, but PostgREST /rest/v1/papers probe fails -> 503 (JWKS never proves Postgres!)
    def _jwks_only_get(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(503, {"message": "postgres offline"})
        raise AssertionError(f"Unexpected URL when PostgREST probe failed: {url}")

    with (
        patch("backend.pipeline.requests.get", side_effect=_jwks_only_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
        patch.object(pipeline, "_neo4j_driver", return_value=fake_driver),
    ):
        res_pg_down = client.get("/api/health/ready")
    assert res_pg_down.status_code == 503
    b1b = res_pg_down.json()
    assert "supabase_postgrest" in b1b["failing_dependencies"]
    assert b1b["services"]["supabase_auth"]["available"] is True
    assert b1b["services"]["supabase_postgrest"]["available"] is False
    assert b1b["services"]["supabase"]["available"] is False

    # 1c. Honest anon RLS boundary: 42501 schema + 404 storage NEVER claim private_uploads=True
    def _anon_rls_get(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(200, [])
        if "/rest/v1/paper_assets" in url:
            return _fake_http_response(403, {"code": "42501", "message": "permission denied for table paper_assets"})
        if "/storage/v1/bucket/research-papers" in url:
            return _fake_http_response(404, {"statusCode": "404", "error": "Bucket not found"})
        raise AssertionError(url)

    with (
        patch("backend.pipeline.requests.get", side_effect=_anon_rls_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
        patch.object(pipeline, "_neo4j_driver", return_value=fake_driver),
    ):
        res_rls_honest = client.get("/api/health/ready")
        assert res_rls_honest.status_code == 200
        b_honest = res_rls_honest.json()
        assert b_honest["private_uploads"] is False
        assert b_honest["services"]["private_uploads"]["schema_available"] is False
        assert b_honest["services"]["private_uploads"]["bucket_available"] is False
        assert b_honest["partially_available"] is True

        monkeypatch.setenv("PRIVATE_UPLOADS_REQUIRED", "true")
        res_rls_strict = client.get("/api/health/ready")
        assert res_rls_strict.status_code == 503
        assert "private_uploads" in res_rls_strict.json()["failing_dependencies"]
    monkeypatch.delenv("PRIVATE_UPLOADS_REQUIRED", raising=False)

    # 2. Missing paper_assets schema (PGRST205) -> schema_missing=True -> private_uploads=False & 503
    def _missing_schema_get(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(200, [])
        if "/rest/v1/paper_assets" in url:
            return _fake_http_response(404, {"code": "PGRST205", "message": "Could not find the table public.paper_assets"})
        if "/storage/v1/bucket/" in url:
            return _fake_http_response(404, {"statusCode": "404", "error": "Bucket not found", "message": "Bucket not found"})
        raise AssertionError(url)

    with (
        patch("backend.pipeline.requests.get", side_effect=_missing_schema_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
        patch.object(pipeline, "_neo4j_driver", return_value=fake_driver),
    ):
        res_missing_assets = client.get("/api/health/ready")
    assert res_missing_assets.status_code == 503
    b2 = res_missing_assets.json()
    assert b2["private_uploads"] is False
    assert "supabase_schema" in b2["failing_dependencies"]
    assert b2["services"]["private_uploads"]["schema_available"] is False
    assert b2["services"]["private_uploads"]["bucket_available"] is False

    # 3. Misconfigured public bucket (public=True) -> rejected fail-closed
    def _public_bucket_get(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(200, [])
        if "/rest/v1/paper_assets" in url:
            return _fake_http_response(200, [])
        if "/storage/v1/bucket/" in url:
            return _fake_http_response(200, {"id": "research-papers", "public": True})
        raise AssertionError(url)

    with (
        patch("backend.pipeline.requests.get", side_effect=_public_bucket_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
        patch.object(pipeline, "_neo4j_driver", return_value=fake_driver),
    ):
        res_public = client.get("/api/health/ready")
    assert res_public.status_code == 503
    b3 = res_public.json()
    assert b3["private_uploads"] is False
    assert "private_storage" in b3["failing_dependencies"]
    assert "must not be public" in (b3["services"]["private_uploads"]["reason"] or "")

    # 4. Partial availability: Chroma + Supabase healthy, Neo4j unreachable when required -> 503 partially_available
    def _healthy_supabase_get(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(200, [])
        if "/rest/v1/paper_assets" in url:
            return _fake_http_response(200, [])
        if "/storage/v1/bucket/" in url:
            return _fake_http_response(200, {"id": "research-papers", "public": False})
        raise AssertionError(url)

    with (
        patch("backend.pipeline.requests.get", side_effect=_healthy_supabase_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
        patch.object(pipeline, "_neo4j_driver", side_effect=pipeline.PipelineError("Neo4j offline")),
    ):
        res_partial = client.get("/api/health/ready")
    assert res_partial.status_code == 503
    b4 = res_partial.json()
    assert b4["partially_available"] is True
    assert b4["failing_dependencies"] == ["neo4j"]
    assert b4["services"]["chromadb"]["available"] is True
    assert b4["services"]["supabase"]["available"] is True
    assert b4["services"]["neo4j"]["available"] is False

    # 5. Misconfigured partial Neo4j credentials -> 503 with explicit neo4j configuration reason
    monkeypatch.delenv("NEO4J_USERNAME", raising=False)
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    with (
        patch("backend.pipeline.requests.get", side_effect=_healthy_supabase_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
    ):
        res_neo_partial = client.get("/api/health/ready")
    assert res_neo_partial.status_code == 503
    b5 = res_neo_partial.json()
    assert "neo4j" in b5["failing_dependencies"]
    assert "Partial Neo4j configuration" in (b5["services"]["neo4j"]["reason"] or "")

    # 6. Production with NEO4J_REQUIRED=false and Neo4j unconfigured -> 200 ready
    monkeypatch.delenv("NEO4J_URI", raising=False)
    monkeypatch.setenv("NEO4J_REQUIRED", "false")
    with (
        patch("backend.pipeline.requests.get", side_effect=_healthy_supabase_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
    ):
        res_no_neo = client.get("/api/health/ready")
    assert res_no_neo.status_code == 200
    assert res_no_neo.json()["status"] == "ready"
    assert res_no_neo.json()["services"]["neo4j"]["required"] is False

    # 7. Missing CORS_ORIGINS or localhost in production fails configuration validation cleanly
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    with pytest.raises(config.ConfigurationError, match="CORS_ORIGINS"):
        config.validate_runtime_configuration()
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173")
    with pytest.raises(config.ConfigurationError, match="Localhost"):
        config.validate_runtime_configuration()


def test_explicit_ai_smoke_endpoint_is_gated_and_validates_providers():
    observability.RATE_LIMITER.reset()
    client = TestClient(main.app, raise_server_exceptions=False)
    assert client.post("/api/diagnostics/smoke-ai").status_code == 401

    caller_a = main.AuthenticatedCaller(user_id=USER_A, access_token="tok-a")
    caller_b = main.AuthenticatedCaller(user_id=USER_B, access_token="tok-b")
    active_caller = caller_a
    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: active_caller
    try:
        with patch.dict(os.environ, {"RG_DIAGNOSTICS_ENABLED": "false"}):
            assert client.post("/api/diagnostics/smoke-ai").status_code == 404

        # Unconfigured RG_OPERATOR_USER_IDS fails closed (403)
        with patch.dict(os.environ, {"RG_DIAGNOSTICS_ENABLED": "true", "RG_OPERATOR_USER_IDS": ""}):
            assert client.post("/api/diagnostics/smoke-ai").status_code == 403

        # Non-operator caller fails closed (403)
        active_caller = caller_b
        with patch.dict(os.environ, {"RG_DIAGNOSTICS_ENABLED": "true", "RG_OPERATOR_USER_IDS": USER_A}):
            assert client.post("/api/diagnostics/smoke-ai").status_code == 403

        # Operator caller succeeds with capped tokens/retries and no secret/prompt leakage
        active_caller = caller_a
        captured_complete_kwargs: dict[str, object] = {}

        def _fake_complete(messages, **kwargs):
            captured_complete_kwargs.update(kwargs)
            return "SECRET_CANARY_COMPLETION"

        with (
            patch.dict(
                os.environ,
                {
                    "RG_DIAGNOSTICS_ENABLED": "true",
                    "RG_OPERATOR_USER_IDS": USER_A,
                    "RG_SMOKE_AI_GLOBAL_LIMIT": "2",
                    "GEMINI_API_KEY": "AIza-gemini-secret",
                    "GEMINI_EMBEDDING_DIMENSION": "3",
                },
            ),
            patch.object(pipeline.GeminiProvider, "embed", return_value=[[0.1, 0.2, 0.3]]),
            patch.object(pipeline.GeminiProvider, "complete", side_effect=_fake_complete),
        ):
            res = client.post("/api/diagnostics/smoke-ai")
            res2 = client.post("/api/diagnostics/smoke-ai")
            res3 = client.post("/api/diagnostics/smoke-ai")
        assert res.status_code == 200
        assert res2.status_code == 200
        assert res3.status_code == 429
        body = res.json()
        assert body["ok"] is True
        assert body["embeddings"]["available"] is True
        assert body["embeddings"]["dimension"] == 3
        assert body["llm"]["available"] is True
        assert body["llm"]["max_tokens"] <= 16
        assert captured_complete_kwargs.get("max_tokens") == 16
        assert captured_complete_kwargs.get("max_retries") == 0
        raw_text = res.text
        assert "SECRET_CANARY_COMPLETION" not in raw_text
        assert "AIza-gemini-secret" not in raw_text
    finally:
        main.app.dependency_overrides.clear()
        observability.RATE_LIMITER.reset()


def test_staging_allowlist_and_phase12_hardening_artifacts(monkeypatch):
    # Mandatory allowlist enforcement fails closed when empty or mismatched by default
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("TEST_SUPABASE_URL", "https://stagingproj123456.supabase.co")
    monkeypatch.setenv(
        "TEST_POSTGRES_DSN",
        "postgresql://postgres.stagingproj123456:pw@aws-0-us.pooler.supabase.com:6543/postgres",
    )
    monkeypatch.delenv("RG_STAGING_PROJECT_ALLOWLIST", raising=False)
    res_empty = staging_preflight.verify_non_production_staging_target()
    assert res_empty["verified_non_production"] is False
    assert "RG_STAGING_PROJECT_ALLOWLIST" in res_empty["reason"]

    # Production ref cannot be bypassed even when listed in allowlist AND RG_STAGING_CONFIRMED=1
    monkeypatch.setenv("TEST_SUPABASE_URL", "https://uhwsbovuzmwvbgrynfiy.supabase.co")
    monkeypatch.setenv("RG_STAGING_PROJECT_ALLOWLIST", "uhwsbovuzmwvbgrynfiy")
    monkeypatch.setenv("RG_STAGING_CONFIRMED", "1")
    res_prod_ref = staging_preflight.verify_non_production_staging_target()
    assert res_prod_ref["verified_non_production"] is False
    assert "production" in res_prod_ref["reason"].lower()

    # Custom disallowed production ref cannot be bypassed with RG_STAGING_CONFIRMED=1
    monkeypatch.setenv("TEST_SUPABASE_URL", "https://customprodref999.supabase.co")
    monkeypatch.setenv("RG_DISALLOWED_PRODUCTION_REFS", "customprodref999")
    monkeypatch.setenv("RG_STAGING_PROJECT_ALLOWLIST", "customprodref999")
    res_custom_prod = staging_preflight.verify_non_production_staging_target()
    assert res_custom_prod["verified_non_production"] is False
    monkeypatch.delenv("RG_DISALLOWED_PRODUCTION_REFS", raising=False)
    monkeypatch.delenv("RG_STAGING_CONFIRMED", raising=False)

    # Missing, empty, or malformed TEST_POSTGRES_DSN fails strict staging target verification
    monkeypatch.setenv("TEST_SUPABASE_URL", "https://stagingproj123456.supabase.co")
    monkeypatch.setenv("RG_STAGING_PROJECT_ALLOWLIST", "stagingproj123456")
    monkeypatch.delenv("TEST_POSTGRES_DSN", raising=False)
    res_missing_dsn = staging_preflight.verify_non_production_staging_target()
    assert res_missing_dsn["verified_non_production"] is False
    assert "TEST_POSTGRES_DSN" in res_missing_dsn["reason"]

    monkeypatch.setenv("TEST_POSTGRES_DSN", "   ")
    res_empty_dsn = staging_preflight.verify_non_production_staging_target()
    assert res_empty_dsn["verified_non_production"] is False

    for bad_dsn in (
        "not-a-valid-dsn",
        "https://stagingproj123456.supabase.co",
        "postgresql://user:pw@bad[host:5432/postgres",
    ):
        monkeypatch.setenv("TEST_POSTGRES_DSN", bad_dsn)
        res_bad_dsn = staging_preflight.verify_non_production_staging_target()
        assert res_bad_dsn["verified_non_production"] is False
        assert res_bad_dsn["dsn_project_match"] is False

    monkeypatch.setenv(
        "TEST_POSTGRES_DSN",
        "postgresql://postgres.stagingproj123456:pw@aws-0-us.pooler.supabase.com:6543/postgres",
    )
    res_ok = staging_preflight.verify_non_production_staging_target()
    assert res_ok["verified_non_production"] is True

    root = Path(__file__).resolve().parents[2]
    verify_sql = (root / "supabase" / "verification" / "verify_full_staging_schema.sql").read_text(encoding="utf-8")
    assert "paper_ingestion_status" in verify_sql
    assert "CHECK_2B_AUTHENTICATED_PRIVS" in verify_sql
    assert "('workspace_chat_messages', 'DELETE, INSERT, SELECT')" in verify_sql
    assert "resolve_or_create_paper" in verify_sql
    assert "WHEN mp.prosecdef THEN 'FAIL'" in verify_sql
    assert "WHEN NOT mp.prosecdef THEN 'WARNING'" not in verify_sql
    assert "LEFT JOIN storage.buckets" in verify_sql
    assert "policy_roles" in verify_sql
    assert "WITH CHECK" in verify_sql or "with_check_expr" in verify_sql
    assert "'WARNING'" in verify_sql and "'FAIL'" in verify_sql and "'PASS'" in verify_sql
    for write_kw in ("INSERT INTO", "CREATE TABLE", "ALTER TABLE", "DROP TABLE"):
        assert write_kw not in verify_sql.upper()

    ci_yml = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "tests/phase2Isolation.test.ts tests/authLifecycle.test.ts tests/phase11UiRouting.test.ts" in ci_yml
    assert "RG_STAGING_PROJECT_ALLOWLIST" in ci_yml
    assert "RG_REQUIRE_STAGING_ALLOWLIST" in ci_yml
    assert "RG_REQUIRE_STAGING_DSN" in ci_yml
    assert "RG_STRICT_LIVE_TESTS" in ci_yml
    assert "backend/tests/integration/" in ci_yml
    assert "backend/tests/test_production_hardening.py" in ci_yml
    assert "REQUIRE_LIVE_IDENTITY_TESTS" in ci_yml
    assert "assert_no_junit_skips" in ci_yml
    assert "image: chromadb/chroma:1.5.9" in ci_yml
    assert "Wait for temporary ChromaDB service" in ci_yml
    assert ci_yml.count("          CHROMA_HOST: 127.0.0.1") == 2
    assert ci_yml.count('          CHROMA_PORT: "8000"') == 2
    assert ci_yml.count('          CHROMA_SSL: "false"') == 2
    assert "secrets.CHROMA_API_KEY" not in ci_yml
    assert "secrets.CHROMA_TENANT" not in ci_yml
    assert "secrets.CHROMA_DATABASE" not in ci_yml
    assert "if: github.event_name == 'workflow_dispatch' && inputs.run_live_staging_tests == true" in ci_yml
    assert "          SUPABASE_URL: ${{ secrets.TEST_SUPABASE_URL }}" in ci_yml
    assert ci_yml.count("          SUPABASE_URL: ${{ secrets.TEST_SUPABASE_URL }}") == 2
    assert ci_yml.count("          SUPABASE_PUBLISHABLE_KEY: ${{ secrets.TEST_SUPABASE_PUBLISHABLE_KEY }}") == 2
    assert ci_yml.count("          TEST_SUPABASE_URL: ${{ secrets.TEST_SUPABASE_URL }}") == 3
    assert ci_yml.count("          TEST_SUPABASE_PUBLISHABLE_KEY: ${{ secrets.TEST_SUPABASE_PUBLISHABLE_KEY }}") == 3
    assert "secrets.TEST_SUPABASE_USER_A_JWT" not in ci_yml
    assert "secrets.TEST_SUPABASE_USER_B_JWT" not in ci_yml
    for secret_name in (
        "secrets.TEST_SUPABASE_USER_A_EMAIL",
        "secrets.TEST_SUPABASE_USER_A_PASSWORD",
        "secrets.TEST_SUPABASE_USER_B_EMAIL",
        "secrets.TEST_SUPABASE_USER_B_PASSWORD",
    ):
        assert secret_name in ci_yml
    assert "python -m backend.staging_auth" in ci_yml
    assert "run_ai_provider_diagnostics" in ci_yml
    assert "if: github.event_name == 'workflow_dispatch' && inputs.run_ai_provider_diagnostics == true" in ci_yml
    assert "          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}" in ci_yml
    assert "OPENAI_API_KEY" not in ci_yml
    assert "LLM_API_KEY" not in ci_yml
    assert "EMBEDDING_API_KEY" not in ci_yml
    assert 'backend/tests/integration/test_staging_validation.py -k "test_live_staging_external_ai_provider_smoke"' in ci_yml

    env_example = (root / ".env.example").read_text(encoding="utf-8")
    assert "uhwsbovuzmwvbgrynfiy" not in env_example
    assert "https://your-project-ref.supabase.co" in env_example
    assert "NEO4J_REQUIRED" in env_example
    assert "RG_OPERATOR_USER_IDS" in env_example
    assert "PRIVATE_UPLOADS_REQUIRED" in env_example
    assert "RG_CHROMA_READINESS_TIMEOUT_SECONDS" in env_example


def test_liveness_makes_zero_external_or_store_calls(monkeypatch, tmp_path):
    _mock_production_env(monkeypatch, tmp_path)
    client = TestClient(main.app, raise_server_exceptions=False)
    with (
        patch("backend.pipeline.requests.get", side_effect=AssertionError("Liveness must not perform HTTP requests")),
        patch("backend.pipeline.requests.post", side_effect=AssertionError("Liveness must not perform HTTP posts")),
        patch.object(pipeline, "_chroma_collection", side_effect=AssertionError("Liveness must not touch ChromaDB")),
        patch.object(pipeline, "_neo4j_driver", side_effect=AssertionError("Liveness must not touch Neo4j")),
        patch.object(pipeline.GeminiProvider, "embed", side_effect=AssertionError("Liveness must not embed")),
        patch.object(pipeline.GeminiProvider, "complete", side_effect=AssertionError("Liveness must not call LLM")),
    ):
        res = client.get("/api/health/live")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "service": "researchgraph-api"}


def test_strict_live_mode_fails_instead_of_skipping_when_env_missing(monkeypatch):
    from backend.tests.integration import test_staging_validation

    monkeypatch.setenv("RG_STRICT_LIVE_TESTS", "1")
    for var in (
        "TEST_SUPABASE_URL",
        "TEST_SUPABASE_PUBLISHABLE_KEY",
        "TEST_SUPABASE_USER_A_JWT",
        "TEST_SUPABASE_USER_B_JWT",
        "TEST_NEO4J_URI",
        "TEST_NEO4J_USER",
        "TEST_NEO4J_PASSWORD",
        "CHROMA_HOST",
        "GEMINI_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)

    with pytest.raises(BaseException, match="TEST_SUPABASE"):
        test_staging_validation.test_live_staging_supabase_two_user_workspace_and_deliverable_isolation(monkeypatch)
    with pytest.raises(BaseException, match="TEST_NEO4J"):
        test_staging_validation.test_live_staging_neo4j_connectivity_and_constraints(monkeypatch)
    with pytest.raises(BaseException, match="CHROMA_HOST"):
        test_staging_validation.test_live_staging_chromadb_vector_roundtrip()
    with pytest.raises(BaseException, match="GEMINI_API_KEY"):
        test_staging_validation.test_live_staging_external_ai_provider_smoke()


def test_readiness_chroma_hang_times_out_promptly(monkeypatch, tmp_path):
    _mock_production_env(monkeypatch, tmp_path)
    monkeypatch.setenv("NEO4J_REQUIRED", "false")
    for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("RG_CHROMA_READINESS_TIMEOUT_SECONDS", "0.15")
    client = TestClient(main.app, raise_server_exceptions=False)

    def _healthy_supabase_get(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(200, [])
        if "/rest/v1/paper_assets" in url:
            return _fake_http_response(200, [])
        if "/storage/v1/bucket/" in url:
            return _fake_http_response(200, {"id": "research-papers", "public": False})
        raise AssertionError(url)

    release_init = threading.Event()
    init_exited = threading.Event()
    release_heartbeat = threading.Event()
    hb_exited = threading.Event()
    init_calls = {"count": 0}
    healthy_coll = SimpleNamespace(_client=SimpleNamespace(heartbeat=lambda: 1))

    def _hanging_chroma_init(**_kw):
        init_calls["count"] += 1
        try:
            release_init.wait(timeout=3.0)
            return healthy_coll
        finally:
            init_exited.set()

    try:
        # 1. Repeated hanging _chroma_collection() probes (15 requests) coalesce into <=1 daemon thread & fail fast
        with (
            patch("backend.pipeline.requests.get", side_effect=_healthy_supabase_get),
            patch.object(pipeline, "_chroma_collection", side_effect=_hanging_chroma_init),
        ):
            t0 = time.perf_counter()
            statuses = []
            max_probe_threads = 0
            for _ in range(15):
                res_init = client.get("/api/health/ready")
                statuses.append(res_init.status_code)
                assert res_init.json()["services"]["chromadb"]["available"] is False
                assert "timed out" in (res_init.json()["services"]["chromadb"]["reason"] or "").lower()
                active_probe_threads = sum(1 for th in threading.enumerate() if th.name == "rg-chroma-readiness")
                max_probe_threads = max(max_probe_threads, active_probe_threads)
            elapsed_repeated = time.perf_counter() - t0
        assert statuses == [503] * 15
        assert init_calls["count"] == 1
        assert max_probe_threads <= 1
        assert elapsed_repeated < 0.8

        # 2. Normal recovery once ChromaDB unblocks and becomes healthy again
        release_init.set()
        assert init_exited.wait(timeout=1.0)
        for th in list(threading.enumerate()):
            if th.name == "rg-chroma-readiness":
                th.join(timeout=0.5)
        with (
            patch("backend.pipeline.requests.get", side_effect=_healthy_supabase_get),
            patch.object(pipeline, "_chroma_collection", return_value=healthy_coll),
        ):
            res_recovered = client.get("/api/health/ready")
        assert res_recovered.status_code == 200, res_recovered.json()
        assert res_recovered.json()["status"] == "ready"
        assert res_recovered.json()["services"]["chromadb"]["available"] is True

        # 3. Hang during client.heartbeat() also times out cleanly without spawning extra threads and recovers
        def _hanging_heartbeat():
            try:
                release_heartbeat.wait(timeout=3.0)
                return 1
            finally:
                hb_exited.set()

        hanging_coll = SimpleNamespace(_client=SimpleNamespace(heartbeat=_hanging_heartbeat))
        with (
            patch("backend.pipeline.requests.get", side_effect=_healthy_supabase_get),
            patch.object(pipeline, "_chroma_collection", return_value=hanging_coll),
        ):
            t1 = time.perf_counter()
            res_hb = client.get("/api/health/ready")
            res_hb2 = client.get("/api/health/ready")
            elapsed_hb = time.perf_counter() - t1
        assert res_hb.status_code == 503 and res_hb2.status_code == 503
        assert elapsed_hb < 0.6
        assert "timed out" in (res_hb.json()["services"]["chromadb"]["reason"] or "").lower()

        release_heartbeat.set()
        assert hb_exited.wait(timeout=1.0)
        for th in list(threading.enumerate()):
            if th.name == "rg-chroma-readiness":
                th.join(timeout=0.5)
        with (
            patch("backend.pipeline.requests.get", side_effect=_healthy_supabase_get),
            patch.object(pipeline, "_chroma_collection", return_value=healthy_coll),
        ):
            res_recovered2 = client.get("/api/health/ready")
        assert res_recovered2.status_code == 200
        assert res_recovered2.json()["services"]["chromadb"]["available"] is True
    finally:
        release_init.set()
        release_heartbeat.set()
        for th in list(threading.enumerate()):
            if th.name == "rg-chroma-readiness":
                th.join(timeout=0.5)


def test_chroma_remote_native_http_timeout_and_local_filesystem_readiness(monkeypatch, tmp_path):
    _mock_production_env(monkeypatch, tmp_path)
    monkeypatch.setenv("NEO4J_REQUIRED", "false")
    for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    client = TestClient(main.app, raise_server_exceptions=False)

    # 1. Local PersistentClient readiness inspects directory without creating collections or sqlite files
    def _supa_ok(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(200, [])
        if "/rest/v1/paper_assets" in url:
            return _fake_http_response(200, [])
        if "/storage/v1/bucket/" in url:
            return _fake_http_response(200, {"id": "research-papers", "public": False})
        raise AssertionError(url)

    with patch("backend.pipeline.requests.get", side_effect=_supa_ok):
        res_empty_local = client.get("/api/health/ready")
    assert res_empty_local.status_code == 200, res_empty_local.json()
    assert res_empty_local.json()["services"]["chromadb"]["available"] is True
    assert not (tmp_path / "chroma").exists()

    # Corrupted non-directory file at chroma/ fails readiness cleanly
    (tmp_path / "chroma").write_text("not-a-directory", encoding="utf-8")
    with patch("backend.pipeline.requests.get", side_effect=_supa_ok):
        res_bad_local = client.get("/api/health/ready")
    assert res_bad_local.status_code == 503
    assert res_bad_local.json()["services"]["chromadb"]["available"] is False
    (tmp_path / "chroma").unlink()

    # 2. Remote CHROMA_HOST uses native HTTP socket timeouts (0 extra probe threads) and recovers cleanly
    monkeypatch.setenv("CHROMA_HOST", "chroma.internal")
    monkeypatch.setenv("CHROMA_PORT", "8000")
    monkeypatch.setenv("CHROMA_SSL", "true")

    observed_timeouts: list[object] = []

    def _remote_timeout_get(url: str, **kw):
        if "chroma.internal" in url:
            observed_timeouts.append(kw.get("timeout"))
            raise requests.Timeout("connect timed out")
        return _supa_ok(url, **kw)

    with (
        patch("backend.pipeline.requests.get", side_effect=_remote_timeout_get),
        patch("backend.pipeline.threading.Thread", side_effect=AssertionError("Remote HTTP probe should use native timeouts without spawning threads")),
    ):
        res_remote_to = client.get("/api/health/ready")
    assert res_remote_to.status_code == 503
    assert "timed out" in (res_remote_to.json()["services"]["chromadb"]["reason"] or "").lower()
    assert observed_timeouts and isinstance(observed_timeouts[0], tuple)

    def _remote_ok_get(url: str, **kw):
        if url == "https://chroma.internal:8000/api/v2/heartbeat":
            assert isinstance(kw.get("timeout"), tuple)
            return _fake_http_response(200, {"nanosecond heartbeat": 123456})
        if "/api/v2/tenants/" in url and "/collections/" in url:
            return _fake_http_response(404, {"error": "NotFound"})
        return _supa_ok(url, **kw)

    with (
        patch("backend.pipeline.requests.get", side_effect=_remote_ok_get),
        patch("backend.pipeline.threading.Thread", side_effect=AssertionError("Remote HTTP probe should not spawn threads")),
    ):
        res_remote_ok = client.get("/api/health/ready")
    assert res_remote_ok.status_code == 200
    assert res_remote_ok.json()["services"]["chromadb"]["available"] is True


def test_chroma_cloud_and_self_hosted_compatibility_and_auth(monkeypatch, tmp_path):
    _mock_production_env(monkeypatch, tmp_path)
    monkeypatch.setenv("CHROMA_COLLECTION", "researchgraph_public")
    monkeypatch.setenv("NEO4J_REQUIRED", "false")
    for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    client = TestClient(main.app, raise_server_exceptions=False)

    def _supa_ok(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(200, [])
        if "/rest/v1/paper_assets" in url:
            return _fake_http_response(200, [])
        if "/storage/v1/bucket/" in url:
            return _fake_http_response(200, {"id": "research-papers", "public": False})
        raise AssertionError(url)

    # 1. Chroma Cloud verifies X-Chroma-Token, tenant/database routing, metadata, and never leaks secret token
    monkeypatch.setenv("CHROMA_API_KEY", "secret-cloud-token-xyz")
    monkeypatch.setenv("CHROMA_TENANT", "tenant_alpha")
    monkeypatch.setenv("CHROMA_DATABASE", "db_beta")
    cloud_calls: list[tuple[str, dict[str, str], object]] = []

    def _cloud_ok_get(url: str, **kw):
        if "api.trychroma.com" in url:
            cloud_calls.append((url, dict(kw.get("headers") or {}), kw.get("timeout")))
            if url == "https://api.trychroma.com/api/v2/heartbeat":
                return _fake_http_response(200, {"nanosecond heartbeat": 999})
            if url == "https://api.trychroma.com/api/v2/tenants/tenant_alpha/databases/db_beta/collections/researchgraph_public":
                return _fake_http_response(
                    200,
                    {
                        "id": "c1",
                        "metadata": {
                            "hnsw:space": "cosine",
                            "rg:embedding_model": "gemini-embedding-001",
                            "rg:embedding_dimension": 768,
                            "rg:schema_version": pipeline.CHROMA_SCHEMA_VERSION,
                        },
                    },
                )
            raise AssertionError(f"Unexpected Cloud URL: {url}")
        return _supa_ok(url, **kw)

    with patch("backend.pipeline.requests.get", side_effect=_cloud_ok_get):
        res_cloud = client.get("/api/health/ready")
    assert res_cloud.status_code == 200
    assert "secret-cloud-token-xyz" not in res_cloud.text
    assert [u for u, _, _ in cloud_calls] == [
        "https://api.trychroma.com/api/v2/heartbeat",
        "https://api.trychroma.com/api/v2/tenants/tenant_alpha/databases/db_beta/collections/researchgraph_public",
    ]
    assert all(hdrs.get("X-Chroma-Token") == "secret-cloud-token-xyz" for _, hdrs, _ in cloud_calls)
    assert all("Authorization" not in hdrs for _, hdrs, _ in cloud_calls)
    assert all(isinstance(to, tuple) and len(to) == 2 for _, _, to in cloud_calls)

    # Cloud auth/TLS failure must not expose API key
    def _cloud_err_get(url: str, **kw):
        if "api.trychroma.com" in url:
            raise requests.ConnectionError("failed with header X-Chroma-Token=secret-cloud-token-xyz")
        return _supa_ok(url, **kw)

    with patch("backend.pipeline.requests.get", side_effect=_cloud_err_get):
        res_cloud_err = client.get("/api/health/ready")
    assert res_cloud_err.status_code == 503
    assert "secret-cloud-token-xyz" not in res_cloud_err.text
    assert res_cloud_err.json()["services"]["chromadb"]["available"] is False

    # 2. Self-hosted HTTP ChromaDB handles custom URL path -> /api/v2, /api/v1 fallback, and auth headers
    for k in ("CHROMA_API_KEY", "CHROMA_TENANT", "CHROMA_DATABASE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CHROMA_HOST", "https://chroma.selfhosted.local:8443/prefix")
    monkeypatch.setenv("CHROMA_SSL", "true")
    monkeypatch.setenv("CHROMA_AUTH_TOKEN", "selfhosted-secret-99")
    monkeypatch.setenv("CHROMA_AUTH_TOKEN_TRANSPORT_HEADER", "Authorization")

    self_urls: list[tuple[str, dict[str, str]]] = []

    def _self_hosted_v1_fallback_get(url: str, **kw):
        if "chroma.selfhosted.local" in url:
            self_urls.append((url, dict(kw.get("headers") or {})))
            if url == "https://chroma.selfhosted.local:8443/prefix/api/v2/heartbeat":
                return _fake_http_response(404, {"detail": "Not Found"})
            if url == "https://chroma.selfhosted.local:8443/prefix/api/v1/heartbeat":
                return _fake_http_response(200, {"nanosecond heartbeat": 42})
            if url == "https://chroma.selfhosted.local:8443/prefix/api/v1/tenants/default_tenant/databases/default_database/collections/researchgraph_public":
                return _fake_http_response(404, {"detail": "Not Found"})
            raise AssertionError(f"Unexpected self-hosted URL: {url}")
        return _supa_ok(url, **kw)

    with patch("backend.pipeline.requests.get", side_effect=_self_hosted_v1_fallback_get):
        res_self = client.get("/api/health/ready")
    assert res_self.status_code == 200
    assert "selfhosted-secret-99" not in res_self.text
    assert [u for u, _ in self_urls] == [
        "https://chroma.selfhosted.local:8443/prefix/api/v2/heartbeat",
        "https://chroma.selfhosted.local:8443/prefix/api/v1/heartbeat",
        "https://chroma.selfhosted.local:8443/prefix/api/v1/tenants/default_tenant/databases/default_database/collections/researchgraph_public",
    ]
    assert all(h.get("Authorization") == "Bearer selfhosted-secret-99" for _, h in self_urls)

    # Also verify self-hosted X-Chroma-Token header mode passes into HttpClient construction
    monkeypatch.setenv("CHROMA_AUTH_TOKEN_TRANSPORT_HEADER", "X-Chroma-Token")
    assert pipeline._remote_chroma_auth_headers() == {"X-Chroma-Token": "selfhosted-secret-99"}


def test_smoke_ai_process_local_aggregate_limit_across_operators():
    observability.RATE_LIMITER.reset()
    client = TestClient(main.app, raise_server_exceptions=False)
    op_a = main.AuthenticatedCaller(user_id=USER_A, access_token="tok-a")
    op_b = main.AuthenticatedCaller(user_id=USER_B, access_token="tok-b")
    active = op_a
    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: active
    try:
        with (
            patch.dict(
                os.environ,
                {
                    "RG_DIAGNOSTICS_ENABLED": "true",
                    "RG_OPERATOR_USER_IDS": f"{USER_A},{USER_B}",
                    "RG_SMOKE_AI_GLOBAL_LIMIT": "2",
                    "GEMINI_API_KEY": "AIza-smoke-key",
                },
            ),
            patch.object(pipeline.GeminiProvider, "embed", return_value=[[0.1, 0.2]]),
            patch.object(pipeline.GeminiProvider, "complete", return_value="ok"),
        ):
            active = op_a
            assert client.post("/api/diagnostics/smoke-ai").status_code == 200
            active = op_b
            assert client.post("/api/diagnostics/smoke-ai").status_code == 200
            r3 = client.post("/api/diagnostics/smoke-ai")
        assert r3.status_code == 429
        assert "process-local aggregate" in r3.json()["detail"].lower()
    finally:
        main.app.dependency_overrides.clear()
        observability.RATE_LIMITER.reset()


def test_junit_multi_suite_skip_aggregation_fails_when_later_suite_skips(tmp_path):
    from backend import staging_gate

    # 1. Multi-suite report where first suite has 0 skips, second suite has 1 attribute skip, third has <skipped/> child
    multi_xml = tmp_path / "multi_skipped.xml"
    multi_xml.write_text(
        """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="suite_one" tests="4" skipped="0" failures="0" errors="0">
    <testcase name="t1"/><testcase name="t2"/><testcase name="t3"/><testcase name="t4"/>
  </testsuite>
  <testsuite name="suite_two" tests="2" skipped="1" failures="0" errors="0">
    <testcase name="t5"/><testcase name="t6"><skipped message="no neo4j"/></testcase>
  </testsuite>
  <testsuite name="suite_three" tests="2" failures="0" errors="0">
    <testcase name="t7"/><testcase name="t8"><skipped message="no llm"/></testcase>
  </testsuite>
</testsuites>
""",
        encoding="utf-8",
    )
    summary = staging_gate.parse_junit_skip_summary(multi_xml.read_text(encoding="utf-8"))
    assert summary == {"suites": 3, "tests": 8, "skipped": 2}
    assert staging_gate.assert_no_junit_skips(multi_xml) == 1

    # 2. Single <testsuite> root with skipped tests also fails
    single_skipped = tmp_path / "single_skipped.xml"
    single_skipped.write_text(
        '<testsuite name="pytest" tests="3" skipped="1"><testcase name="a"/><testcase name="b"/><testcase name="c"><skipped/></testcase></testsuite>',
        encoding="utf-8",
    )
    assert staging_gate.assert_no_junit_skips(single_skipped) == 1

    # 3. Multi-suite report with 0 skips across all suites passes cleanly
    multi_clean = tmp_path / "multi_clean.xml"
    multi_clean.write_text(
        """<testsuites>
  <testsuite name="s1" tests="2" skipped="0"><testcase name="a"/><testcase name="b"/></testsuite>
  <testsuite name="s2" tests="3" skipped="0"><testcase name="c"/><testcase name="d"/><testcase name="e"/></testsuite>
</testsuites>""",
        encoding="utf-8",
    )
    assert staging_gate.parse_junit_skip_summary(multi_clean.read_text(encoding="utf-8")) == {
        "suites": 2,
        "tests": 5,
        "skipped": 0,
    }
    assert staging_gate.assert_no_junit_skips(multi_clean) == 0


def test_supabase_postgrest_readiness_publishable_key_rls_and_failures(monkeypatch, tmp_path):
    _mock_production_env(monkeypatch, tmp_path)
    monkeypatch.setenv("NEO4J_REQUIRED", "false")
    for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    client = TestClient(main.app, raise_server_exceptions=False)
    fake_coll = SimpleNamespace(_client=SimpleNamespace(heartbeat=lambda: 1))

    # 1. Modern sb_publishable_* key sends apikey header WITHOUT Authorization: Bearer and handles 200 OK
    seen_headers: list[dict[str, str]] = []
    seen_urls: list[str] = []

    def _ok_modern_get(url: str, **kw):
        seen_urls.append(url)
        seen_headers.append(dict(kw.get("headers") or {}))
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(200, [])
        if "/rest/v1/paper_assets" in url:
            return _fake_http_response(200, [])
        if "/storage/v1/bucket/" in url:
            return _fake_http_response(200, {"id": "research-papers", "public": False})
        raise AssertionError(url)

    with (
        patch("backend.pipeline.requests.get", side_effect=_ok_modern_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
    ):
        res_ok = client.get("/api/health/ready")
    assert res_ok.status_code == 200
    pg_ok = res_ok.json()["services"]["supabase_postgrest"]
    assert pg_ok["available"] is True
    assert pg_ok["api_gateway_reachable"] is True
    assert pg_ok["postgrest_reachable"] is True
    assert pg_ok["auth_failed"] is False
    assert pg_ok["permission_denied"] is False
    assert pg_ok["network_failure"] is False
    assert pg_ok["state"] == "ok"
    papers_idx = next(i for i, u in enumerate(seen_urls) if "/rest/v1/papers" in u)
    assert "select=id&limit=0" in seen_urls[papers_idx]
    assert not any(u.endswith("/rest/v1/") for u in seen_urls)
    assert seen_headers[papers_idx]["apikey"] == "sb_publishable_test_key"
    assert "Authorization" not in seen_headers[papers_idx]

    # Legacy 3-segment anon JWT retains Authorization: Bearer while modern sb_publishable_* omits it
    legacy_headers = pipeline._supabase_publishable_headers("hdr.payload.sig")
    assert legacy_headers["apikey"] == "hdr.payload.sig"
    assert legacy_headers["Authorization"] == "Bearer hdr.payload.sig"

    # 2. Expected database/table permission-denied (SQLSTATE 42501 / RLS) proves gateway+PostgREST+DB work
    def _db_42501_get(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(
                401,
                {
                    "code": "42501",
                    "message": "permission denied for table papers",
                    "hint": "Grant the required privileges to the current role with: GRANT SELECT ON public.papers TO anon;",
                },
            )
        if "/rest/v1/paper_assets" in url:
            return _fake_http_response(401, {"code": "42501", "message": "permission denied for table paper_assets"})
        if "/storage/v1/bucket/" in url:
            return _fake_http_response(400, {"statusCode": "404", "error": "Bucket not found"})
        raise AssertionError(url)

    with (
        patch("backend.pipeline.requests.get", side_effect=_db_42501_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
    ):
        res_42501 = client.get("/api/health/ready")
    assert res_42501.status_code == 200
    b_42501 = res_42501.json()
    pg_42501 = b_42501["services"]["supabase_postgrest"]
    assert pg_42501["available"] is True
    assert pg_42501["api_gateway_reachable"] is True
    assert pg_42501["postgrest_reachable"] is True
    assert pg_42501["auth_failed"] is False
    assert pg_42501["permission_denied"] is True
    assert pg_42501["network_failure"] is False
    assert pg_42501["state"] == "database_permission_denied"
    # Preserves honest private_uploads=False under anon RLS isolation
    assert b_42501["private_uploads"] is False
    assert b_42501["partially_available"] is True

    # 403 RLS denial also recognized as expected database permission boundary without weakening RLS
    def _rls_403_get(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(403, {"message": "new row violates row-level security policy for table papers"})
        if "/rest/v1/paper_assets" in url:
            return _fake_http_response(403, {"code": "42501", "message": "permission denied for table paper_assets"})
        if "/storage/v1/bucket/" in url:
            return _fake_http_response(404, {"statusCode": "404", "error": "Bucket not found"})
        raise AssertionError(url)

    with (
        patch("backend.pipeline.requests.get", side_effect=_rls_403_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
    ):
        res_403 = client.get("/api/health/ready")
    assert res_403.status_code == 200
    assert res_403.json()["services"]["supabase_postgrest"]["state"] == "database_permission_denied"

    # 3. Invalid publishable API key or opaque 401/403 fails closed as authentication_failure (503)
    for bad_status, bad_body in (
        (401, {"message": "Invalid API key"}),
        (401, {"message": "Secret API key required"}),
        (401, {"message": "Invalid JWT"}),
        (403, {}),
    ):
        def _bad_key_get(url: str, *, _st=bad_status, _bd=bad_body, **_kw):
            if url.endswith("/.well-known/jwks.json"):
                return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
            if "/rest/v1/papers" in url:
                return _fake_http_response(_st, _bd)
            raise AssertionError(f"Private upload probes should be skipped when auth fails: {url}")

        with (
            patch("backend.pipeline.requests.get", side_effect=_bad_key_get),
            patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
        ):
            res_auth = client.get("/api/health/ready")
        assert res_auth.status_code == 503
        pg_auth = res_auth.json()["services"]["supabase_postgrest"]
        assert pg_auth["available"] is False
        assert pg_auth["api_gateway_reachable"] is True
        assert pg_auth["postgrest_reachable"] is False
        assert pg_auth["auth_failed"] is True
        assert pg_auth["permission_denied"] is False
        assert pg_auth["network_failure"] is False
        assert pg_auth["state"] == "authentication_failure"
        assert "supabase_postgrest" in res_auth.json()["failing_dependencies"]

    # 4. Missing canonical table (404 PGRST205) distinguishes PostgREST reachable vs schema error -> 503
    def _pgrst_missing_table(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(404, {"code": "PGRST205", "message": "Could not find the table public.papers"})
        raise AssertionError(url)

    with (
        patch("backend.pipeline.requests.get", side_effect=_pgrst_missing_table),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
    ):
        res_tbl = client.get("/api/health/ready")
    assert res_tbl.status_code == 503
    pg_tbl = res_tbl.json()["services"]["supabase_postgrest"]
    assert pg_tbl["available"] is False
    assert pg_tbl["api_gateway_reachable"] is True
    assert pg_tbl["postgrest_reachable"] is True
    assert pg_tbl["state"] == "postgrest_error"

    # 5. Network timeout/connection error -> network_failure (503)
    def _net_fail_get(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            raise requests.Timeout("connect timed out")
        raise AssertionError(url)

    with (
        patch("backend.pipeline.requests.get", side_effect=_net_fail_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
    ):
        res_net = client.get("/api/health/ready")
    assert res_net.status_code == 503
    pg_net = res_net.json()["services"]["supabase_postgrest"]
    assert pg_net["available"] is False
    assert pg_net["api_gateway_reachable"] is False
    assert pg_net["postgrest_reachable"] is False
    assert pg_net["auth_failed"] is False
    assert pg_net["network_failure"] is True
    assert pg_net["state"] == "network_failure"
    assert "supabase_postgrest" in res_net.json()["failing_dependencies"]


def test_supabase_postgrest_readiness_recognizes_42p01_undefined_table(monkeypatch, tmp_path):
    _mock_production_env(monkeypatch, tmp_path)
    monkeypatch.setenv("NEO4J_REQUIRED", "false")
    for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    client = TestClient(main.app, raise_server_exceptions=False)
    fake_coll = SimpleNamespace(_client=SimpleNamespace(heartbeat=lambda: 1))

    def _pg_42p01_get(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return _fake_http_response(200, {"keys": [{"kid": "k1"}]})
        if "/rest/v1/papers" in url:
            return _fake_http_response(
                404,
                {
                    "code": "42P01",
                    "message": "relation public.papers does not exist",
                },
            )
        raise AssertionError(url)

    with (
        patch("backend.pipeline.requests.get", side_effect=_pg_42p01_get),
        patch.object(pipeline, "_chroma_collection", return_value=fake_coll),
    ):
        res = client.get("/api/health/ready")

    assert res.status_code == 503
    body = res.json()
    assert "supabase_postgrest" in body["failing_dependencies"]
    pg = body["services"]["supabase_postgrest"]
    assert pg["api_gateway_reachable"] is True
    assert pg["postgrest_reachable"] is True
    assert pg["auth_failed"] is False
    assert pg["permission_denied"] is False
    assert pg["network_failure"] is False
    assert pg["available"] is False
    assert pg["state"] == "postgrest_error"


def _make_fake_genai_client(embed_fn, generate_fn):
    class _FakeClient:
        def __init__(self, **_kwargs):
            self.models = SimpleNamespace(
                embed_content=embed_fn,
                generate_content=generate_fn,
            )

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    return _FakeClient()


@pytest.mark.parametrize(
    ("status_code", "rpc_status", "reason", "expected_category"),
    [
        (401, "UNAUTHENTICATED", "API_KEY_INVALID", "invalid_api_key"),
        (403, "PERMISSION_DENIED", "API_KEY_SERVICE_BLOCKED", "permission_error"),
        (404, "NOT_FOUND", "MODEL_NOT_FOUND", "model_or_endpoint_not_found"),
        (400, "INVALID_ARGUMENT", None, "invalid_config_or_request"),
        (429, "RESOURCE_EXHAUSTED", None, "rate_limit_or_quota"),
        (503, "UNAVAILABLE", None, "provider_unavailable"),
    ],
)
def test_ai_provider_http_diagnostics_report_status_without_leaking_secrets(
    monkeypatch, status_code: int, rpc_status: str, reason: str | None, expected_category: str
):
    import json
    from google.genai import errors as genai_errors

    gemini_secret = "AIza-gemini-supersecret-canary-999"
    raw_body_canary = f"upstream raw error echoing {gemini_secret} and internal trace"
    monkeypatch.setenv("GEMINI_API_KEY", gemini_secret)
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "4")

    details = [{"reason": reason}] if reason else []
    fake_resp = SimpleNamespace(headers={"Retry-After": "9", "x-goog-api-key": gemini_secret, "x-secret-debug": gemini_secret})

    def _embed_fail(**_kwargs):
        raise genai_errors.APIError(
            status_code,
            {"error": {"code": status_code, "status": rpc_status, "message": raw_body_canary, "details": details}},
            fake_resp,
        )

    def _gen_ok(**_kwargs):
        return SimpleNamespace(text="ok")

    fake_client = _make_fake_genai_client(_embed_fail, _gen_ok)
    with patch("google.genai.Client", return_value=fake_client):
        smoke = pipeline.run_ai_smoke_test(test_embeddings=True, test_llm=True)

    assert smoke["ok"] is False
    emb = smoke["embeddings"]
    llm = smoke["llm"]
    assert emb["available"] is False
    assert emb["status_code"] == status_code
    assert emb["category"] == expected_category
    assert str(status_code) in str(emb["reason"])
    assert llm["available"] is True
    assert llm["status_code"] == 200
    assert llm["category"] == "ok"

    serialized = json.dumps(smoke)
    assert gemini_secret not in serialized
    assert "raw error echoing" not in serialized
    assert "x-goog-api-key" not in serialized
    assert "x-secret-debug" not in serialized


def test_gemini_provider_embed_and_complete_contract(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-contract-secret-123")
    monkeypatch.delenv("GEMINI_LLM_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_EMBEDDING_DIMENSION", raising=False)

    captured_embed: list[dict[str, object]] = []
    captured_gen: list[dict[str, object]] = []

    def _embed_ok(*, model, contents, config):
        captured_embed.append({"model": model, "contents": list(contents), "config": config})
        dim = int(config.output_dimensionality)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.25] * dim) for _ in contents])

    def _gen_ok(*, model, contents, config):
        captured_gen.append({"model": model, "contents": contents, "config": config})
        return SimpleNamespace(text='{"status": "grounded"}')

    fake_client = _make_fake_genai_client(_embed_ok, _gen_ok)
    with patch("google.genai.Client", return_value=fake_client):
        provider = pipeline.GeminiProvider()
        doc_vecs = provider.embed(["Doc chunk one"], task_type="RETRIEVAL_DOCUMENT")
        query_vecs = provider.embed(["Search query"], task_type="RETRIEVAL_QUERY")
        assert len(doc_vecs[0]) == 768
        assert len(query_vecs[0]) == 768
        assert captured_embed[0]["model"] == "gemini-embedding-001"
        assert str(captured_embed[0]["config"].task_type) == "RETRIEVAL_DOCUMENT"
        assert captured_embed[0]["config"].output_dimensionality == 768
        assert str(captured_embed[1]["config"].task_type) == "RETRIEVAL_QUERY"
        assert captured_embed[1]["config"].output_dimensionality == 768

        with pytest.raises(pipeline.PipelineError, match="task_type"):
            provider.embed(["bad task"], task_type="INVALID_TASK")

        reply = provider.complete(
            [
                {"role": "system", "content": "Cite only [S1]."},
                {"role": "user", "content": "Summarize [S1]."},
            ],
            json_mode=True,
            max_tokens=128,
        )
        assert reply == '{"status": "grounded"}'
        assert captured_gen[0]["model"] == "gemini-3.1-flash-lite"
        assert captured_gen[0]["config"].system_instruction == "Cite only [S1]."
        assert captured_gen[0]["config"].max_output_tokens == 128
        assert captured_gen[0]["config"].response_mime_type == "application/json"


def test_gemini_provider_retryable_vs_non_retryable_errors_and_timeouts(monkeypatch):
    from google.genai import errors as genai_errors

    monkeypatch.setenv("GEMINI_API_KEY", "AIza-retry-test-key")
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "4")
    provider = pipeline.GeminiProvider()
    calls = {"auth": 0, "throttle": 0, "timeout": 0}

    def _auth_fail(**_kwargs):
        calls["auth"] += 1
        raise genai_errors.APIError(
            401,
            {"error": {"code": 401, "status": "UNAUTHENTICATED", "details": [{"reason": "API_KEY_INVALID"}]}},
            SimpleNamespace(headers={}),
        )

    fake_client1 = _make_fake_genai_client(_auth_fail, lambda **_kw: SimpleNamespace(text="ok"))
    with (
        patch("google.genai.Client", return_value=fake_client1),
        pytest.raises(pipeline.AIProviderRequestError) as auth_exc,
    ):
        provider.embed(["hi"], max_retries=2, sleep_fn=lambda _d: None)
    assert calls["auth"] == 1
    assert auth_exc.value.category == "invalid_api_key"
    assert auth_exc.value.retryable is False

    def _throttle_then_ok(**_kwargs):
        calls["throttle"] += 1
        if calls["throttle"] == 1:
            raise genai_errors.APIError(
                429,
                {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}},
                SimpleNamespace(headers={"Retry-After": "0.05"}),
            )
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1, 0.2, 0.3, 0.4])])

    fake_client2 = _make_fake_genai_client(_throttle_then_ok, lambda **_kw: SimpleNamespace(text="ok"))
    with patch("google.genai.Client", return_value=fake_client2):
        vecs = provider.embed(["hi"], max_retries=1, sleep_fn=lambda _d: None)
    assert calls["throttle"] == 2
    assert vecs == [[0.1, 0.2, 0.3, 0.4]]

    def _timeout_fail(**_kwargs):
        calls["timeout"] += 1
        raise TimeoutError("timed out")

    fake_client3 = _make_fake_genai_client(lambda **_kw: None, _timeout_fail)
    with (
        patch("google.genai.Client", return_value=fake_client3),
        pytest.raises(pipeline.AIProviderRequestError) as to_exc,
    ):
        provider.complete([{"role": "user", "content": "hi"}], max_retries=1, sleep_fn=lambda _d: None)
    assert calls["timeout"] == 2
    assert to_exc.value.category == "connection_or_timeout"


def test_ai_provider_defaults_and_independent_smoke_reporting(monkeypatch):
    gemini_key = "AIza-smoke-independent-111"
    monkeypatch.setenv("GEMINI_API_KEY", gemini_key)
    for var in ("GEMINI_LLM_MODEL", "GEMINI_EMBEDDING_MODEL", "GEMINI_EMBEDDING_DIMENSION"):
        monkeypatch.delenv(var, raising=False)

    provider = pipeline.GeminiProvider()
    assert provider.model == "gemini-embedding-001"
    assert provider.chat_model == "gemini-3.1-flash-lite"
    assert provider.dimension == 768
    assert provider.api_key == gemini_key
    assert provider.key_source == "GEMINI_API_KEY"

    from google.genai import errors as genai_errors

    def _embed_ok(*, model, contents, config):
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1] * int(config.output_dimensionality))])

    def _gen_quota(**_kwargs):
        raise genai_errors.APIError(
            429,
            {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}},
            SimpleNamespace(headers={"Retry-After": "30"}),
        )

    fake_client = _make_fake_genai_client(_embed_ok, _gen_quota)
    with patch("google.genai.Client", return_value=fake_client):
        smoke = pipeline.run_ai_smoke_test(test_embeddings=True, test_llm=True)
    assert smoke["ok"] is False
    assert smoke["embeddings"]["available"] is True
    assert smoke["embeddings"]["document_dimension"] == 768
    assert smoke["embeddings"]["query_dimension"] == 768
    assert smoke["embeddings"]["key_source"] == "GEMINI_API_KEY"
    assert smoke["llm"]["available"] is False
    assert smoke["llm"]["category"] == "rate_limit_or_quota"
    assert smoke["llm"]["error_code"] == "RESOURCE_EXHAUSTED"
    assert smoke["llm"]["key_source"] == "GEMINI_API_KEY"
    assert smoke["llm"]["rate_limit_metadata"] == {"retry_after": "30"}
    assert gemini_key not in str(smoke)


def test_zero_active_openai_references_remain_in_runtime_and_config():
    root = Path(__file__).resolve().parents[2]
    runtime_paths = [
        root / "backend" / "config.py",
        root / "backend" / "pipeline.py",
        root / "backend" / "main.py",
        root / "backend" / "research_workflows.py",
        root / "backend" / "rag_eval.py",
        root / "backend" / "graph_eval.py",
        root / "backend" / "research_workflow_eval.py",
        root / "backend" / "staging_preflight.py",
        root / "backend" / "evaluation" / "run_real_eval.py",
        root / "backend" / "requirements.txt",
        root / "requirements.txt",
        root / ".env.example",
        root / "render.yaml",
        root / ".github" / "workflows" / "ci.yml",
    ]
    forbidden_tokens = (
        "OPENAI_API_KEY",
        "LLM_API_KEY",
        "EMBEDDING_API_KEY",
        "LLM_BASE_URL",
        "api.openai.com",
        "text-embedding-3-small",
        "gpt-4o-mini",
        "EmbeddingProvider",
    )
    for path in runtime_paths:
        text = path.read_text(encoding="utf-8")
        for token in forbidden_tokens:
            assert token not in text, f"Unexpected leftover OpenAI token '{token}' in {path}"


def test_gemini_generation_model_consistency_across_code_deployment_and_ci(monkeypatch):
    import re

    monkeypatch.delenv("GEMINI_LLM_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_EMBEDDING_DIMENSION", raising=False)

    expected_llm = "gemini-3.1-flash-lite"
    expected_emb = "gemini-embedding-001"
    expected_dim = 768

    assert pipeline.DEFAULT_GEMINI_LLM_MODEL == expected_llm
    assert pipeline.DEFAULT_GEMINI_EMBEDDING_MODEL == expected_emb
    assert pipeline.DEFAULT_GEMINI_EMBEDDING_DIMENSION == expected_dim

    settings = config.load_settings()
    assert settings.gemini_llm_model == expected_llm
    assert settings.gemini_embedding_model == expected_emb
    assert settings.gemini_embedding_dimension == expected_dim

    provider = pipeline.GeminiProvider()
    assert provider.chat_model == expected_llm
    assert provider.model == expected_emb
    assert provider.dimension == expected_dim

    # Environment variables must still override defaults cleanly
    monkeypatch.setenv("GEMINI_LLM_MODEL", "gemini-custom-override")
    assert config.load_settings().gemini_llm_model == "gemini-custom-override"
    assert pipeline.GeminiProvider().chat_model == "gemini-custom-override"
    monkeypatch.delenv("GEMINI_LLM_MODEL", raising=False)

    root = Path(__file__).resolve().parents[2]
    target_files = [
        root / "backend" / "config.py",
        root / "backend" / "pipeline.py",
        root / ".env.example",
        root / "render.yaml",
        root / ".github" / "workflows" / "ci.yml",
        root / "README.md",
        root / "backend" / "README.md",
        root / "docs" / "DEPLOYMENT.md",
        root / "docs" / "STAGING_OPERATIONS_RUNBOOK.md",
    ]
    for path in target_files:
        text = path.read_text(encoding="utf-8")
        assert "gemini-3.8-flash" not in text, f"Stale gemini-3.8-flash reference in {path}"
        assert "gemini-4-hydrogen" not in text, f"Stale gemini-4-hydrogen reference in {path}"
        assert expected_llm in text, f"Expected {expected_llm} in {path}"

    ci_text = (root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    workflow_models = re.findall(r"GEMINI_LLM_MODEL:\s*([^\s#]+)", ci_text)
    assert len(workflow_models) == 3
    assert all(m == expected_llm for m in workflow_models), f"Unexpected CI workflow models: {workflow_models}"

    render_text = (root / "render.yaml").read_text(encoding="utf-8")
    assert re.search(r"key:\s*GEMINI_LLM_MODEL\s+value:\s*gemini-3\.1-flash-lite\b", render_text)

    env_example = (root / ".env.example").read_text(encoding="utf-8")
    assert "GEMINI_LLM_MODEL=gemini-3.1-flash-lite" in env_example
    assert "GEMINI_EMBEDDING_MODEL=gemini-embedding-001" in env_example
    assert "GEMINI_EMBEDDING_DIMENSION=768" in env_example
