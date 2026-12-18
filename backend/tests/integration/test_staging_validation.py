"""Phase 10B staging integration tests: local PersistentClient end-to-end + gated live staging hooks."""
from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch
import uuid

import pytest

from backend import (
    paper_identity,
    pipeline,
    rag_eval,
    reconciler,
    research_workflows,
    staging_gate,
    staging_preflight,
)
from backend.tests.integration.conftest import (
    has_live_staging_ai,
    has_live_staging_neo4j,
    has_live_staging_supabase,
    make_valid_academic_pdf_bytes,
    reject_production_environment,
)


USER_A = "00000000-0000-4000-8000-0000000000a1"
USER_B = "00000000-0000-4000-8000-0000000000b2"
PAPER_A = "11111111-1111-4111-8111-1111111111a1"
PAPER_B = "22222222-2222-4222-8222-2222222222b2"


def test_staging_preflight_and_gate_refuse_fake_go_without_live_credentials(monkeypatch):
    for key in (
        "TEST_SUPABASE_URL",
        "TEST_SUPABASE_PUBLISHABLE_KEY",
        "TEST_SUPABASE_USER_A_JWT",
        "TEST_SUPABASE_USER_B_JWT",
        "TEST_NEO4J_URI",
        "TEST_NEO4J_USER",
        "TEST_NEO4J_PASSWORD",
        "GEMINI_API_KEY",
        "GEMINI_LLM_MODEL",
        "GEMINI_EMBEDDING_MODEL",
        "GEMINI_EMBEDDING_DIMENSION",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("CORS_ORIGINS", "https://staging.example.com")

    pf = staging_preflight.run_staging_preflight()
    assert pf["services"]["supabase_auth_and_rls"]["config_status"] == staging_preflight.STATE_NOT_CONFIGURED
    assert pf["services"]["neo4j_staging"]["config_status"] == staging_preflight.STATE_NOT_CONFIGURED

    gate = staging_gate.evaluate_staging_gate(
        observed_results={
            "backend_tests_passed": 263,
            "backend_tests_failed": 0,
            "frontend_build_ok": True,
            "frontend_isolation_ok": True,
        },
        preflight=pf,
    )
    assert gate["overall_staging_status"] == staging_gate.STAGING_NOT_VERIFIED
    assert gate["critical_gates"]["6_live_rls_and_two_user_isolation"] == staging_preflight.STATE_NOT_CONFIGURED


def test_staging_suite_rejects_production_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError, match="APP_ENV=production"):
        reject_production_environment()


def test_local_end_to_end_pdf_to_chromadb_to_rag_workflow_and_isolation(monkeypatch, tmp_path):
    """Local integration test using real pypdf, real ChromaDB PersistentClient, and real SQLite."""
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path / "rg_local"))
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("CHROMA_API_KEY", raising=False)
    monkeypatch.delenv("CHROMA_HOST", raising=False)
    monkeypatch.delenv("NEO4J_URI", raising=False)

    embedder = rag_eval.DeterministicEvalEmbedder()
    monkeypatch.setenv("GEMINI_EMBEDDING_MODEL", embedder.model)
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", str(embedder.dimension))
    monkeypatch.setenv("RAG_MAX_COSINE_DISTANCE", "0.95")

    pdf_a = make_valid_academic_pdf_bytes(
        "Clinical GraphRAG with BERT and reciprocal rank fusion achieves 0.89 F1 on PubMedQA across benchmark folds. "
        "Method uses dense passage retrieval paired with hybrid BM25 lexical fusion across sections and evidence chunks. "
        "Limitations include high multi-hop latency on large clinical corpora requiring bounded caching benchmarks "
        "and further evaluation across multi-center hospital splits in future work. "
        "Baseline BioBERT comparisons achieved 0.81 F1 under identical clinical evaluation splits."
    )
    pdf_path_a = tmp_path / "study_a.pdf"
    pdf_path_a.write_bytes(pdf_a)

    meta_a = {
        "id": PAPER_A,
        "paper_uuid": PAPER_A,
        "title": "Clinical GraphRAG Staging Fixture",
        "authors": [{"name": "A. Researcher"}],
        "year": 2026,
        "venue": "ACL Staging",
        "abstract": "Clinical GraphRAG using BERT and RRF on PubMedQA.",
        "access_type": "private_upload",
        "open_access": False,
        "source": "Private Upload",
        "topics": ["Clinical QA", "GraphRAG"],
    }

    # Test with real PersistentClient + real pypdf + Neo4j intentionally unavailable (partial graph tolerance)
    claimed_rec, should_run = pipeline.claim_ingestion_status(USER_A, PAPER_A, provider_metadata=meta_a)
    assert should_run is True
    with (
        patch.object(pipeline.GeminiProvider, "embed", lambda _self, texts, **_kw: embedder.embed(texts)),
        patch.object(pipeline, "_neo4j_driver", side_effect=pipeline.PipelineError("Neo4j staging offline")),
    ):
        pipeline.ingest_paper(
            USER_A,
            PAPER_A,
            provider_metadata=meta_a,
            job_id=claimed_rec["job_id"],
            private_pdf_fetcher=lambda: pdf_path_a,
        )

        # Verify User A vector retrieval succeeds even while Neo4j failed during ingestion,
        # and unpublished graph evidence remains strictly excluded.
        st = pipeline.get_ingestion_status(USER_A, PAPER_A)
        assert st is not None and st["vector_ready"] is True and st["graph_ready"] is False

        rag_a = pipeline.query_research(USER_A, "What F1 score did BERT achieve on PubMedQA?", [PAPER_A])
        assert rag_a["answer_type"] in {"retrieval_only", "grounded_generation"}
        assert len(rag_a["citations"]) >= 1
        assert rag_a["citations"][0]["paper_id"] == PAPER_A
        assert rag_a["graph_evidence"] == []

        # Empty authorized paper scope NEVER falls back to global corpus
        rag_empty = pipeline.query_research(USER_A, "PubMedQA BERT F1", [])
        assert rag_empty["answer_type"] == "insufficient_context"
        assert rag_empty["citations"] == []

        # User B cannot retrieve User A's indexed chunks even guessing exact PAPER_A UUID
        rag_b = pipeline.query_research(USER_B, "PubMedQA BERT F1", [PAPER_A])
        assert rag_b["answer_type"] == "insufficient_context"
        assert rag_b["citations"] == []

        # Research Workflow (research_gap_analysis) works with provenance + no global novelty claim
        wf = research_workflows.run_research_workflow(
            USER_A,
            research_workflows.WorkflowRequest(
                workflow_type="research_gap_analysis",
                question="What limitations exist in Clinical GraphRAG on PubMedQA?",
            ),
            [PAPER_A],
        )
        assert wf.status in {"completed", "partial"}
        assert len(wf.citations) >= 1
        assert wf.gap_candidates and all(g.verified_global_novelty is False for g in wf.gap_candidates)

    # Reconciliation sweep runs cleanly on real local Chroma PersistentClient without errors
    sweep = reconciler.run_reconciliation_sweep(extra_targets=[(USER_A, PAPER_A)])
    assert sweep["errors"] == []


