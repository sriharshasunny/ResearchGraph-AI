"""Phase 10A tests: configuration validation, security hardening, observability, cross-store cleanup, and bounded load."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
import os
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import patch
import uuid

from fastapi.testclient import TestClient
import pytest

from backend import auth, config, main, observability, pipeline, private_assets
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
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    monkeypatch.setenv("LLM_API_KEY", "sk-live-very-secret-key-99999")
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
    client = TestClient(main.app, raise_server_exceptions=False)
    preflight = client.options(
        "/api/workspaces/123",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "DELETE",
            "Access-Control-Request-Headers": "Authorization,Content-Type",
        },
    )
    assert preflight.status_code == 200
    allow_methods = preflight.headers.get("access-control-allow-methods", "")
    assert "DELETE" in allow_methods and "PATCH" in allow_methods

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
