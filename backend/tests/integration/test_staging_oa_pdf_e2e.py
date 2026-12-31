"""Opt-in authenticated FastAPI E2E staging validation for PR #19 (OA PDF retrieval & recovery).

Executes the real FastAPI app (middleware, Supabase JWT auth, rate limiter,
identity RPCs, Postgres ingestion status store, BackgroundTasks, real external
HTTPS PDF retrieval, real pypdf extraction, real Gemini 768-dim embeddings,
real staging pgvector storage, real staging Neo4j graph persistence, and real
two-user RLS/ownership isolation) strictly against the dedicated non-production
staging Supabase project (``eeipjpnxbqjbgmqlxpxp``).

Gated behind ``RG_RUN_OA_PDF_E2E_STAGING=1`` so deterministic CI never touches
staging services or external networks.
"""
from __future__ import annotations

import os
import uuid

from fastapi.testclient import TestClient
import pytest
import requests

from backend import main, paper_identity, pipeline, postgres_status_store, staging_preflight
from backend.auth import verify_access_token
from backend.tests.integration.conftest import (
    has_live_staging_ai,
    has_live_staging_neo4j,
    has_live_staging_supabase,
)

_EXPECTED_STAGING_PROJECT_REF = "eeipjpnxbqjbgmqlxpxp"
_E2E_ENABLED = os.getenv("RG_RUN_OA_PDF_E2E_STAGING", "").strip().lower() in {"1", "true", "yes"}
_REAL_NEURIPS_OA_PDF_URL = (
    "https://proceedings.neurips.cc/paper_files/paper/2017/file/3f5ee243547dee91fbd053c1c4a845aa-Paper.pdf"
)
_REAL_PMLR_OA_PDF_URL = "https://proceedings.mlr.press/v48/gal16.pdf"

pytestmark = pytest.mark.skipif(
    not _E2E_ENABLED,
    reason="[SKIPPED - OPT-IN STAGING E2E] Set RG_RUN_OA_PDF_E2E_STAGING=1 to run authenticated FastAPI OA PDF E2E staging suite.",
)


def _require_staging_target() -> None:
    target = staging_preflight.verify_non_production_staging_target(
        require_allowlist=True,
        require_dsn=True,
    )
    if not target.get("verified_non_production"):
        pytest.fail(f"SAFETY BLOCK: unverified staging target: {target.get('reason')}")
    supabase_url = os.environ.get("TEST_SUPABASE_URL", "").strip()
    if _EXPECTED_STAGING_PROJECT_REF not in supabase_url:
        pytest.fail(
            f"SAFETY BLOCK: TEST_SUPABASE_URL must target dedicated staging project {_EXPECTED_STAGING_PROJECT_REF}."
        )
    if not has_live_staging_supabase():
        pytest.fail("TEST_SUPABASE_* credentials are required for OA PDF E2E staging validation.")
    if not os.getenv("TEST_POSTGRES_DSN", "").strip():
        pytest.fail("TEST_POSTGRES_DSN is required for OA PDF E2E staging validation.")
    if not has_live_staging_ai():
        pytest.fail("GEMINI_API_KEY is required for OA PDF E2E staging validation.")
    if not has_live_staging_neo4j():
        pytest.fail("TEST_NEO4J_* credentials are required for OA PDF E2E staging validation.")


def _cleanup_supabase_paper(supabase_url: str, publishable_key: str, jwt_a: str, paper_id: str) -> None:
    res = requests.delete(
        f"{supabase_url}/rest/v1/papers",
        params={"id": f"eq.{paper_id}"},
        headers={"apikey": publishable_key, "Authorization": f"Bearer {jwt_a}"},
        timeout=15,
    )
    if res.status_code not in (200, 204):
        raise AssertionError(f"Cleanup DELETE /rest/v1/papers?id=eq.{paper_id} returned HTTP {res.status_code}")


