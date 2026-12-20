"""Staging integration tests: local in-memory RAG contract + gated live Supabase/pgvector hooks."""
from __future__ import annotations

import math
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


class _InMemoryVectorCollection:
    """Small deterministic adapter fake for exercising the full RAG pipeline without a remote DB."""

    def __init__(self):
        self.records = {}
        self.metadata = {"hnsw:space": "cosine", "rg:storage_backend": "test_memory"}

    @classmethod
    def _matches(cls, metadata, where):
        if not where:
            return True
        if "$and" in where:
            return all(cls._matches(metadata, item) for item in where["$and"])
        if "$or" in where:
            return any(cls._matches(metadata, item) for item in where["$or"])
        return all(metadata.get(key) == value for key, value in where.items())

    def upsert(self, *, ids, documents, metadatas, embeddings):
        for record_id, document, metadata, embedding in zip(ids, documents, metadatas, embeddings):
            self.records[record_id] = {
                "document": document,
                "metadata": dict(metadata),
                "embedding": list(embedding),
            }

    def get(self, *, where, limit=100, offset=0, include=None):
        selected = [
            (record_id, record)
            for record_id, record in self.records.items()
            if self._matches(record["metadata"], where)
        ]
        selected.sort(key=lambda pair: (
            pair[1]["metadata"].get("chunk_index", 0),
            pair[0],
        ))
        page = selected[offset:offset + limit]
        requested = set(include or ("documents", "metadatas"))
        result = {"ids": [record_id for record_id, _ in page]}
        if "documents" in requested:
            result["documents"] = [record["document"] for _, record in page]
        if "metadatas" in requested:
            result["metadatas"] = [dict(record["metadata"]) for _, record in page]
        if "embeddings" in requested:
            result["embeddings"] = [list(record["embedding"]) for _, record in page]
        return result

    def query(self, *, query_embeddings, n_results=8, where=None, include=None):
        query_vector = list(query_embeddings[0])
        query_norm = math.sqrt(sum(value * value for value in query_vector)) or 1.0
        matches = []
        for record_id, record in self.records.items():
            if not self._matches(record["metadata"], where):
                continue
            vector = record["embedding"]
            vector_norm = math.sqrt(sum(value * value for value in vector)) or 1.0
            dot = sum(a * b for a, b in zip(query_vector, vector))
            distance = 1.0 - (dot / (query_norm * vector_norm))
            matches.append((distance, record_id, record))
        matches.sort(key=lambda item: (item[0], item[1]))
        matches = matches[:n_results]
        return {
            "ids": [[record_id for _, record_id, _ in matches]],
            "documents": [[record["document"] for _, _, record in matches]],
            "metadatas": [[dict(record["metadata"]) for _, _, record in matches]],
            "distances": [[distance for distance, _, _ in matches]],
        }

    def delete(self, *, where):
        for record_id in [
            key for key, value in self.records.items()
            if self._matches(value["metadata"], where)
        ]:
            self.records.pop(record_id, None)


