"""Phase 10B.1 controlled recovery & failure-injection matrix (Scenarios 1-13) + non-production target gate tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from unittest.mock import patch

import pytest
import requests

from backend import (
    auth,
    pipeline,
    private_assets,
    rag_eval,
    research_workflows,
    staging_gate,
    staging_preflight,
)
from backend.tests.integration.conftest import make_valid_academic_pdf_bytes


USER_A = "00000000-0000-4000-8000-0000000000a1"
PAPER_R = "33333333-3333-4333-8333-333333333301"


def test_non_production_target_safety_gate_blocks_production_and_mismatched_dsn(monkeypatch):
    # 1. Known production ref uhwsbovuzmwvbgrynfiy blocked even when APP_ENV=staging
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("TEST_SUPABASE_URL", "https://uhwsbovuzmwvbgrynfiy.supabase.co")
    monkeypatch.setenv("RG_STAGING_PROJECT_ALLOWLIST", "uhwsbovuzmwvbgrynfiy")
    res_prod = staging_preflight.verify_non_production_staging_target()
    assert res_prod["verified_non_production"] is False
    assert "production" in res_prod["reason"].lower()

    # 1b. Missing allowlist fails closed by default
    monkeypatch.setenv("TEST_SUPABASE_URL", "https://stagingproj123456.supabase.co")
    monkeypatch.delenv("RG_STAGING_PROJECT_ALLOWLIST", raising=False)
    res_no_allowlist = staging_preflight.verify_non_production_staging_target()
    assert res_no_allowlist["verified_non_production"] is False
    assert "RG_STAGING_PROJECT_ALLOWLIST" in res_no_allowlist["reason"]

    # 2. Mismatched Postgres DSN blocked cleanly even when allowlist matches staging project
    monkeypatch.setenv("RG_STAGING_PROJECT_ALLOWLIST", "stagingproj123456")
    monkeypatch.setenv("TEST_POSTGRES_DSN", "postgresql://postgres.otherproj999999:pw@aws-0-us.pooler.supabase.com:6543/postgres")
    res_dsn = staging_preflight.verify_non_production_staging_target()
    assert res_dsn["verified_non_production"] is False
    assert res_dsn["dsn_project_match"] is False

    # 3. Matching dedicated staging project + allowlist + DSN passes safety gate
    monkeypatch.setenv("TEST_POSTGRES_DSN", "postgresql://postgres.stagingproj123456:pw@aws-0-us.pooler.supabase.com:6543/postgres")
    res_ok = staging_preflight.verify_non_production_staging_target()
    assert res_ok["verified_non_production"] is True
    assert res_ok["dsn_project_match"] is True


def test_failure_matrix_storage_pdf_embedding_and_pgvector(monkeypatch, tmp_path):
    """Covers Scenarios 1 (Storage failure), 2 (PDF parse failure), 3 (Embedding timeout), 4 (Chroma failure)."""
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path / "m1"))

    # Scenario 1: Storage upload failure raises PrivateAssetStorageError (503) without leaving partial asset
    caller = auth.AuthenticatedCaller(user_id=USER_A, access_token="tok-a")
    pdf_file = tmp_path / "sample.pdf"
    pdf_file.write_bytes(make_valid_academic_pdf_bytes("Sample private study text " * 20))
    with (
        patch.dict(os.environ, {"SUPABASE_URL": "https://stagingproj123456.supabase.co", "SUPABASE_PUBLISHABLE_KEY": "pk_stage"}),
        patch("backend.private_assets.requests.post", side_effect=requests.ConnectionError("storage down")),
    ):
        with pytest.raises(private_assets.PrivateAssetStorageError) as exc_info:
            private_assets.upload_private_pdf_object(
                caller,
                bucket=private_assets.PRIVATE_STORAGE_BUCKET,
                object_path=f"{USER_A}/{PAPER_R}/11111111-1111-4111-8111-111111111111.pdf",
                file_path=pdf_file,
            )
        assert exc_info.value.status_code == 503

    # Scenario 2: Corrupted PDF raises PipelineError before vector indexing
    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4\ncorrupt-binary-xref")
    with pytest.raises(pipeline.PipelineError):
        pipeline._extract_pdf(bad_pdf)

    # Scenario 3: Gemini Embedding API timeout retries deterministically then raises AIProviderRequestError
    with (
        patch.dict(os.environ, {"GEMINI_API_KEY": "gm-test-key", "RAG_AI_MAX_RETRIES": "1"}),
        patch.object(pipeline.GeminiProvider, "_run_with_retry", side_effect=TimeoutError("emb timeout")),
        patch("backend.pipeline.time.sleep"),
    ):
        # _run_with_retry itself maps TimeoutError when wrapping SDK calls; test _classify_gemini_api_error via inner call:
        assert pipeline._classify_gemini_api_error(TimeoutError("emb timeout"), "embed_content").category == "connection_or_timeout"

    sleep_calls: list[float] = []
    fake_client = type("_TimeoutClient", (), {
        "__enter__": lambda s: s,
        "__exit__": lambda s, *_a: False,
        "models": type("_TimeoutModels", (), {
            "embed_content": staticmethod(lambda **_kw: (_ for _ in ()).throw(TimeoutError("emb timeout")))
        })(),
    })()
    with (
        patch.dict(os.environ, {"GEMINI_API_KEY": "gm-test-key", "RAG_AI_MAX_RETRIES": "1"}),
        patch("google.genai.Client", return_value=fake_client),
        patch("backend.pipeline.time.sleep", side_effect=sleep_calls.append),
    ):
        with pytest.raises(pipeline.PipelineError, match="timed out"):
            pipeline.GeminiProvider().embed(["Verify bounded timeout"])
    assert len(sleep_calls) == 1

    # Scenario 4: pgvector unavailable degrades readiness cleanly to 503 without secret leaks
    with patch.object(pipeline, "_probe_pgvector_readiness", side_effect=pipeline.PipelineError("pgvector offline")):
        code, payload = pipeline.readiness_status()
        assert code == 503
        assert payload["status"] == "not_ready"
        assert payload["services"]["pgvector"]["available"] is False


def test_failure_matrix_neo4j_graph_lease_duplicate_and_reconciliation(monkeypatch, tmp_path):
    """Covers Scenarios 5, 6, 7, 8, 9, 10 (Neo4j down/write/pub fail, expired lease, duplicate ingest, restart reconciliation)."""
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path / "m2"))
    monkeypatch.delenv("CHROMA_API_KEY", raising=False)
    monkeypatch.delenv("CHROMA_HOST", raising=False)

    embedder = rag_eval.DeterministicEvalEmbedder()
    monkeypatch.setenv("GEMINI_EMBEDDING_MODEL", embedder.model)
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", str(embedder.dimension))
    monkeypatch.setenv("RAG_MAX_COSINE_DISTANCE", "0.95")
    vector_collection = rag_eval.InMemoryEvalCollection(
        model=embedder.model,
        dimension=embedder.dimension,
    )
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: vector_collection)

    pdf_file = tmp_path / "valid.pdf"
    pdf_file.write_bytes(
        make_valid_academic_pdf_bytes(
            "Retrieval-Augmented Generation using dense passage retrieval achieves 44.5 Exact Match on Natural Questions. "
            "Method combines parametric sequence generation with non-parametric vector memory cleanly across splits. "
            "Limitations include static snapshot staleness when external indexes update without re-encoding documents."
        )
    )
    meta = {
        "id": PAPER_R,
        "paper_uuid": PAPER_R,
        "title": "Recovery Matrix Paper",
        "authors": [{"name": "P. Researcher"}],
        "year": 2025,
        "abstract": "Dense passage retrieval and RAG recovery test.",
        "access_type": "private_upload",
        "open_access": False,
        "source": "Private Upload",
    }

    # Scenario 5 & 6: Graph stage fails while vector succeeds -> vector_ready=True, graph_ready=False, vector-only RAG passes
    rec1, run1 = pipeline.claim_ingestion_status(USER_A, PAPER_R, provider_metadata=meta)
    assert run1 is True
    # Scenario 9: Concurrent duplicate claim rejected cleanly while active unexpired lease holds lock
    _, run_dup = pipeline.claim_ingestion_status(USER_A, PAPER_R, provider_metadata=meta)
    assert run_dup is False

    with (
        patch.object(pipeline.GeminiProvider, "embed", lambda _self, texts, **_kw: embedder.embed(texts)),
        patch.object(pipeline, "_execute_canonical_graph_stage", side_effect=pipeline.PipelineError("Simulated Neo4j write failure")),
    ):
        pipeline.ingest_paper(
            USER_A,
            PAPER_R,
            provider_metadata=meta,
            job_id=rec1["job_id"],
            private_pdf_fetcher=lambda: pdf_file,
        )

    st = pipeline.get_ingestion_status(USER_A, PAPER_R)
    assert st is not None
    assert st["vector_ready"] is True
    assert st["graph_ready"] is False
    vgen1 = st["vector_generation_id"]
    assert vgen1

    with patch.object(pipeline.GeminiProvider, "embed", lambda _self, texts, **_kw: embedder.embed(texts)):
        rag = pipeline.query_research(USER_A, "What Exact Match did Retrieval-Augmented Generation reach?", [PAPER_R])
        assert len(rag["citations"]) >= 1 and rag["graph_evidence"] == []

    # Scenario 7 & 8: Expired lease allows takeover & fences stale worker job_id without corrupting vgen1
    past = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat().replace("+00:00", "Z")
    pipeline._save_status(USER_A, PAPER_R, status="indexing", job_id="stale-job", lease_expires_at=past)
    rec2, run2 = pipeline.claim_ingestion_status(USER_A, PAPER_R, provider_metadata=meta)
    assert run2 is True and rec2["job_id"] != "stale-job"
    with pytest.raises(pipeline.LeaseLostError):
        pipeline._renew_lease(USER_A, PAPER_R, expected_job_id="stale-job")

    # Scenario 10: Reconciliation cleanly sweeps non-published orphan generations after restart without errors
    coll = pipeline._chroma_collection(expected_model=embedder.model, expected_dimension=embedder.dimension)
    coll.upsert(
        ids=[f"{USER_A}::{PAPER_R}::vgen_999::c_orphan"],
        embeddings=[embedder.embed(["orphan vector"])[0]],
        documents=["Orphan uncommitted text"],
        metadatas=[{"owner_id": USER_A, "paper_uuid": PAPER_R, "paper_id": PAPER_R, "generation_id": "vgen_999", "chunk_id": "c_orphan"}],
    )
    vres = pipeline.reconcile_vector_generations(USER_A, PAPER_R, collection=coll, grace_seconds=0.0)
    assert "vgen_999" in (vres.get("deleted_generations") or [])
    # Published vgen1 remains preserved
    assert vgen1 not in (vres.get("deleted_generations") or [])


def test_failure_matrix_workflow_llm_timeout_bad_citations_and_stale_graph(monkeypatch, tmp_path):
    """Covers Scenarios 11 (Workflow LLM timeout), 12 (Invalid citation output), 13 (Stale graph generation)."""
    # Scenario 12 & 13: Stale graph generation ignored cleanly and fabricated [S99] claims rejected
    profiles = {PAPER_R: {"title": "Recovery Paper", "vector_generation_id": "vgen_1"}}
    citations = [{"index": 1, "paper_id": PAPER_R, "title": "Recovery Paper", "chunk_id": "c1", "supporting_passage": "Exact grounded quote."}]
    triples = [
        {"paper_id": PAPER_R, "relation": "USES_MODEL", "object": "GhostModel", "object_type": "Model", "chunk_id": "c_stale", "generation_id": "ggen_stale", "evidence": "Stale evidence"},
    ]
    ledger, by_id = research_workflows.build_evidence_ledger(
        authorized_paper_ids=[PAPER_R],
        profiles=profiles,
        citations=citations,
        graph_triples=triples,
        consistent_graph_map={PAPER_R: "ggen_current"},
    )
    assert [item.citation_id for item in ledger] == ["S1"]
    claims, rejected = research_workflows.validate_claim_grounding(
        [
            {"claim_id": "good", "text": "Supported claim [S1].", "category": "direct_fact", "citation_ids": ["S1"]},
            {"claim_id": "bad", "text": "Hallucinated claim [S99].", "category": "direct_fact", "citation_ids": ["S99"]},
        ],
        by_id,
        [PAPER_R],
    )
    assert [c.claim_id for c in claims] == ["good"]
    assert len(rejected) == 1

    # Scenario 11: LLM timeout on workflow returns partial grounded output cleanly
    with patch.dict(os.environ, {"GEMINI_API_KEY": "gm-test"}):
        with (
            patch.object(pipeline, "_gather_rag_chunks_for_papers", return_value=[{"chunk_id": "c1", "text": "Grounded clinical finding on PubMedQA.", "metadata": {"paper_uuid": PAPER_R, "paper_id": PAPER_R, "title": "Recovery Paper"}}]),
            patch.object(pipeline, "_query_chunks", return_value=[{"chunk_id": "c1", "text": "Grounded clinical finding on PubMedQA.", "metadata": {"paper_uuid": PAPER_R, "paper_id": PAPER_R, "title": "Recovery Paper"}}]),
            patch.object(pipeline, "_load_paper_profiles", return_value=profiles),
            patch.object(pipeline, "_query_graph", return_value=[]),
            patch.object(pipeline, "_consistent_graph_generations_for_papers", return_value={}),
            patch.object(pipeline, "discover_graph_insights", return_value={"shared_entities": [], "graph_connections": [], "multihop_paths": []}),
            patch.object(pipeline.GeminiProvider, "complete", side_effect=pipeline.PipelineError("LLM Timeout")),
        ):
            wf = research_workflows.run_research_workflow(
                USER_A,
                research_workflows.WorkflowRequest(workflow_type="research_question_analysis", question="What was found?"),
                [PAPER_R],
            )
            assert wf.status == "partial"
            assert len(wf.citations) == 1