# ---------------------------------------------------------------------------
# Live Staging Gates (Executed ONLY when dedicated non-production staging env vars exist)
# ---------------------------------------------------------------------------

def _strict_live_mode() -> bool:
    return (
        os.getenv("RG_STRICT_LIVE_TESTS", "").strip().lower() in {"1", "true", "yes"}
        or os.getenv("REQUIRE_LIVE_IDENTITY_TESTS", "").strip() == "1"
    )


@pytest.mark.skipif(
    not has_live_staging_supabase() and not _strict_live_mode(),
    reason="Live staging Supabase TEST_SUPABASE_* variables not configured.",
)
def test_live_staging_supabase_two_user_workspace_and_deliverable_isolation(monkeypatch):
    url = os.environ.get("TEST_SUPABASE_URL", "").strip()
    key = os.environ.get("TEST_SUPABASE_PUBLISHABLE_KEY", "").strip()
    jwt_a = os.environ.get("TEST_SUPABASE_USER_A_JWT", "").strip()
    jwt_b = os.environ.get("TEST_SUPABASE_USER_B_JWT", "").strip()
    if not (url.startswith("https://") and key and jwt_a and jwt_b):
        pytest.fail("Invalid or incomplete TEST_SUPABASE_* staging credentials.")

    monkeypatch.setenv("SUPABASE_URL", url)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", key)

    from backend.auth import verify_access_token
    caller_a = paper_identity.AuthenticatedCaller(user_id=str(verify_access_token(jwt_a)), access_token=jwt_a)
    caller_b = paper_identity.AuthenticatedCaller(user_id=str(verify_access_token(jwt_b)), access_token=jwt_b)
    tag = uuid.uuid4().hex[:10]
    ws = None
    cleanup_error: Exception | None = None
    try:
        ws = paper_identity.create_owned_workspace(caller_a, name=f"Stage-10B-{tag}", description="Tagged staging UAT workspace")
        deliv = paper_identity.create_workflow_deliverable(
            caller_a,
            workflow_type="research_gap_analysis",
            title=f"Stage Deliverable {tag}",
            question="Staging check",
            status="completed",
            workspace_id=str(ws.workspace_id),
            scoped_paper_ids=[],
            output_payload={"status": "completed"},
            citations=[],
        )
        # User B must not see or fetch User A's workspace or deliverable
        assert paper_identity.get_owned_workspace(caller_b, ws.workspace_id) is None
        with pytest.raises(paper_identity.WorkspaceResourceNotFoundError):
            paper_identity.get_workflow_deliverable(caller_b, deliv["id"])
    finally:
        if ws is not None:
            try:
                paper_identity.delete_owned_workspace(caller_a, ws.workspace_id)
            except Exception as exc:
                cleanup_error = exc
                import warnings

                warnings.warn(
                    f"Live staging workspace cleanup failed for {ws.workspace_id}: {exc}",
                    RuntimeWarning,
                    stacklevel=1,
                )
    if cleanup_error is not None:
        raise AssertionError(
            f"Live staging workspace cleanup failed for {ws.workspace_id}: {cleanup_error}"
        ) from cleanup_error