def test_local_end_to_end_pdf_to_pgvector_pipeline_contract_and_isolation(monkeypatch, tmp_path):
    """Exercise pypdf, ingestion generations, hybrid retrieval and owner isolation locally."""
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path / "rg_local"))
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("NEO4J_URI", raising=False)

    embedder = rag_eval.DeterministicEvalEmbedder()
    vector_collection = _InMemoryVectorCollection()
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kwargs: vector_collection)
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

    # Test with real pypdf + isolated vector adapter fake + Neo4j intentionally unavailable (partial graph tolerance)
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

    # Reconciliation sweep cleans up through the same collection interface without errors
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
    not os.getenv("TEST_POSTGRES_DSN", "").strip() and not _strict_live_mode(),
    reason="Dedicated non-production TEST_POSTGRES_DSN is not configured.",
)
def test_live_staging_pgvector_roundtrip():
    """Verify the staging PostgreSQL target has pgvector and can store/search a 768-dim vector."""
    target = staging_preflight.verify_non_production_staging_target(
        require_allowlist=True,
        require_dsn=True,
    )
    if not target.get("verified_non_production"):
        pytest.fail(f"Refusing pgvector round-trip against an unverified staging target: {target.get('reason')}")

    dsn = os.environ.get("TEST_POSTGRES_DSN", "").strip()
    if not dsn:
        pytest.fail("TEST_POSTGRES_DSN is required for strict live pgvector verification.")

    import psycopg

    vector = "[" + ",".join(["1"] + ["0"] * 767) + "]"
    probe_id = f"rg-pgvector-probe-{uuid.uuid4().hex}"
    with psycopg.connect(dsn) as connection:
        extension = connection.execute(
            "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
        ).fetchone()
        assert extension and extension[0], "pgvector extension is not installed in staging."
        connection.execute(
            "CREATE TEMP TABLE rg_pgvector_roundtrip_probe ("
            "probe_id text PRIMARY KEY, embedding extensions.vector(768) NOT NULL)"
        )
        connection.execute(
            "INSERT INTO rg_pgvector_roundtrip_probe (probe_id, embedding) "
            "VALUES (%s, %s::extensions.vector(768))",
            (probe_id, vector),
        )
        row = connection.execute(
            "SELECT probe_id, embedding OPERATOR(extensions.<=>) %s::extensions.vector(768) AS distance "
            "FROM rg_pgvector_roundtrip_probe WHERE probe_id = %s",
            (vector, probe_id),
        ).fetchone()
        assert row is not None and row[0] == probe_id
        assert abs(float(row[1])) < 1e-6
        connection.execute(
            "DELETE FROM rg_pgvector_roundtrip_probe WHERE probe_id = %s",
            (probe_id,),
        )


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