def test_live_staging_authenticated_fastapi_oa_pdf_recovery_and_isolation_e2e(monkeypatch):
    _require_staging_target()

    supabase_url = os.environ["TEST_SUPABASE_URL"].strip().rstrip("/")
    publishable_key = os.environ["TEST_SUPABASE_PUBLISHABLE_KEY"].strip()
    jwt_a = os.environ["TEST_SUPABASE_USER_A_JWT"].strip()
    jwt_b = os.environ["TEST_SUPABASE_USER_B_JWT"].strip()
    dsn = os.environ["TEST_POSTGRES_DSN"].strip()
    neo4j_uri = os.environ["TEST_NEO4J_URI"].strip()
    neo4j_user = os.environ["TEST_NEO4J_USER"].strip()
    neo4j_password = os.environ["TEST_NEO4J_PASSWORD"].strip()

    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "postgres")
    monkeypatch.setenv("SUPABASE_URL", supabase_url)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", publishable_key)
    monkeypatch.setenv("SUPABASE_DB_URL", dsn)
    monkeypatch.setenv("NEO4J_URI", neo4j_uri)
    monkeypatch.setenv("NEO4J_USERNAME", neo4j_user)
    monkeypatch.setenv("NEO4J_PASSWORD", neo4j_password)
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSION", "768")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")

    owner_a = str(verify_access_token(jwt_a))
    owner_b = str(verify_access_token(jwt_b))
    assert owner_a != owner_b, "Staging test users A and B must be distinct."

    headers_a = {"Authorization": f"Bearer {jwt_a}"}
    headers_b = {"Authorization": f"Bearer {jwt_b}"}

    tag = uuid.uuid4().hex[:10]
    rec_doi = f"10.99999/rg-oa-e2e-rec-{tag}"
    abs_doi = f"10.99999/rg-oa-e2e-abs-{tag}"
    dead_primary_rec = f"https://proceedings.mlr.press/v48/rg-e2e-missing-rec-{tag}.pdf"
    dead_primary_abs = f"https://proceedings.mlr.press/v48/rg-e2e-missing-abs-{tag}.pdf"

    rec_meta = {
        "id": f"https://doi.org/{rec_doi}",
        "title": f"Attention Is All You Need Staging Recovery {tag}",
        "authors": [{"name": "Ashish Vaswani"}, {"name": "Noam Shazeer"}],
        "year": 2017,
        "venue": "NeurIPS",
        "doi": rec_doi,
        "abstract": (
            "The dominant sequence transduction models are based on complex recurrent or "
            "convolutional neural networks. We propose the Transformer, based solely on attention mechanisms."
        ),
        "source": "OpenAlex",
        "source_url": f"https://doi.org/{rec_doi}",
        "landing_page_url": "https://proceedings.neurips.cc/paper/2017/hash/3f5ee243547dee91fbd053c1c4a845aa-Abstract.html",
        "open_access": True,
        "access_type": "open_access_pdf",
        # Deliberately dead real-host HTTPS URL returning HTTP 404 to prove real alternate recovery.
        "pdf_url": dead_primary_rec,
        "oa_locations": [
            {
                "pdf_url": _REAL_NEURIPS_OA_PDF_URL,
                "landing_page_url": "https://proceedings.neurips.cc/paper/2017/hash/3f5ee243547dee91fbd053c1c4a845aa-Abstract.html",
                "source_name": "NeurIPS Proceedings",
                "is_repository": True,
            }
        ],
    }

    abs_meta = {
        "id": f"https://doi.org/{abs_doi}",
        "title": f"Dropout Bayesian Approximation Staging Upgrade {tag}",
        "authors": [{"name": "Yarin Gal"}, {"name": "Zoubin Ghahramani"}],
        "year": 2016,
        "venue": "ICML",
        "doi": abs_doi,
        "abstract": (
            "Deep learning tools have gained tremendous attention in applied machine learning. "
            "We cast dropout training in deep neural networks as approximate Bayesian inference "
            "in deep Gaussian processes, obtaining model uncertainty estimates without changing models."
        ),
        "source": "OpenAlex",
        "source_url": f"https://doi.org/{abs_doi}",
        "landing_page_url": "https://proceedings.mlr.press/v48/gal16.html",
        "open_access": True,
        "access_type": "open_access_pdf",
        # Guaranteed HTTP 404 with NO alternate pdf_url so ingestion falls back to abstract_only.
        "pdf_url": dead_primary_abs,
        "oa_locations": [],
    }

    original_get_paper_metadata = main.get_paper_metadata

    def _metadata_router(identifier: str):
        low = str(identifier or "").strip().lower()
        if rec_doi.lower() in low:
            return dict(rec_meta)
        if abs_doi.lower() in low:
            return dict(abs_meta)
        return original_get_paper_metadata(identifier)

    monkeypatch.setattr(main, "get_paper_metadata", _metadata_router)

    workspace_id: str | None = None
    created_paper_ids: list[str] = []
    cleanup_errors: list[str] = []

    try:
        # Scenario 1: Start the real FastAPI app (lifespan opens Postgres pool & verifies staging config).
        with TestClient(main.app) as client:
            health = client.get("/api/health/ready")
            assert health.status_code == 200, f"/api/health/ready returned {health.status_code}: {health.text}"
            print(f"[E2E-S1] /api/health/ready -> {health.status_code}")

            # Scenario 2: Unauthenticated rejection + User A auth check.
            unauth = client.get("/api/papers")
            assert unauth.status_code == 401, f"Expected 401 unauthenticated, got {unauth.status_code}"
            ws_resp = client.post(
                "/api/workspaces",
                headers=headers_a,
                json={"name": f"OA-PDF-E2E-{tag}", "description": "Temporary PR #19 staging E2E workspace"},
            )
            assert ws_resp.status_code == 201, f"Workspace create failed: {ws_resp.status_code} {ws_resp.text}"
            workspace_id = ws_resp.json()["id"]
            print(f"[E2E-S2] User A authenticated; created temp workspace {workspace_id}")

            # Scenario 3: Retrieve a real known Open Access paper metadata record (read-only).
            oa_lookup = client.get("/api/paper", params={"id": "2512.09492"}, headers=headers_a)
            assert oa_lookup.status_code == 200, f"GET /api/paper?id=2512.09492 failed: {oa_lookup.status_code} {oa_lookup.text}"
            oa_payload = oa_lookup.json()
            assert "statespace" in str(oa_payload.get("title", "")).lower()
            print(f"[E2E-S3] Known OA paper lookup OK: {oa_payload.get('title')}")

            # Scenarios 4, 5, 6: Primary PDF 404 -> real alternate OA recovery -> real ingestion (pypdf + Gemini + pgvector + Neo4j).
            ingest_rec = client.post("/api/papers/ingest", headers=headers_a, json={"paper_id": rec_doi})
            assert ingest_rec.status_code == 202, f"Ingest recovery failed: {ingest_rec.status_code} {ingest_rec.text}"
            rec_paper_id = str(ingest_rec.json().get("canonical_paper_id") or ingest_rec.json().get("paper_id") or "")
            assert rec_paper_id
            created_paper_ids.append(rec_paper_id)

            # Attach recovered paper to User A's temp workspace.
            attach_resp = client.post(
                f"/api/workspaces/{workspace_id}/papers",
                headers=headers_a,
                json={"paper_id": rec_paper_id},
            )
            assert attach_resp.status_code == 201, f"Attach paper failed: {attach_resp.status_code} {attach_resp.text}"

            rec_status_resp = client.get(f"/api/papers/{rec_paper_id}/status", headers=headers_a)
            assert rec_status_resp.status_code == 200
            rec_status = rec_status_resp.json()
            print(
                "[E2E-S4/5/6] Recovered status:",
                {
                    "status": rec_status.get("status"),
                    "vector_ready": rec_status.get("vector_ready"),
                    "graph_ready": rec_status.get("graph_ready"),
                    "full_text_ready": rec_status.get("full_text_ready"),
                    "indexed_scope": rec_status.get("indexed_scope"),
                    "recovered_from_alternate": rec_status.get("recovered_from_alternate"),
                    "winning_provider": rec_status.get("winning_provider"),
                },
            )
            assert rec_status.get("status") == "ready", rec_status
            assert rec_status.get("vector_ready") is True, rec_status
            assert rec_status.get("full_text_ready") is True, rec_status
            assert rec_status.get("indexed_scope") == "full_text", rec_status
            assert rec_status.get("recovered_from_alternate") is True, rec_status
            assert rec_status.get("winning_provider") == "NeurIPS Proceedings", rec_status

            chunks_rec = client.get(f"/api/papers/{rec_paper_id}/chunks", headers=headers_a, params={"limit": 50})
            assert chunks_rec.status_code == 200
            rec_chunk_list = chunks_rec.json().get("chunks", [])
            assert len(rec_chunk_list) >= 3, f"Expected full-text chunks persisted in pgvector, got {len(rec_chunk_list)}"

            graph_rec = client.get(f"/api/graph/paper/{rec_paper_id}", headers=headers_a)
            assert graph_rec.status_code == 200
            graph_payload = graph_rec.json()
            print(
                "[E2E-S6] Graph read-after-write:",
                {
                    "indexed": graph_payload.get("indexed"),
                    "graph_consistent": graph_payload.get("graph_consistent"),
                    "nodes": len(graph_payload.get("nodes", [])),
                    "edges": len(graph_payload.get("edges", [])),
                    "graph_ready": rec_status.get("graph_ready"),
                },
            )
            if rec_status.get("graph_ready") is True:
                assert graph_payload.get("indexed") is True
                assert graph_payload.get("graph_consistent") is True

            # Scenario 7: All PDF sources fail (real 404, no alternates) -> graceful abstract_only fallback.
            ingest_abs = client.post("/api/papers/ingest", headers=headers_a, json={"paper_id": abs_doi})
            assert ingest_abs.status_code == 202, f"Abstract fallback ingest failed: {ingest_abs.status_code} {ingest_abs.text}"
            abs_paper_id = str(ingest_abs.json().get("canonical_paper_id") or ingest_abs.json().get("paper_id") or "")
            assert abs_paper_id
            assert abs_paper_id != rec_paper_id
            created_paper_ids.append(abs_paper_id)

            abs_status_resp = client.get(f"/api/papers/{abs_paper_id}/status", headers=headers_a)
            assert abs_status_resp.status_code == 200
            abs_status = abs_status_resp.json()
            print(
                "[E2E-S7] Abstract-only fallback status:",
                {
                    "status": abs_status.get("status"),
                    "vector_ready": abs_status.get("vector_ready"),
                    "full_text_ready": abs_status.get("full_text_ready"),
                    "indexed_scope": abs_status.get("indexed_scope"),
                    "retrieval_status": abs_status.get("retrieval_status"),
                    "source_article_url": abs_status.get("source_article_url"),
                },
            )
            assert abs_status.get("status") == "abstract_only", abs_status
            assert abs_status.get("vector_ready") is True, abs_status
            assert abs_status.get("full_text_ready") is False, abs_status
            assert abs_status.get("indexed_scope") == "abstract_only", abs_status

            # Scenario 8: Retry SAME canonical paper UUID with preferred_source_url -> upgrades to full_text with ZERO duplicates.
            upgrade_resp = client.post(
                "/api/papers/ingest",
                headers=headers_a,
                json={"paper_id": abs_paper_id, "preferred_source_url": _REAL_PMLR_OA_PDF_URL},
            )
            assert upgrade_resp.status_code == 202, f"Upgrade ingest failed: {upgrade_resp.status_code} {upgrade_resp.text}"
            upgraded_id = str(upgrade_resp.json().get("canonical_paper_id") or upgrade_resp.json().get("paper_id") or "")
            assert upgraded_id == abs_paper_id, f"Expected same canonical paper UUID {abs_paper_id}, got {upgraded_id}"

            upgraded_status_resp = client.get(f"/api/papers/{abs_paper_id}/status", headers=headers_a)
            assert upgraded_status_resp.status_code == 200
            upgraded_status = upgraded_status_resp.json()
            print(
                "[E2E-S8] Upgraded full-text status:",
                {
                    "status": upgraded_status.get("status"),
                    "vector_ready": upgraded_status.get("vector_ready"),
                    "graph_ready": upgraded_status.get("graph_ready"),
                    "full_text_ready": upgraded_status.get("full_text_ready"),
                    "indexed_scope": upgraded_status.get("indexed_scope"),
                    "winning_provider": upgraded_status.get("winning_provider"),
                },
            )
            assert upgraded_status.get("status") == "ready", upgraded_status
            assert upgraded_status.get("vector_ready") is True, upgraded_status
            assert upgraded_status.get("full_text_ready") is True, upgraded_status
            assert upgraded_status.get("indexed_scope") == "full_text", upgraded_status

            chunks_up = client.get(f"/api/papers/{abs_paper_id}/chunks", headers=headers_a, params={"limit": 50})
            assert chunks_up.status_code == 200
            assert len(chunks_up.json().get("chunks", [])) >= 3

            # Verify zero duplicate paper records in User A's library.
            papers_a = client.get("/api/papers", headers=headers_a, params={"limit": 500})
            assert papers_a.status_code == 200
            all_a = papers_a.json().get("papers", [])
            matching_abs = [p for p in all_a if p.get("id") == abs_paper_id or p.get("doi") == abs_doi]
            matching_rec = [p for p in all_a if p.get("id") == rec_paper_id or p.get("doi") == rec_doi]
            assert len(matching_abs) == 1, f"Duplicate canonical paper detected for {abs_doi}: {matching_abs}"
            assert len(matching_rec) == 1, f"Duplicate canonical paper detected for {rec_doi}: {matching_rec}"
            print(f"[E2E-S8] Duplicate check passed (abs={len(matching_abs)}, rec={len(matching_rec)})")

            # Scenario 9: User B cannot access User A's workspace, paper status, chunks, graph, or paper list.
            assert client.get(f"/api/workspaces/{workspace_id}/organizer", headers=headers_b).status_code == 404
            assert client.get(f"/api/workspaces/{workspace_id}/papers", headers=headers_b).status_code == 404
            assert client.get(f"/api/papers/{rec_paper_id}/status", headers=headers_b).status_code == 404
            assert client.get(f"/api/papers/{rec_paper_id}/chunks", headers=headers_b).status_code == 404
            assert client.get(f"/api/graph/paper/{rec_paper_id}", headers=headers_b).status_code == 404
            assert client.get(f"/api/papers/{abs_paper_id}/status", headers=headers_b).status_code == 404
            papers_b = client.get("/api/papers", headers=headers_b, params={"limit": 500})
            assert papers_b.status_code == 200
            ids_b = {p.get("id") for p in papers_b.json().get("papers", [])}
            assert rec_paper_id not in ids_b
            assert abs_paper_id not in ids_b
            print("[E2E-S9] User B isolation verified (all User A workspace/paper/chunk/graph routes denied with 404)")
    finally:
        # Clean up User A's temporary workspace and paper indexes/rows strictly.
        caller_a = paper_identity.AuthenticatedCaller(user_id=owner_a, access_token=jwt_a)
        if workspace_id is not None:
            try:
                paper_identity.delete_owned_workspace(caller_a, workspace_id)
            except Exception as exc:
                cleanup_errors.append(f"workspace {workspace_id}: {exc}")

        for pid in created_paper_ids:
            try:
                pipeline.purge_paper_index_data(owner_a, pid)
            except Exception as exc:
                cleanup_errors.append(f"purge_index {pid}: {exc}")
            try:
                _cleanup_supabase_paper(supabase_url, publishable_key, jwt_a, pid)
            except Exception as exc:
                cleanup_errors.append(f"delete_paper {pid}: {exc}")

        postgres_status_store.close_pool()
        if cleanup_errors:
            raise AssertionError("Staging E2E cleanup failed: " + "; ".join(cleanup_errors))