@pytest.mark.skipif(
    not has_live_staging_neo4j() and not _strict_live_mode(),
    reason="Live staging Neo4j TEST_NEO4J_* variables not configured.",
)
def test_live_staging_neo4j_connectivity_and_constraints(monkeypatch):
    uri = os.environ.get("TEST_NEO4J_URI", "").strip()
    user = os.environ.get("TEST_NEO4J_USER", "").strip()
    password = os.environ.get("TEST_NEO4J_PASSWORD", "").strip()
    if not (uri and user and password):
        pytest.fail("Live staging Neo4j TEST_NEO4J_* variables missing in strict live mode.")
    monkeypatch.setenv("NEO4J_URI", uri)
    monkeypatch.setenv("NEO4J_USERNAME", user)
    monkeypatch.setenv("NEO4J_PASSWORD", password)
    driver = pipeline._neo4j_driver()
    try:
        with driver.session() as session:
            edition = pipeline._ensure_neo4j_schema(session)
            assert edition in {"community", "enterprise", "auradb"}
            assert pipeline._ensure_neo4j_schema(session) == edition
            constraints = pipeline._inspect_neo4j_constraints(session)
            assert any(
                c.get("labelsOrTypes") == ["Paper"]
                and set(c.get("properties") or ()) == {"owner_id", "paper_uuid"}
                and str(c.get("type") or "").upper() in (pipeline._NEO4J_UNIQUENESS_CONSTRAINT_TYPES | {"NODE_KEY"})
                for c in constraints
            )
    finally:
        driver.close()


@pytest.mark.skipif(
    not os.getenv("CHROMA_HOST", "").strip() and not _strict_live_mode(),
    reason="Live staging CHROMA_HOST is not configured.",
)
def test_live_staging_chromadb_vector_roundtrip():
    if not os.getenv("CHROMA_HOST", "").strip():
        pytest.fail("Live staging CHROMA_HOST is missing in strict live mode.")

    collection = pipeline._chroma_collection()
    dimension = pipeline.GeminiProvider().dimension
    probe_id = f"rg-staging-probe-{uuid.uuid4().hex}"
    probe_vector = [1.0] + [0.0] * (dimension - 1)
    try:
        collection.add(
            ids=[probe_id],
            embeddings=[probe_vector],
            documents=["ResearchGraph AI ephemeral staging ChromaDB round-trip probe."],
            metadatas=[{"rg_staging_probe": True}],
        )
        result = collection.query(query_embeddings=[probe_vector], n_results=1)
        result_ids = result.get("ids") or []
        assert result_ids and probe_id in result_ids[0]
    finally:
        try:
            collection.delete(ids=[probe_id])
        except Exception as exc:
            raise AssertionError("Live staging ChromaDB probe cleanup failed.") from exc


@pytest.mark.skipif(
    not has_live_staging_ai() and not _strict_live_mode(),
    reason="Live external GEMINI_API_KEY not configured.",
)
def test_live_staging_external_ai_provider_smoke():
    if not has_live_staging_ai():
        pytest.fail("Live external GEMINI_API_KEY missing in strict live mode.")

    smoke = pipeline.run_ai_smoke_test(test_embeddings=True, test_llm=True)
    emb = smoke["embeddings"]
    llm = smoke["llm"]
    assert emb["available"] and llm["available"], (
        f"AI smoke check failed: embeddings(status={emb.get('status_code')}, "
        f"model={emb.get('model')}, doc_dim={emb.get('document_dimension')}, "
        f"query_dim={emb.get('query_dimension')}, category={emb.get('category')}, "
        f"error_code={emb.get('error_code')}, error_type={emb.get('error_type')}, "
        f"retryable={emb.get('retryable')}, key_source={emb.get('key_source')}, "
        f"rate_limit_metadata={emb.get('rate_limit_metadata')}, "
        f"reason={emb.get('reason')}); "
        f"llm(status={llm.get('status_code')}, model={llm.get('model')}, "
        f"category={llm.get('category')}, error_code={llm.get('error_code')}, "
        f"error_type={llm.get('error_type')}, retryable={llm.get('retryable')}, "
        f"key_source={llm.get('key_source')}, "
        f"rate_limit_metadata={llm.get('rate_limit_metadata')}, reason={llm.get('reason')})."
    )
    expected_llm_model = os.getenv("GEMINI_LLM_MODEL", "").strip() or pipeline.DEFAULT_GEMINI_LLM_MODEL
    assert emb.get("document_dimension") == 768
    assert emb.get("query_dimension") == 768
    assert llm.get("model") == expected_llm_model