@pytest.mark.skipif(
    not (has_live_staging_supabase() and os.getenv("TEST_POSTGRES_DSN", "").strip())
    and not _strict_live_mode(),
    reason="Live staging Supabase TEST_SUPABASE_* and TEST_POSTGRES_DSN are not configured.",
)
def test_live_staging_pgvector_adapter_acceptance(monkeypatch):
    """Exercise PostgresVectorCollection directly against staging app_private.paper_chunks."""
    target = staging_preflight.verify_non_production_staging_target(
        require_allowlist=True,
        require_dsn=True,
    )
    if not target.get("verified_non_production"):
        pytest.fail(
            f"Refusing pgvector adapter acceptance against an unverified target: {target.get('reason')}"
        )

    url = os.environ.get("TEST_SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("TEST_SUPABASE_PUBLISHABLE_KEY", "").strip()
    jwt_a = os.environ.get("TEST_SUPABASE_USER_A_JWT", "").strip()
    jwt_b = os.environ.get("TEST_SUPABASE_USER_B_JWT", "").strip()
    dsn = os.environ.get("TEST_POSTGRES_DSN", "").strip()
    if not (url.startswith("https://") and key and jwt_a and jwt_b and dsn):
        pytest.fail(
            "Incomplete TEST_SUPABASE_* or TEST_POSTGRES_DSN credentials for live pgvector adapter test."
        )

    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "postgres")
    monkeypatch.setenv("SUPABASE_URL", url)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", key)
    monkeypatch.setenv("SUPABASE_DB_URL", dsn)
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "768")

    import requests
    from backend import postgres_status_store
    from backend.auth import verify_access_token
    from backend.identifiers import normalize_doi
    from backend.postgres_vector_store import PgVectorStoreError, PostgresVectorCollection

    owner_a = str(verify_access_token(jwt_a))
    owner_b = str(verify_access_token(jwt_b))
    assert owner_a != owner_b, "Staging test users A and B must be distinct."

    run_tag = uuid.uuid4().hex[:12]
    paper_id: str | None = None
    collection = PostgresVectorCollection(
        embedding_model="gemini-embedding-001",
        embedding_dimension=768,
        schema_version="8c3.v1",
    )
    generation_id = f"gen-adapter-{run_tag}"
    chunk_id = f"chunk-adapter-{run_tag}"
    vec_768 = [1.0] + [0.0] * 767
    vec_767 = [1.0] + [0.0] * 766

    cleanup_error: Exception | None = None
    try:
        collection.heartbeat()

        doi = normalize_doi(f"10.99999/rg-pgv-adapter-{run_tag}")
        created = paper_identity.resolve_or_create_paper(
            access_token=jwt_a,
            identifiers=[doi],
            paper=paper_identity.PaperMetadataInput(
                title=f"Live pgvector Adapter Acceptance {run_tag}",
                source_provider="manual_upload",
            ),
        )
        paper_id = str(created.paper_id)
        record_id = f"{owner_a}:{paper_id}:{generation_id}:{chunk_id}"

        meta = {
            "owner_id": owner_a,
            "paper_uuid": paper_id,
            "paper_id": paper_id,
            "generation_id": generation_id,
            "generation_seq": 1,
            "chunk_id": chunk_id,
            "chunk_index": 0,
            "embedding_model": "gemini-embedding-001",
            "embedding_dimension": 768,
            "chunker_version": "section.v1",
            "content_fingerprint": f"cf-{run_tag}",
            "text_fingerprint": f"tf-{run_tag}",
            "metadata_fingerprint": f"mf-{run_tag}",
            "title": f"Live pgvector Adapter Acceptance {run_tag}",
            "section": "Abstract",
            "page": 1,
        }
        collection.upsert(
            ids=[record_id],
            documents=["Staging pgvector adapter acceptance evidence chunk."],
            metadatas=[meta],
            embeddings=[vec_768],
        )

        # Owner A can retrieve the exact inserted chunk with near-zero cosine distance.
        res_a = collection.query(
            query_embeddings=[vec_768],
            n_results=5,
            where={
                "$and": [
                    {"owner_id": owner_a},
                    {"paper_uuid": paper_id},
                    {"generation_id": generation_id},
                ]
            },
            include=["documents", "metadatas", "distances"],
        )
        assert res_a["ids"][0] == [record_id]
        assert res_a["documents"][0] == ["Staging pgvector adapter acceptance evidence chunk."]
        assert abs(float(res_a["distances"][0][0])) < 1e-6

        # Owner B must never retrieve Owner A's chunk.
        res_b = collection.query(
            query_embeddings=[vec_768],
            n_results=5,
            where={
                "$and": [
                    {"owner_id": owner_b},
                    {"paper_uuid": paper_id},
                    {"generation_id": generation_id},
                ]
            },
            include=["documents", "metadatas", "distances"],
        )
        assert res_b["ids"][0] == []

        # Dimension mismatch (!= 768) must be rejected before database write.
        with pytest.raises(PgVectorStoreError, match="dimension mismatch"):
            collection.upsert(
                ids=[f"{record_id}:bad-dim"],
                documents=["Invalid dimension chunk."],
                metadatas=[meta],
                embeddings=[vec_767],
            )

        # Scoped delete removes Owner A's chunk cleanly.
        collection.delete(
            where={
                "$and": [
                    {"owner_id": owner_a},
                    {"paper_uuid": paper_id},
                    {"generation_id": generation_id},
                ]
            }
        )
        after_delete = collection.query(
            query_embeddings=[vec_768],
            n_results=5,
            where={
                "$and": [
                    {"owner_id": owner_a},
                    {"paper_uuid": paper_id},
                    {"generation_id": generation_id},
                ]
            },
        )
        assert after_delete["ids"][0] == []
    finally:
        if paper_id is not None:
            try:
                res = requests.delete(
                    f"{url}/rest/v1/papers",
                    params={"id": f"eq.{paper_id}"},
                    headers={
                        "apikey": key,
                        "Authorization": f"Bearer {jwt_a}",
                    },
                    timeout=10,
                )
                if res.status_code not in (200, 204):
                    raise AssertionError(
                        f"Cleanup DELETE /rest/v1/papers failed with HTTP {res.status_code}."
                    )
            except Exception as exc:
                cleanup_error = exc
        postgres_status_store.close_pool()
        if cleanup_error is not None:
            raise cleanup_error


@pytest.mark.skipif(
    not (has_live_staging_supabase() and os.getenv("TEST_POSTGRES_DSN", "").strip())
    and not _strict_live_mode(),
    reason="Live staging Supabase TEST_SUPABASE_* and TEST_POSTGRES_DSN are not configured.",
)
def test_live_staging_pgvector_batch_rollback_and_isolation(monkeypatch):
    """Verify real pgvector batch upsert, rollback, large batch, metadata, and owner isolation."""
    target = staging_preflight.verify_non_production_staging_target(
        require_allowlist=True,
        require_dsn=True,
    )
    if not target.get("verified_non_production"):
        pytest.fail(
            f"Refusing pgvector batch integration test against an unverified target: {target.get('reason')}"
        )

    url = os.environ.get("TEST_SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("TEST_SUPABASE_PUBLISHABLE_KEY", "").strip()
    jwt_a = os.environ.get("TEST_SUPABASE_USER_A_JWT", "").strip()
    jwt_b = os.environ.get("TEST_SUPABASE_USER_B_JWT", "").strip()
    dsn = os.environ.get("TEST_POSTGRES_DSN", "").strip()
    if not (url.startswith("https://") and key and jwt_a and jwt_b and dsn):
        pytest.fail(
            "Incomplete TEST_SUPABASE_* or TEST_POSTGRES_DSN credentials for live pgvector batch test."
        )

    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "postgres")
    monkeypatch.setenv("SUPABASE_URL", url)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", key)
    monkeypatch.setenv("SUPABASE_DB_URL", dsn)
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "768")

    import hashlib
    import requests
    from backend import postgres_status_store, private_assets
    from backend.auth import AuthenticatedCaller, verify_access_token
    from backend.identifiers import normalize_doi
    from backend.postgres_vector_store import PgVectorStoreError, PostgresVectorCollection

    owner_a = str(verify_access_token(jwt_a))
    owner_b = str(verify_access_token(jwt_b))
    assert owner_a != owner_b
    caller_a = AuthenticatedCaller(user_id=owner_a, access_token=jwt_a)
    caller_b = AuthenticatedCaller(user_id=owner_b, access_token=jwt_b)

    run_tag = uuid.uuid4().hex[:12]
    paper_id: str | None = None
    collection = PostgresVectorCollection(
        embedding_model="gemini-embedding-001",
        embedding_dimension=768,
        schema_version="8c3.v1",
    )

    def _vec(seed_idx: int) -> list[float]:
        v = [0.0] * 768
        v[seed_idx % 768] = 1.0
        return v

    def _meta(pid: str, gen_id: str, gen_seq: int, chunk_id: str, idx: int, *, section: str = "Methods", page: int = 1) -> dict:
        return {
            "owner_id": owner_a,
            "paper_uuid": pid,
            "paper_id": pid,
            "generation_id": gen_id,
            "generation_seq": gen_seq,
            "chunk_id": chunk_id,
            "chunk_index": idx,
            "embedding_model": "gemini-embedding-001",
            "embedding_dimension": 768,
            "chunker_version": "section.v1",
            "content_fingerprint": f"cf-{run_tag}",
            "text_fingerprint": f"tf-{run_tag}-{idx}",
            "metadata_fingerprint": f"mf-{run_tag}",
            "title": f"Live pgvector Batch {run_tag}",
            "section": section,
            "page": page,
        }

    gen_published = f"gen-pub-{run_tag}"
    gen_failed = f"gen-fail-{run_tag}"
    gen_large = f"gen-large-{run_tag}"
    cleanup_error: Exception | None = None
    try:
        doi = normalize_doi(f"10.99999/rg-pgv-batch-{run_tag}")
        created = paper_identity.resolve_or_create_paper(
            access_token=jwt_a,
            identifiers=[doi],
            paper=paper_identity.PaperMetadataInput(
                title=f"Live pgvector Batch {run_tag}",
                source_provider="manual_upload",
            ),
        )
        paper_id = str(created.paper_id)

        # 1. Single-row insert + metadata persistence
        single_id = f"{owner_a}:{paper_id}:{gen_published}:c0"
        collection.upsert(
            ids=[single_id],
            documents=["Initial single-row chunk."],
            metadatas=[_meta(paper_id, gen_published, 1, "c0", 0, section="Introduction", page=2)],
            embeddings=[_vec(0)],
        )

        # 2. Multi-row batch insert + duplicate upsert on c0
        batch_ids = [
            single_id,
            f"{owner_a}:{paper_id}:{gen_published}:c1",
            f"{owner_a}:{paper_id}:{gen_published}:c2",
        ]
        collection.upsert(
            ids=batch_ids,
            documents=["Updated c0 chunk.", "Batch chunk c1.", "Batch chunk c2."],
            metadatas=[
                _meta(paper_id, gen_published, 1, "c0", 0, section="Introduction", page=2),
                _meta(paper_id, gen_published, 1, "c1", 1, section="Results", page=4),
                _meta(paper_id, gen_published, 1, "c2", 2, section="Discussion", page=6),
            ],
            embeddings=[_vec(0), _vec(1), _vec(2)],
        )
        got_pub = collection.get(
            where={"$and": [{"owner_id": owner_a}, {"paper_uuid": paper_id}, {"generation_id": gen_published}]},
            include=["documents", "metadatas"],
        )
        assert len(got_pub["ids"]) == 3
        by_id = dict(zip(got_pub["ids"], zip(got_pub["documents"], got_pub["metadatas"])))
        assert by_id[single_id][0] == "Updated c0 chunk."
        assert by_id[single_id][1]["section"] == "Introduction"
        assert by_id[single_id][1]["page"] == 2

        # 2b. Create an owner-scoped public.paper_assets record and record its publication pointer
        asset_checksum = hashlib.sha256(f"rg-batch-test-{run_tag}".encode("utf-8")).hexdigest()
        created_asset = private_assets.create_paper_asset_record(
            caller_a,
            paper_id=paper_id,
            storage_path=private_assets.build_private_storage_path(owner_a, paper_id),
            file_name=f"batch-{run_tag}.pdf",
            byte_size=1024,
            checksum_sha256=asset_checksum,
            version_number=1,
            processing_status="uploaded",
        )
        promoted_asset = private_assets.update_paper_asset_status(
            caller_a,
            created_asset.asset_id,
            processing_status="indexed",
            published_generation_id=gen_published,
            clear_error=True,
        )
        assert promoted_asset is not None
        before_asset = private_assets.get_latest_paper_asset(caller_a, paper_id)
        assert before_asset is not None
        assert before_asset.asset_id == created_asset.asset_id
        assert before_asset.processing_status == "indexed"
        assert before_asset.published_generation_id == gen_published
        assert private_assets.get_latest_paper_asset(caller_b, paper_id) is None

        # 3. Invalid row in a batch (dimension mismatch) must fail and leave zero rows for gen_failed
        with pytest.raises(PgVectorStoreError, match="dimension mismatch"):
            collection.upsert(
                ids=[
                    f"{owner_a}:{paper_id}:{gen_failed}:ok",
                    f"{owner_a}:{paper_id}:{gen_failed}:bad",
                ],
                documents=["Should not commit.", "Invalid dim."],
                metadatas=[
                    _meta(paper_id, gen_failed, 2, "ok", 0),
                    _meta(paper_id, gen_failed, 2, "bad", 1),
                ],
                embeddings=[_vec(0), [0.1] * 767],
            )
        got_fail = collection.get(
            where={"$and": [{"owner_id": owner_a}, {"paper_uuid": paper_id}, {"generation_id": gen_failed}]},
        )
        assert got_fail["ids"] == []

        # 3b. Genuine PostgreSQL UniqueViolation mid-batch through PostgresVectorCollection.upsert()
        # Row 0 & Row 1 pass all Python validation and insert into gen_failed.
        # Row 2 uses a distinct PK (gen_failed, 'dup_record') so ON CONFLICT (owner_id, paper_uuid,
        # generation_id, chunk_id) does NOT match, but reuses single_id (already owned by
        # gen_published:c0) which triggers PostgreSQL's UNIQUE constraint on record_id.
        import psycopg

        with pytest.raises(psycopg.errors.UniqueViolation):
            collection.upsert(
                ids=[
                    f"{owner_a}:{paper_id}:{gen_failed}:ok0",
                    f"{owner_a}:{paper_id}:{gen_failed}:ok1",
                    single_id,
                ],
                documents=[
                    "Must roll back row 0.",
                    "Must roll back row 1.",
                    "Triggers genuine Postgres UNIQUE(record_id) violation.",
                ],
                metadatas=[
                    _meta(paper_id, gen_failed, 2, "ok0", 0),
                    _meta(paper_id, gen_failed, 2, "ok1", 1),
                    _meta(paper_id, gen_failed, 2, "dup_record", 2),
                ],
                embeddings=[_vec(0), _vec(1), _vec(2)],
            )
        got_constraint_fail = collection.get(
            where={"$and": [{"owner_id": owner_a}, {"paper_uuid": paper_id}, {"generation_id": gen_failed}]},
        )
        assert got_constraint_fail["ids"] == []

        # 3c. Explicit SQL transaction rollback inside write_transaction() using exact migration columns
        from backend import postgres_status_store as _pg_db
        with pytest.raises(RuntimeError, match="forced mid-batch rollback"):
            with _pg_db.write_transaction() as tx:
                tx.execute(
                    "INSERT INTO app_private.paper_chunks ("
                    "owner_id, paper_uuid, generation_id, generation_seq, record_id, chunk_id, "
                    "chunk_index, content, embedding, embedding_model, embedding_dimension, chunker_version, "
                    "content_fingerprint, text_fingerprint, metadata_fingerprint, metadata"
                    ") VALUES ("
                    "?, ?, ?, ?, ?, ?, ?, ?, ?::extensions.vector, ?, ?, ?, ?, ?, ?, ?::jsonb"
                    ")",
                    (
                        owner_a,
                        paper_id,
                        gen_failed,
                        2,
                        f"{owner_a}:{paper_id}:{gen_failed}:txrow",
                        "txrow",
                        0,
                        "Should roll back.",
                        "[" + ",".join(str(x) for x in _vec(0)) + "]",
                        "gemini-embedding-001",
                        768,
                        "section.v1",
                        f"cf-{run_tag}",
                        f"tf-{run_tag}-tx",
                        f"mf-{run_tag}",
                        '{"section":"Rollback","page":1}',
                    ),
                )
                raise RuntimeError("forced mid-batch rollback")
        got_tx_fail = collection.get(
            where={"$and": [{"owner_id": owner_a}, {"paper_uuid": paper_id}, {"generation_id": gen_failed}]},
        )
        assert got_tx_fail["ids"] == []

        # 4. Published generation remains completely intact with original content & metadata
        got_pub_after = collection.get(
            where={"$and": [{"owner_id": owner_a}, {"paper_uuid": paper_id}, {"generation_id": gen_published}]},
            include=["documents", "metadatas"],
        )
        assert sorted(got_pub_after["ids"]) == sorted(batch_ids)
        after_by_id = dict(zip(got_pub_after["ids"], zip(got_pub_after["documents"], got_pub_after["metadatas"])))
        assert after_by_id[single_id][0] == "Updated c0 chunk."
        assert after_by_id[single_id][1]["section"] == "Introduction"
        assert after_by_id[single_id][1]["page"] == 2

        # 4b. Verify publication pointer and status on public.paper_assets are unchanged
        after_asset = private_assets.get_latest_paper_asset(caller_a, paper_id)
        assert after_asset is not None
        assert after_asset.asset_id == before_asset.asset_id
        assert after_asset.published_generation_id == gen_published
        assert after_asset.published_generation_id != gen_failed
        assert after_asset.processing_status == before_asset.processing_status == "indexed"
        assert after_asset.error_message == before_asset.error_message
        assert private_assets.get_latest_paper_asset(caller_b, paper_id) is None

        # 5. Large batch (60 rows) + two-owner isolation
        large_n = 60
        large_ids = [f"{owner_a}:{paper_id}:{gen_large}:l{i}" for i in range(large_n)]
        collection.upsert(
            ids=large_ids,
            documents=[f"Large batch row {i}" for i in range(large_n)],
            metadatas=[_meta(paper_id, gen_large, 3, f"l{i}", i, section="Appendix", page=(i % 10) + 1) for i in range(large_n)],
            embeddings=[_vec(i) for i in range(large_n)],
        )
        got_large_a = collection.get(
            where={"$and": [{"owner_id": owner_a}, {"paper_uuid": paper_id}, {"generation_id": gen_large}]},
        )
        assert len(got_large_a["ids"]) == large_n
        got_large_b = collection.get(
            where={"$and": [{"owner_id": owner_b}, {"paper_uuid": paper_id}, {"generation_id": gen_large}]},
        )
        assert got_large_b["ids"] == []

        # Clean up test chunks explicitly
        for gid in (gen_published, gen_large):
            collection.delete(
                where={"$and": [{"owner_id": owner_a}, {"paper_uuid": paper_id}, {"generation_id": gid}]}
            )
    finally:
        if paper_id is not None:
            try:
                res = requests.delete(
                    f"{url}/rest/v1/papers",
                    params={"id": f"eq.{paper_id}"},
                    headers={
                        "apikey": key,
                        "Authorization": f"Bearer {jwt_a}",
                    },
                    timeout=10,
                )
                if res.status_code not in (200, 204):
                    raise AssertionError(
                        f"Cleanup DELETE /rest/v1/papers failed with HTTP {res.status_code}."
                    )
            except Exception as exc:
                cleanup_error = exc
        postgres_status_store.close_pool()
        if cleanup_error is not None:
            raise cleanup_error


@pytest.mark.skipif(
    not (
        has_live_staging_supabase()
        and bool(
            (
                os.getenv("TEST_SUPABASE_SECRET_KEY", "").strip()
                or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
            )
        )
    )
    and not _strict_live_mode(),
    reason="Live staging TEST_SUPABASE_* and TEST_SUPABASE_SECRET_KEY are not configured.",
)
def test_live_staging_research_activity_write_read_delete_and_isolation(monkeypatch):
    """Verify real staging activity writes via modern secret key, owner enforcement, and cleanup."""
    target = staging_preflight.verify_non_production_staging_target(
        require_allowlist=True,
        require_dsn=True,
    )
    if not target.get("verified_non_production"):
        pytest.fail(
            f"Refusing live activity write test against an unverified target: {target.get('reason')}"
        )

    url = os.environ.get("TEST_SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("TEST_SUPABASE_PUBLISHABLE_KEY", "").strip()
    jwt_a = os.environ.get("TEST_SUPABASE_USER_A_JWT", "").strip()
    jwt_b = os.environ.get("TEST_SUPABASE_USER_B_JWT", "").strip()
    secret_key = (
        os.environ.get("TEST_SUPABASE_SECRET_KEY", "").strip()
        or os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    )
    if not (url.startswith("https://") and key and jwt_a and jwt_b and secret_key):
        pytest.fail(
            "Incomplete TEST_SUPABASE_* or TEST_SUPABASE_SECRET_KEY credentials for live activity write test."
        )

    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("SUPABASE_URL", url)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", key)
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", secret_key)

    from backend.auth import AuthenticatedCaller, verify_access_token

    owner_a = str(verify_access_token(jwt_a))
    owner_b = str(verify_access_token(jwt_b))
    assert owner_a != owner_b, "Staging test users A and B must be distinct."
    caller_a = AuthenticatedCaller(user_id=owner_a, access_token=jwt_a)
    caller_b = AuthenticatedCaller(user_id=owner_b, access_token=jwt_b)

    run_tag = uuid.uuid4().hex[:12]
    event_id: str | None = None
    cleanup_error: Exception | None = None
    try:
        # Attempt to spoof owner_id=owner_b; record_research_activity must enforce caller_a's owner_id.
        created = paper_identity.record_research_activity(
            caller_a,
            {
                "owner_id": owner_b,
                "event_type": "search_executed",
                "category": "search",
                "title": f"Staging Activity Verification {run_tag}",
                "status": "completed",
                "metadata": {"source": "staging_verification", "run_tag": run_tag},
                "idempotency_key": f"rg-staging-activity-{run_tag}",
            },
        )
        assert created is not None
        event_id = str(created["id"])
        assert created["owner_id"] == owner_a
        assert created["owner_id"] != owner_b

        # Caller A reads the persisted event through the caller-scoped RLS read path.
        events_a = paper_identity.list_research_activity(caller_a, limit=50)
        assert any(str(row.get("id")) == event_id for row in events_a)

        # Caller B must never see Caller A's activity event.
        events_b = paper_identity.list_research_activity(caller_b, limit=50)
        assert not any(str(row.get("id")) == event_id for row in events_b)
    finally:
        if event_id is not None:
            try:
                deleted = paper_identity.delete_research_activity(caller_a, event_id)
                assert deleted == 1, f"Expected 1 deleted activity event, got {deleted}."
                remaining_a = paper_identity.list_research_activity(caller_a, limit=50)
                assert not any(str(row.get("id")) == event_id for row in remaining_a)
            except Exception as exc:
                cleanup_error = exc
        if cleanup_error is not None:
            raise cleanup_error
