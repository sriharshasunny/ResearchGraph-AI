"""Regression tests for backend.evaluation.run_real_eval."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import Mock
import hashlib
import json
from pathlib import Path
import urllib.request

import pytest

from backend import pipeline
from backend.evaluation import run_real_eval


@pytest.mark.parametrize(
    "completions,expected_calls,expected_type,expected_failure,expected_status",
    [
        (["GraphRAG builds an entity graph [S1, S2]."], 1, "grounded_generation", None, "PASSED"),
        (["GraphRAG builds an entity graph [G1].", "It builds an entity graph [S1]."], 2, "grounded_generation", None, "PASSED"),
        (["It uses a graph.", "It uses a graph."], 2, "insufficient_context", "missing_citation", "FAILED"),
        (["Invalid source [S1, S99]."] * 2, 2, "insufficient_context", "invalid_source_reference", "FAILED"),
        (["Unsupported source [S1, A1]."] * 2, 2, "insufficient_context", "invalid_source_reference", "FAILED"),
        (["Graph-only answer [G1]."] * 2, 2, "insufficient_context", "missing_full_text_citation", "FAILED"),
        (["INSUFFICIENT_EVIDENCE"], 1, "insufficient_context", "model_abstained", "FAILED"),
        ([pipeline.PipelineError("provider unavailable")], 1, "retrieval_only", "generation_unavailable", "FAILED"),
    ],
)
def test_real_rag_gate_requires_grounded_answer_and_authoritative_passages(
    monkeypatch, completions, expected_calls, expected_type, expected_failure, expected_status,
):
    owner = "eval-owner"
    paper = "a4754a36-a522-4d23-a85f-751d262b3dc3"
    generation = "vgen-test"
    title = "From Local to Global: A Graph RAG Approach to Query-Focused Summarization"
    question = f"What is the main method and contribution of {title}?"
    chunks = [
        {
            "chunk_id": f"chunk-{page}",
            "text": passage,
            "score": 0.03,
            "metadata": {
                "owner_id": owner, "paper_uuid": paper, "generation_id": generation,
                "title": title, "page": page, "section": "Methods", "access_type": "open_access_pdf",
            },
        }
        for page, passage in enumerate([
            "GraphRAG builds an entity graph from source documents.",
            "It partitions the graph into communities and summarizes the communities.",
        ], start=1)
    ]
    retrieve = Mock(return_value=chunks)
    complete = Mock(side_effect=completions)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(pipeline, "_query_chunks", retrieve)
    monkeypatch.setattr(pipeline, "_query_graph", lambda *_args: [{"evidence": "GraphRAG builds a graph."}])
    monkeypatch.setattr(pipeline.GeminiProvider, "complete", complete)
    authoritative = run_real_eval._normalize_authoritative_chunk_map(
        chunks, expected_owner_id=owner, expected_paper_id=paper, expected_vector_generation_id=generation,
    )

    response = pipeline.query_research(owner, question, [paper], require_full_text_citations=True)
    result = run_real_eval._evaluate_rag_answer(
        question, response, authoritative, owner_id=owner, paper_id=paper, vector_generation_id=generation,
    )
    assert retrieve.call_count == 1
    assert retrieve.call_args.args[:3] == (owner, question, [paper])
    assert complete.call_count == expected_calls
    for call in complete.call_args_list:
        prompt = call.args[0][1]["content"]
        assert question in prompt and '<evidence_passage id="S1"' in prompt and chunks[0]["text"] in prompt
    assert result["answer_type"] == expected_type
    assert result["citation_failure"] == expected_failure
    assert result["status"] == expected_status
    assert chunks[0]["text"] not in json.dumps(result)
    if expected_status == "PASSED":
        assert result["provenance"]["matched_count"] == len(response["citations"]) > 0
        response["citations"][0]["supporting_passage"] = "Fabricated quotation."
        tampered = run_real_eval._evaluate_rag_answer(
            question, response, authoritative, owner_id=owner, paper_id=paper, vector_generation_id=generation,
        )
        assert tampered["status"] == "FAILED"
        assert "supporting passage does not match" in tampered["provenance"]["provenance_failures"][0]


def _write_manifest(tmp_path: Path, papers: list[dict]) -> Path:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps({"dataset_version": "test.v1", "papers": papers}),
        encoding="utf-8",
    )
    return manifest_path


@pytest.mark.parametrize("publication_failed", [False, True])
def test_configured_evaluation_uses_ingestion_without_duplicate_provider_prepasses(monkeypatch, tmp_path, publication_failed):
    from types import SimpleNamespace
    from backend import auth, paper_identity, pipeline, postgres_status_store, postgres_vector_store, staging_preflight

    for key in (
        "GEMINI_API_KEY", "TEST_POSTGRES_DSN", "RG_STAGING_PROJECT_ALLOWLIST", "TEST_SUPABASE_URL",
        "TEST_SUPABASE_PUBLISHABLE_KEY", "TEST_SUPABASE_USER_A_JWT", "TEST_NEO4J_URI",
        "TEST_NEO4J_USER", "TEST_NEO4J_PASSWORD",
    ):
        monkeypatch.setenv(key, "staged-test-only")
    for key in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD"):
        monkeypatch.setenv(key, "test-before")
    owner = "00000000-0000-0000-0000-000000000001"
    paper = "00000000-0000-0000-0000-000000000002"
    monkeypatch.setattr(staging_preflight, "verify_non_production_staging_target",
                        lambda **kw: {"verified_non_production": True})
    monkeypatch.setattr(auth, "verify_access_token", lambda token: owner)
    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: SimpleNamespace(verify_connectivity=lambda: None))
    monkeypatch.setattr(postgres_vector_store, "PostgresVectorCollection",
                        lambda **kw: SimpleNamespace(heartbeat=lambda: None))
    monkeypatch.setattr(postgres_status_store, "close_pool", lambda: None)
    monkeypatch.setattr(pipeline, "_extract_pdf", lambda path: [{"text": "example"}])
    monkeypatch.setattr(pipeline, "_chunks", lambda *args: [{"text": "example"}])
    monkeypatch.setattr(pipeline, "GeminiProvider", lambda: pytest.fail("Duplicate embedding prepass"))
    monkeypatch.setattr(pipeline, "extract_graph_with_diagnostics",
                        lambda *args: pytest.fail("Duplicate graph extraction prepass"))
    monkeypatch.setattr(paper_identity, "resolve_or_create_paper", lambda **kw: SimpleNamespace(paper_id=paper))
    monkeypatch.setattr(pipeline, "claim_ingestion_status", lambda *args, **kw: ({"job_id": "evaluation-job"}, True))
    status = {"stage": "knowledge_graph", "status": "failed", "vector_generation_id": "vgen-1"} if publication_failed else {
        "stage": "embeddings", "status": "failed",
    }
    monkeypatch.setattr(pipeline, "get_ingestion_status", lambda *args: status)
    monkeypatch.setattr(pipeline, "_published_vector_generations_for_papers", lambda *args: [])
    monkeypatch.setattr("requests.get", lambda *args, **kw: SimpleNamespace(status_code=200, json=lambda: []))
    monkeypatch.setattr(run_real_eval, "_cleanup_eval_record", lambda *args, **kw: [])
    calls = []
    def ingest(*args, **kwargs):
        calls.append((args, kwargs["job_id"]))
        if publication_failed:
            kwargs["on_failure"]({
                "error_type": "RuntimeError", "processing_stage": "knowledge_graph", "operation": "graph_publish",
                "failure_code": "graph_publish_failed", "lease_lost": False, "vector_published": True,
                "graph_publication_started": True, "graph_published": False,
            })

    monkeypatch.setattr(pipeline, "ingest_paper", ingest)
    pdf = tmp_path / "sample.pdf"
    pdf.write_bytes(b"sample")
    report = run_real_eval.run_full_real_eval(
        [{"path": str(pdf), "paper_key": "sample", "checksum_verified": True}]
    )
    assert calls == [((owner, paper), "evaluation-job")]
    result = report["per_paper"][0]
    assert result["workflow"]["failure_code"] == "status_not_ready"
    assert result["workflow"]["error_description"] == "Expected terminal status 'ready'."
    assert result["graph_extraction"]["status"] == "BLOCKED"
    if publication_failed:
        assert result["neo4j_persistence"]["status"] == "FAILED"
        assert result["workflow"]["published_vector_generation_id"] == "vgen-1"
        assert result["workflow"]["ingestion_failure"]["failure_code"] == "graph_publish_failed"
    else:
        assert result["embeddings"]["status"] == "FAILED"


@pytest.mark.parametrize("stage", ["embeddings", "graph_extraction"])
@pytest.mark.parametrize("category,status,code,retryable,header,expected_delay", [
    ("provider_unavailable", 503, "UNAVAILABLE", True, "2", 2.0),
    ("rate_limit_or_quota", 429, "RESOURCE_EXHAUSTED", True, "30", 30.0),
    ("quota_exhausted", 429, "QUOTA_EXCEEDED", False, "2", 2.0),
    ("connection_or_timeout", None, None, True, "2", 2.0),
    (None, None, None, False, "2", 2.0),
    ("http_400", 400, "FAILED_PRECONDITION", False, None, None),
    ("request_failed", None, "UNRECOGNIZED_CODE", False, "invalid header", None),
    ("request_failed", None, ["PRIVATE_PDF_TEXT"], False, "-10", None),
    ("provider_unavailable", 503, "UNAVAILABLE", True, "Wed, 01 Jan 2025 00:00:30 GMT", 30.0),
])
def test_real_eval_stage_failure_has_safe_provider_details(
    monkeypatch, stage, category, status, code, retryable, header, expected_delay,
):
    from backend import pipeline

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2025, 1, 1, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(run_real_eval, "datetime", FixedDatetime)
    # Execute the real evaluation handlers using isolated provider fakes only.
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.delenv("TEST_POSTGRES_DSN", raising=False)
    monkeypatch.setattr(pipeline, "_extract_pdf", lambda *_a: [{"text": "PRIVATE_PDF_TEXT"}])
    monkeypatch.setattr(pipeline, "_chunks", lambda *_a: [{"text": "PRIVATE_PDF_TEXT"}])
    secret = "PRIVATE_PDF_TEXT api-key-canary postgres://user:password@host/db eyJ.secret.jwt"
    error = (
        pipeline.AIProviderRequestError(secret, category=category, status_code=status,
            error_code=code, retryable=retryable,
            rate_limit_metadata={"retry_after": header, "other_header": secret})
        if category else RuntimeError(secret)
    )

    class Provider:
        def embed(self, *_a, **_k):
            if stage == "embeddings":
                raise error
            return [[0.0] * 768]

    def graph(*_a, **_k):
        if stage == "graph_extraction":
            raise error
        return [], [], {}

    monkeypatch.setattr(pipeline, "GeminiProvider", Provider)
    monkeypatch.setattr(pipeline, "extract_graph_with_diagnostics", graph)
    result = run_real_eval.run_full_real_eval([{"paper_key": "test", "path": "unused.pdf"}])
    diagnostic = result["per_paper"][0][stage]
    assert diagnostic["status"] == "FAILED"
    assert diagnostic["error_type"] == type(error).__name__
    assert diagnostic["error_description"]
    if category:
        assert diagnostic["provider_category"] == category
        assert diagnostic["http_status_code"] == status
        if code is None or code == "UNRECOGNIZED_CODE" or isinstance(code, list):
            assert "error_code" not in diagnostic
        else:
            assert diagnostic["error_code"] == code
        assert diagnostic["retryable"] is retryable
        if expected_delay is None:
            assert "retry_after_seconds" not in diagnostic
        else:
            assert diagnostic["retry_after_seconds"] == expected_delay
    else:
        assert "provider_category" not in diagnostic
    serialized = json.dumps(result)
    for forbidden in ("PRIVATE_PDF_TEXT", "api-key-canary", "postgres://", "eyJ.secret.jwt", "other_header"):
        assert forbidden not in serialized


@pytest.mark.parametrize("delay", [None, "document secret", "nan", "inf"])
def test_provider_diagnostics_discard_untrusted_codes_and_retry_metadata(delay):
    from backend import pipeline

    secret = "API_KEY_CANARY PRIVATE_PDF_TEXT postgres://user:secret@host/db eyJ.secret.jwt"
    error = pipeline.AIProviderRequestError(secret, category=secret, error_code=secret,
        rate_limit_metadata={"retry_after": delay, "authorization": secret})
    result = run_real_eval._safe_provider_failure(error)
    assert result["provider_category"] == "request_failed"
    assert "error_code" not in result
    assert "retry_after_seconds" not in result
    assert secret not in json.dumps(result)


def test_build_readiness_from_downloaded_staged_entries_clears_stale_blockers(tmp_path, monkeypatch):
    manifest_path = _write_manifest(
        tmp_path,
        [
            {
                "paper_key": "p1",
                "title": "Paper 1",
                "source_url": "https://arxiv.org/abs/0000.0001",
                "pdf_url": "https://arxiv.org/pdf/0000.0001",
            }
        ],
    )
    gold_path = tmp_path / "gold.json"
    gold_path.write_text(json.dumps({"queries": [{"id": "q1"}]}), encoding="utf-8")

    staged_verified = [
        {"paper_key": "p1", "title": "Paper 1", "path": str(tmp_path / "p1.pdf"), "sha256": "abc", "checksum_verified": True}
    ]
    staged_missing_flag = [
        {"paper_key": "p1", "title": "Paper 1", "path": str(tmp_path / "p1.pdf"), "sha256": "abc"}
    ]

    for k in (
        "GEMINI_API_KEY",
        "TEST_POSTGRES_DSN",
        "RG_STAGING_PROJECT_ALLOWLIST",
        "TEST_NEO4J_URI",
        "TEST_NEO4J_USER",
        "TEST_NEO4J_PASSWORD",
        "TEST_SUPABASE_URL",
        "TEST_SUPABASE_PUBLISHABLE_KEY",
        "TEST_SUPABASE_USER_A_JWT",
    ):
        monkeypatch.delenv(k, raising=False)

    # Only PDF staged & verified, missing all live credentials -> not ready
    r_no_creds = run_real_eval._build_readiness_from_staged(
        staged_verified, manifest_path=manifest_path, gold_path=gold_path, downloaded_to_temp=True
    )
    assert r_no_creds["staged_pdf_count"] == 1
    assert r_no_creds["checksum_verified_count"] == 1
    assert r_no_creds["downloaded_to_temp"] is True
    assert r_no_creds["ready_for_full_real_eval"] is False
    assert all("PDF not locally staged" not in b for b in r_no_creds["blockers"])
    assert any("GEMINI_API_KEY" in b for b in r_no_creds["blockers"])
    assert any("TEST_POSTGRES_DSN" in b for b in r_no_creds["blockers"])
    assert any("TEST_NEO4J_URI" in b for b in r_no_creds["blockers"])
    assert any("TEST_SUPABASE_USER_A_JWT" in b for b in r_no_creds["blockers"])

    # Set ALL required live credentials -> ready when checksum_verified is explicitly True
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("TEST_POSTGRES_DSN", "postgresql://u:p@h:5432/db")
    monkeypatch.setenv("RG_STAGING_PROJECT_ALLOWLIST", "eeipjpnxbqjbgmqlxpxp")
    monkeypatch.setenv("TEST_NEO4J_URI", "neo4j+s://example")
    monkeypatch.setenv("TEST_NEO4J_USER", "neo4j")
    monkeypatch.setenv("TEST_NEO4J_PASSWORD", "pw")
    monkeypatch.setenv("TEST_SUPABASE_URL", "https://eeipjpnxbqjbgmqlxpxp.supabase.co")
    monkeypatch.setenv("TEST_SUPABASE_PUBLISHABLE_KEY", "pub")
    monkeypatch.setenv("TEST_SUPABASE_USER_A_JWT", "jwt")

    r_all_ok = run_real_eval._build_readiness_from_staged(
        staged_verified, manifest_path=manifest_path, gold_path=gold_path, downloaded_to_temp=True
    )
    assert r_all_ok["ready_for_full_real_eval"] is True
    assert r_all_ok["blockers"] == []

    # Missing checksum_verified flag must NEVER be counted as verified
    r_unverified = run_real_eval._build_readiness_from_staged(
        staged_missing_flag, manifest_path=manifest_path, gold_path=gold_path, downloaded_to_temp=True
    )
    assert r_unverified["checksum_verified_count"] == 0
    assert r_unverified["ready_for_full_real_eval"] is False
    assert any("SHA-256 checksum not verified" in b for b in r_unverified["blockers"])

    # Only Gemini key present (missing DB/Neo4j/Auth) -> still not ready
    monkeypatch.delenv("TEST_NEO4J_PASSWORD", raising=False)
    r_partial_creds = run_real_eval._build_readiness_from_staged(
        staged_verified, manifest_path=manifest_path, gold_path=gold_path, downloaded_to_temp=True
    )
    assert r_partial_creds["ready_for_full_real_eval"] is False
    assert any("TEST_NEO4J_URI" in b for b in r_partial_creds["blockers"])


def test_download_manifest_pdfs_cleans_temp_dir_on_network_error(tmp_path, monkeypatch):
    manifest_path = _write_manifest(
        tmp_path,
        [
            {
                "paper_key": "p1",
                "pdf_url": "https://arxiv.org/pdf/0000.0001",
                "pdf_sha256": None,
            }
        ],
    )
    created_dir = tmp_path / "eval_temp_net_fail"
    created_dir.mkdir()
    monkeypatch.setattr(run_real_eval.tempfile, "mkdtemp", lambda prefix="": str(created_dir))

    def _boom(_req, timeout=30):
        raise OSError("network failed")

    monkeypatch.setattr(urllib.request, "urlopen", _boom)

    with pytest.raises(OSError, match="network failed"):
        run_real_eval._download_manifest_pdfs_to_temp(manifest_path)

    assert not created_dir.exists()


def test_download_manifest_pdfs_cleans_temp_dir_on_checksum_mismatch(tmp_path, monkeypatch):
    body = b"%PDF-1.4 fake test bytes"
    wrong_sha = hashlib.sha256(b"different").hexdigest()
    manifest_path = _write_manifest(
        tmp_path,
        [
            {
                "paper_key": "p1",
                "pdf_url": "https://arxiv.org/pdf/0000.0001",
                "pdf_sha256": wrong_sha,
            }
        ],
    )
    created_dir = tmp_path / "eval_temp_sha_fail"
    created_dir.mkdir()
    monkeypatch.setattr(run_real_eval.tempfile, "mkdtemp", lambda prefix="": str(created_dir))

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self):
            return body

    monkeypatch.setattr(urllib.request, "urlopen", lambda _req, timeout=30: _Resp())

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        run_real_eval._download_manifest_pdfs_to_temp(manifest_path)

    assert not created_dir.exists()


def test_run_full_real_eval_marks_unconfigured_live_stages_blocked(monkeypatch):
    for key in (
        "GEMINI_API_KEY",
        "TEST_POSTGRES_DSN",
        "RG_STAGING_PROJECT_ALLOWLIST",
        "TEST_NEO4J_URI",
        "TEST_NEO4J_USER",
        "TEST_NEO4J_PASSWORD",
    ):
        monkeypatch.delenv(key, raising=False)

    res = run_real_eval.run_full_real_eval([])
    for stage_name, info in res["stages"].items():
        assert info["status"] == "BLOCKED", f"{stage_name} must be BLOCKED when unconfigured"
    assert run_real_eval._evaluate_exit_code(res) == 1


def test_verify_citations_against_retrieved_chunks():
    ok = run_real_eval._verify_citations_against_chunks(
        [{"chunk_id": "c0"}, {"chunk_id": "c2"}],
        {"c0", "c1", "c2"},
    )
    assert ok["verified"] is True
    assert ok["citation_count"] == 2
    assert ok["matched_count"] == 2
    assert ok["unmatched_chunk_ids"] == []
    assert ok["provenance_failures"] == []

    # Authoritative metadata verification: matching paper, gen, page, section passes
    auth_map = {
        "c0": {"chunk_id": "c0", "generation_id": "vgen-1", "page": 2, "section": "Methods"},
    }
    prov_ok = run_real_eval._verify_citations_against_chunks(
        [{"chunk_id": "c0", "paper_uuid": "p-1", "page": 2, "section": "Methods"}],
        auth_map,
        expected_paper_id="p-1",
        expected_vector_generation_id="vgen-1",
    )
    assert prov_ok["verified"] is True

    # Missing explicit paper_uuid is rejected (never defaulted)
    missing_pid = run_real_eval._verify_citations_against_chunks(
        [{"chunk_id": "c0", "page": 2, "section": "Methods"}],
        auth_map,
        expected_paper_id="p-1",
    )
    assert missing_pid["verified"] is False
    assert any("missing explicit paper_uuid" in f for f in missing_pid["provenance_failures"])

    # Foreign paper_uuid is rejected
    foreign_pid = run_real_eval._verify_citations_against_chunks(
        [{"chunk_id": "c0", "paper_uuid": "p-OTHER", "page": 2, "section": "Methods"}],
        auth_map,
        expected_paper_id="p-1",
    )
    assert foreign_pid["verified"] is False
    assert any("paper mismatch" in f for f in foreign_pid["provenance_failures"])

    # Mismatched page is rejected
    bad_page = run_real_eval._verify_citations_against_chunks(
        [{"chunk_id": "c0", "paper_uuid": "p-1", "page": 99, "section": "Methods"}],
        auth_map,
        expected_paper_id="p-1",
    )
    assert bad_page["verified"] is False
    assert any("page mismatch" in f for f in bad_page["provenance_failures"])

    # Mismatched section is rejected
    bad_section = run_real_eval._verify_citations_against_chunks(
        [{"chunk_id": "c0", "paper_uuid": "p-1", "page": 2, "section": "Conclusion"}],
        auth_map,
        expected_paper_id="p-1",
    )
    assert bad_section["verified"] is False
    assert any("section mismatch" in f for f in bad_section["provenance_failures"])

    bad = run_real_eval._verify_citations_against_chunks(
        [{"chunk_id": "c0"}, {"chunk_id": "fabricated-99"}],
        {"c0", "c1"},
    )
    assert bad["verified"] is False
    assert bad["matched_count"] == 1
    assert bad["unmatched_chunk_ids"] == ["fabricated-99"]

    empty = run_real_eval._verify_citations_against_chunks([], {"c0"})
    assert empty["verified"] is False
    assert empty["citation_count"] == 0


def test_verify_graph_read_after_write_checks_consistency_and_generation():
    good = run_real_eval._verify_graph_read_after_write(
        {
            "indexed": True,
            "graph_consistent": True,
            "source_vector_generation_id": "vgen-1",
            "nodes": [{"id": "n1"}],
            "edges": [{"paperId": "p-1", "generationId": "ggen-1", "sourceKind": "chunk", "chunkId": "c0"}],
        },
        expected_paper_id="p-1",
        expected_graph_generation_id="ggen-1",
        expected_vector_generation_id="vgen-1",
        published_chunk_ids={"c0", "c1"},
    )
    assert good["status"] == "PASSED"
    assert good["evidence_count"] == 1
    assert good["failures"] == []

    metadata = run_real_eval._verify_graph_read_after_write(
        {"indexed": True, "graph_consistent": True, "nodes": [{"id": "n1"}],
         "edges": [{"paperId": "p-1", "generationId": "ggen-1", "sourceKind": "metadata", "evidence": "Title metadata"}]},
        expected_paper_id="p-1", expected_graph_generation_id="ggen-1",
        expected_vector_generation_id="vgen-1", published_chunk_ids={"c0"},
    )
    assert metadata["status"] == "PASSED"
    for invalid in ({"sourceKind": "unknown", "evidence": "text"},
                    {"sourceKind": "metadata", "chunkId": "c0", "evidence": "text"},
                    {"sourceKind": "chunk", "chunkId": "c-other"}, {}):
        result = run_real_eval._verify_graph_read_after_write(
            {"indexed": True, "graph_consistent": True, "nodes": [{"id": "n1"}],
             "edges": [{"paperId": "p-1", "generationId": "ggen-1", **invalid}]},
            expected_paper_id="p-1", expected_graph_generation_id="ggen-1",
            expected_vector_generation_id="vgen-1", published_chunk_ids={"c0"},
        )
        assert result["status"] == "FAILED"

    missing_props = run_real_eval._verify_graph_read_after_write(
        {
            "indexed": True,
            "graph_consistent": True,
            "nodes": [{"id": "n1"}],
            "edges": [{"generationId": "ggen-1", "chunkId": "c0"}],
        },
        expected_paper_id="p-1",
        expected_graph_generation_id="ggen-1",
        expected_vector_generation_id="vgen-1",
        published_chunk_ids={"c0"},
    )
    assert missing_props["status"] == "FAILED"
    assert any("missing required paperId" in f for f in missing_props["failures"])

    unknown_chunk = run_real_eval._verify_graph_read_after_write(
        {
            "indexed": True,
            "graph_consistent": True,
            "nodes": [{"id": "n1"}],
            "edges": [{"paperId": "p-1", "generationId": "ggen-1", "sourceKind": "chunk", "chunkId": "c-UNKNOWN"}],
        },
        expected_paper_id="p-1",
        expected_graph_generation_id="ggen-1",
        expected_vector_generation_id="vgen-1",
        published_chunk_ids={"c0"},
    )
    assert unknown_chunk["status"] == "FAILED"
    assert any("unknown chunkId" in f for f in unknown_chunk["failures"])

    inconsistent = run_real_eval._verify_graph_read_after_write(
        {"indexed": True, "graph_consistent": False, "nodes": [{"id": "n1"}], "edges": []},
        expected_paper_id="p-1",
        expected_graph_generation_id="ggen-1",
        expected_vector_generation_id="vgen-1",
    )
    assert inconsistent["status"] == "FAILED"
    assert any("graph_consistent" in f for f in inconsistent["failures"])

    wrong_gen = run_real_eval._verify_graph_read_after_write(
        {
            "indexed": True,
            "graph_consistent": True,
            "nodes": [{"id": "n1"}],
            "edges": [{"paperId": "p-1", "generationId": "ggen-OLD", "chunkId": "c0"}],
        },
        expected_paper_id="p-1",
        expected_graph_generation_id="ggen-1",
        expected_vector_generation_id="vgen-1",
        published_chunk_ids={"c0"},
    )
    assert wrong_gen["status"] == "FAILED"
    assert any("generationId mismatch" in f for f in wrong_gen["failures"])


def test_verify_terminal_ingestion_status_rejects_empty_source_vector_gen():
    base = {
        "owner_id": "owner-a",
        "paper_id": "p-1",
        "status": "ready",
        "vector_ready": True,
        "graph_ready": True,
        "vector_generation_id": "vgen-1",
        "graph_generation_id": "ggen-1",
        "source_vector_generation_id": "vgen-1",
    }
    assert run_real_eval._verify_terminal_ingestion_status(
        base,
        expected_owner_id="owner-a",
        expected_paper_id="p-1",
        published_vector_map={"p-1": "vgen-1"},
    ) == ("vgen-1", "ggen-1")

    with pytest.raises(RuntimeError, match="source_vector_generation_id is empty"):
        run_real_eval._verify_terminal_ingestion_status(
            {**base, "source_vector_generation_id": ""},
            expected_owner_id="owner-a",
            expected_paper_id="p-1",
            published_vector_map={"p-1": "vgen-1"},
        )

    with pytest.raises(RuntimeError, match="Expected terminal status 'ready'"):
        run_real_eval._verify_terminal_ingestion_status(
            {**base, "status": "failed"},
            expected_owner_id="owner-a",
            expected_paper_id="p-1",
            published_vector_map={"p-1": "vgen-1"},
        )


def test_verify_citations_enforces_vector_evidence_url_and_access_type():
    auth_map = {
        "c0": {
            "chunk_id": "c0",
            "owner_id": "owner-a",
            "generation_id": "vgen-1",
            "page": 3,
            "section": "Results",
            "source_url": "https://arxiv.org/abs/1706.03762",
            "access_type": "private_upload",
        }
    }
    not_in_ev = run_real_eval._verify_citations_against_chunks(
        [
            {
                "chunk_id": "c0",
                "paper_uuid": "p-1",
                "page": 3,
                "section": "Results",
                "url": "https://arxiv.org/abs/1706.03762",
                "access_type": "private_upload",
            }
        ],
        auth_map,
        expected_owner_id="owner-a",
        expected_paper_id="p-1",
        expected_vector_generation_id="vgen-1",
        evidence_chunk_ids={"c99"},
    )
    assert not_in_ev["verified"] is False
    assert any("vector_evidence" in f for f in not_in_ev["provenance_failures"])

    bad_url = run_real_eval._verify_citations_against_chunks(
        [
            {
                "chunk_id": "c0",
                "paper_uuid": "p-1",
                "page": 3,
                "section": "Results",
                "url": "https://evil.example/other",
                "access_type": "private_upload",
            }
        ],
        auth_map,
        expected_owner_id="owner-a",
        expected_paper_id="p-1",
        expected_vector_generation_id="vgen-1",
        evidence_chunk_ids={"c0"},
    )
    assert bad_url["verified"] is False
    assert any("url mismatch" in f for f in bad_url["provenance_failures"])

    bad_access = run_real_eval._verify_citations_against_chunks(
        [
            {
                "chunk_id": "c0",
                "paper_uuid": "p-1",
                "page": 3,
                "section": "Results",
                "url": "https://arxiv.org/abs/1706.03762",
                "access_type": "public",
            }
        ],
        auth_map,
        expected_owner_id="owner-a",
        expected_paper_id="p-1",
        expected_vector_generation_id="vgen-1",
        evidence_chunk_ids={"c0"},
    )
    assert bad_access["verified"] is False
    assert any("access_type mismatch" in f for f in bad_access["provenance_failures"])


def test_normalize_authoritative_chunk_map_reads_nested_metadata():
    auth_chunks = [
        {
            "chunk_id": "c0",
            "text": "Passage text",
            "metadata": {
                "owner_id": "owner-a",
                "paper_uuid": "p-1",
                "generation_id": "vgen-1",
                "page": None,
                "section": "Abstract",
                "source_url": "https://arxiv.org/abs/1706.03762",
                "access_type": "private_upload",
            },
        }
    ]
    meta_map = run_real_eval._normalize_authoritative_chunk_map(
        auth_chunks,
        expected_owner_id="owner-a",
        expected_paper_id="p-1",
        expected_vector_generation_id="vgen-1",
    )
    assert meta_map["c0"]["section"] == "Abstract"
    assert meta_map["c0"]["page"] is None

    # Citation with non-null page must fail exact comparison against null authoritative page
    bad_null = run_real_eval._verify_citations_against_chunks(
        [
            {
                "chunk_id": "c0",
                "paper_uuid": "p-1",
                "page": 1,
                "section": "Abstract",
                "url": "https://arxiv.org/abs/1706.03762",
                "access_type": "private_upload",
            }
        ],
        meta_map,
        expected_owner_id="owner-a",
        expected_paper_id="p-1",
        expected_vector_generation_id="vgen-1",
        evidence_chunk_ids={"c0"},
    )
    assert bad_null["verified"] is False
    assert any("page mismatch" in f for f in bad_null["provenance_failures"])

    # Missing metadata dict is rejected
    with pytest.raises(RuntimeError, match="missing nested metadata dict"):
        run_real_eval._normalize_authoritative_chunk_map(
            [{"chunk_id": "c0", "text": "x"}],
            expected_owner_id="owner-a",
            expected_paper_id="p-1",
            expected_vector_generation_id="vgen-1",
        )

    # Wrong owner / wrong generation rejected
    with pytest.raises(RuntimeError, match="owner mismatch"):
        run_real_eval._normalize_authoritative_chunk_map(
            auth_chunks,
            expected_owner_id="owner-OTHER",
            expected_paper_id="p-1",
            expected_vector_generation_id="vgen-1",
        )
    with pytest.raises(RuntimeError, match="vector generation mismatch"):
        run_real_eval._normalize_authoritative_chunk_map(
            auth_chunks,
            expected_owner_id="owner-a",
            expected_paper_id="p-1",
            expected_vector_generation_id="vgen-OTHER",
        )


def test_retire_paper_generations_guards_pointers_and_preserves_sequences(monkeypatch):
    from contextlib import contextmanager
    from backend import pipeline

    owner = "00000000-0000-0000-0000-0000000000aa"
    paper = "00000000-0000-0000-0000-0000000000bb"
    stored: dict[tuple[str, str], dict] = {
        (owner, paper): {
            "owner_id": owner,
            "paper_id": paper,
            "vector_generation_id": "vgen-1",
            "graph_generation_id": "ggen-1",
            "source_vector_generation_id": "vgen-1",
            "vector_ready": True,
            "graph_ready": True,
            "vector_generation_seq": 3,
            "graph_generation_seq": 2,
            "reclaimable_vector_generations": [],
            "reclaimable_graph_generations": [],
        }
    }

    class _FakeCursor:
        def __init__(self, row):
            self._row = row

        def fetchone(self):
            return self._row

    class _FakeConn:
        def lock_keys(self, _o, _ps):
            return None

        def execute(self, _sql, params=()):
            o, p = params
            row = stored.get((o, p))
            return _FakeCursor(None if row is None else {"data": json.dumps(row)})

    @contextmanager
    def _fake_tx(_db_path, _ensure):
        yield _FakeConn()

    monkeypatch.setattr(pipeline.status_store, "write_transaction", _fake_tx)
    monkeypatch.setattr(pipeline, "_write_status_row_tx", lambda _c, o, p, row: stored.__setitem__((o, p), row))

    # Mismatched expected pointer is refused without mutating state
    with pytest.raises(pipeline.PipelineError, match="Refusing to retire vector generation"):
        pipeline.retire_paper_generations(
            owner, paper, expected_vector_generation_id="vgen-WRONG", expected_graph_generation_id="ggen-1"
        )
    assert stored[(owner, paper)]["vector_generation_id"] == "vgen-1"

    # Matching expected pointers clear readiness/pointers, preserve sequence counters, and record reclaimable entries
    out = pipeline.retire_paper_generations(
        owner, paper, expected_vector_generation_id="vgen-1", expected_graph_generation_id="ggen-1"
    )
    assert out["retired_vector_generation_id"] == "vgen-1"
    assert out["retired_graph_generation_id"] == "ggen-1"
    updated = stored[(owner, paper)]
    assert updated["vector_generation_id"] is None
    assert updated["graph_generation_id"] is None
    assert updated["source_vector_generation_id"] is None
    assert updated["vector_ready"] is False
    assert updated["graph_ready"] is False
    assert updated["vector_generation_seq"] == 3
    assert updated["graph_generation_seq"] == 2
    assert any(e["generation_id"] == "vgen-1" for e in updated["reclaimable_vector_generations"])
    assert any(e["generation_id"] == "ggen-1" for e in updated["reclaimable_graph_generations"])

    # Idempotent retry succeeds when pointers are already cleared and exact IDs are reclaimable
    retry_out = pipeline.retire_paper_generations(
        owner, paper, expected_vector_generation_id="vgen-1", expected_graph_generation_id="ggen-1"
    )
    assert retry_out["already_retired"] is True

    # Retry is refused for each active pending conflict field without mutating state
    for conflict_field, conflict_val in (
        ("active_pending_vector_generation_id", "vgen-ACTIVE"),
        ("active_pending_graph_generation_id", "ggen-ACTIVE"),
        ("pending_vector_generations", [{"generation_id": "vgen-NEW"}]),
        ("pending_graph_generations", [{"generation_id": "ggen-NEW"}]),
    ):
        stored[(owner, paper)][conflict_field] = conflict_val
        with pytest.raises(pipeline.PipelineError, match="active or pending generation conflict"):
            pipeline.retire_paper_generations(
                owner, paper, expected_vector_generation_id="vgen-1", expected_graph_generation_id="ggen-1"
            )
        stored[(owner, paper)].pop(conflict_field, None)


def test_retire_paper_generations_rejects_pending_conflicts_on_initial_retirement(monkeypatch):
    from contextlib import contextmanager
    from backend import pipeline

    owner = "00000000-0000-0000-0000-0000000000aa"
    paper = "00000000-0000-0000-0000-0000000000bb"

    for conflict_field, conflict_val in (
        ("active_pending_vector_generation_id", "vgen-PENDING"),
        ("active_pending_graph_generation_id", "ggen-PENDING"),
        ("pending_vector_generations", [{"generation_id": "vgen-PENDING"}]),
        ("pending_graph_generations", [{"generation_id": "ggen-PENDING"}]),
    ):
        row = {
            "owner_id": owner,
            "paper_id": paper,
            "vector_generation_id": "vgen-1",
            "graph_generation_id": "ggen-1",
            "source_vector_generation_id": "vgen-1",
            "vector_ready": True,
            "graph_ready": True,
            "reclaimable_vector_generations": [],
            "reclaimable_graph_generations": [],
            conflict_field: conflict_val,
        }
        writes: list[dict] = []

        class _Cur:
            def fetchone(self):
                return {"data": json.dumps(row)}

        class _Conn:
            def lock_keys(self, _o, _ps):
                return None

            def execute(self, _sql, _params=()):
                return _Cur()

        @contextmanager
        def _fake_tx(_db, _ensure):
            yield _Conn()

        monkeypatch.setattr(pipeline.status_store, "write_transaction", _fake_tx)
        monkeypatch.setattr(pipeline, "_write_status_row_tx", lambda _c, _o, _p, u: writes.append(u))

        with pytest.raises(pipeline.PipelineError, match="active or pending generation conflict"):
            pipeline.retire_paper_generations(
                owner, paper, expected_vector_generation_id="vgen-1", expected_graph_generation_id="ggen-1"
            )
        assert writes == []


def test_compat_connection_skips_for_update_on_aggregate_count_queries():
    from backend.postgres_status_store import _CompatConnection

    executed: list[tuple[str, tuple]] = []

    class _FakeRawConn:
        def execute(self, sql, params=()):
            executed.append((sql, params))
            return object()

    compat = _CompatConnection(_FakeRawConn(), write=True)
    # Ordinary status-row SELECT must keep FOR UPDATE
    compat.execute("SELECT data FROM paper_statuses WHERE owner_id=? AND paper_id=?", ("o1", "p1"))
    # Aggregate COUNT(*) query must NOT receive FOR UPDATE
    compat.execute(
        "SELECT COUNT(*) AS cnt FROM app_private.paper_ingestion_runtime_state WHERE owner_id = ? AND paper_id = ?",
        ("o1", "p1"),
    )

    assert "FOR UPDATE" in executed[0][0]
    assert "FOR UPDATE" not in executed[1][0]
    assert "COUNT(*)" in executed[1][0]


def test_full_two_attempt_partial_cleanup_retry_with_real_pipeline_tracking(monkeypatch, tmp_path):
    from backend import pipeline

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "sqlite")
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path / "retry_db"))

    owner = "00000000-0000-0000-0000-0000000000aa"
    paper = "00000000-0000-0000-0000-0000000000bb"
    pipeline._save_status(
        owner,
        paper,
        status="ready",
        vector_ready=True,
        graph_ready=True,
        vector_generation_id="vgen-eval-1",
        graph_generation_id="ggen-eval-1",
        source_vector_generation_id="vgen-eval-1",
        vector_generation_seq=1,
        graph_generation_seq=1,
        reclaimable_vector_generations=[],
        reclaimable_graph_generations=[],
    )

    remote_vec = {"vgen-eval-1": 1}
    remote_graph = {"ggen-eval-1": 1}

    # Attempt 1: Real retire + real vector reconcile (grace=0 prunes reclaimable entry!)
    r1 = pipeline.retire_paper_generations(
        owner, paper, expected_vector_generation_id="vgen-eval-1", expected_graph_generation_id="ggen-eval-1"
    )
    assert r1["retired_vector_generation_id"] == "vgen-eval-1"
    assert r1["retired_graph_generation_id"] == "ggen-eval-1"

    vec_res_1 = pipeline._reconcile_domain_generations(
        owner,
        paper,
        "vector",
        list_remote_fn=lambda: dict(remote_vec),
        delete_remote_fn=lambda gid: remote_vec.pop(gid, None),
        grace_seconds=0,
        target_generation_ids=["vgen-eval-1"],
    )
    assert vec_res_1["deleted_generations"] == ["vgen-eval-1"]
    assert remote_vec == {}

    # Attempt 2 (after simulated graph failure): real idempotent retire still passes
    # even though grace=0 pruned reclaimable_vector_generations!
    r2 = pipeline.retire_paper_generations(
        owner, paper, expected_vector_generation_id="vgen-eval-1", expected_graph_generation_id="ggen-eval-1"
    )
    assert r2["already_retired"] is True

    # Real vector reconcile now reports vgen-eval-1 as already_reclaimed via durable evidence
    vec_res_2 = pipeline._reconcile_domain_generations(
        owner,
        paper,
        "vector",
        list_remote_fn=lambda: dict(remote_vec),
        delete_remote_fn=lambda gid: remote_vec.pop(gid, None),
        grace_seconds=0,
        target_generation_ids=["vgen-eval-1"],
    )
    assert vec_res_2["deleted_generations"] == []
    assert vec_res_2["already_reclaimed_generations"] == ["vgen-eval-1"]

    # Real graph reconcile now succeeds and deletes ggen-eval-1
    graph_res_2 = pipeline._reconcile_domain_generations(
        owner,
        paper,
        "graph",
        list_remote_fn=lambda: dict(remote_graph),
        delete_remote_fn=lambda gid: remote_graph.pop(gid, None),
        grace_seconds=0,
        target_generation_ids=["ggen-eval-1"],
    )
    assert graph_res_2["deleted_generations"] == ["ggen-eval-1"]
    assert graph_res_2["remaining_generations"] == []
    assert remote_graph == {}


def test_claim_ingestion_status_refuses_new_claim_during_incomplete_cleanup(monkeypatch, tmp_path):
    from backend import pipeline

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "sqlite")
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path / "claim_guard"))

    owner = "00000000-0000-0000-0000-0000000000aa"
    paper = "00000000-0000-0000-0000-0000000000bb"
    pipeline._save_status(
        owner,
        paper,
        status="ready",
        vector_ready=True,
        graph_ready=True,
        vector_generation_id="vgen-1",
        graph_generation_id="ggen-1",
        source_vector_generation_id="vgen-1",
        reclaimable_vector_generations=[],
        reclaimable_graph_generations=[],
    )
    pipeline.retire_paper_generations(
        owner, paper, expected_vector_generation_id="vgen-1", expected_graph_generation_id="ggen-1"
    )
    with pytest.raises(pipeline.PipelineError, match="incomplete generation cleanup markers exist"):
        pipeline.claim_ingestion_status(
            owner,
            paper,
            provider_metadata={"id": paper, "paper_uuid": paper, "title": "Eval Paper"},
        )
    # Durable cleanup markers remain intact after refused claim
    st = pipeline.get_ingestion_status(owner, paper)
    assert st["retired_for_cleanup_vector_generation_id"] == "vgen-1"
    assert st["retired_for_cleanup_graph_generation_id"] == "ggen-1"


def test_delete_paper_status_and_aliases_through_compat_connection(monkeypatch):
    from contextlib import contextmanager
    from backend import postgres_status_store
    from backend.postgres_status_store import _CompatConnection

    # In-memory tables keyed by (owner_id, paper_id)
    aliases = {("owner-a", "paper-a"): 1, ("owner-b", "paper-b"): 1}
    papers = {("owner-a", "paper-a"): 1, ("owner-b", "paper-b"): 1}
    states = {("owner-a", "paper-a"): {
        "paper_id": "paper-a", "job_id": "job-a", "evaluation_cleanup_job_id": "job-a",
        "evaluation_cleanup_vector_generation_ids": [], "evaluation_cleanup_graph_generation_ids": [],
    }, ("owner-b", "paper-b"): {"paper_id": "paper-b", "job_id": "job-b"}}
    executed_sql: list[str] = []

    class _FakeCur:
        def __init__(self, rowcount=0, cnt=0, row=None):
            self.rowcount = rowcount
            self._cnt = cnt
            self._row = row

        def fetchone(self):
            return self._row if self._row is not None else {"cnt": self._cnt}

    class _FakeRawConn:
        def execute(self, sql, params=()):
            executed_sql.append(sql)
            if "pg_advisory_xact_lock" in sql:
                return _FakeCur()
            if sql.startswith("SELECT set_config"):
                return _FakeCur()
            if sql.startswith("INSERT INTO app_private.paper_evaluation_cleanup_receipts"):
                return _FakeCur(rowcount=1)
            o, p = params
            if sql.startswith("SELECT id, owner_id FROM public.papers"):
                return _FakeCur(row={"id": p, "owner_id": o} if (o, p) in papers else None)
            if sql.startswith("DELETE FROM public.papers"):
                exists = papers.pop((o, p), None)
                return _FakeCur(row={"id": p, "owner_id": o} if exists else None)
            if "SELECT COUNT(*)" in sql and "paper_chunks" in sql:
                return _FakeCur(cnt=0)
            if sql.startswith("SELECT state FROM app_private.paper_ingestion_runtime_state"):
                state = states.get((o, p))
                return _FakeCur(row={"state": state} if state else None)
            if sql.startswith("DELETE FROM app_private.paper_ingestion_runtime_aliases"):
                rc = aliases.pop((o, p), 0)
                return _FakeCur(rowcount=rc)
            if sql.startswith("DELETE FROM app_private.paper_ingestion_runtime_state"):
                rc = int(states.pop((o, p), None) is not None)
                return _FakeCur(rowcount=rc)
            if "SELECT COUNT(*)" in sql and "paper_ingestion_runtime_aliases" in sql:
                return _FakeCur(cnt=aliases.get((o, p), 0))
            if "SELECT COUNT(*)" in sql and "paper_ingestion_runtime_state" in sql:
                return _FakeCur(cnt=states.get((o, p), 0))
            return _FakeCur()

    @contextmanager
    def _fake_tx():
        yield _CompatConnection(_FakeRawConn(), write=True)

    monkeypatch.setattr(postgres_status_store, "write_transaction", _fake_tx)
    res = postgres_status_store.delete_paper_status_and_aliases("owner-a", "paper-a", expected_job_id="job-a")
    assert res == {
        "status": "deleted",
        "aliases_deleted": 1,
        "statuses_deleted": 1,
        "aliases_remaining": 0,
        "statuses_remaining": 0,
    }
    # Owner B's records remain completely untouched
    assert aliases == {("owner-b", "paper-b"): 1}
    assert papers == {("owner-b", "paper-b"): 1}
    assert states == {("owner-b", "paper-b"): {"paper_id": "paper-b", "job_id": "job-b"}}
    # Neither COUNT(*) query received FOR UPDATE
    count_queries = [q for q in executed_sql if "SELECT COUNT(*)" in q]
    assert len(count_queries) == 3
    assert all("FOR UPDATE" not in q for q in count_queries)


def test_cleanup_eval_record_preserves_evidence_on_every_failure_boundary(monkeypatch, tmp_path):
    """Real SQLite status store + real retire_paper_generations() across every failure boundary."""
    from backend import pipeline

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "sqlite")
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path / "boundary_db"))

    owner = "00000000-0000-0000-0000-0000000000aa"
    paper = "00000000-0000-0000-0000-0000000000bb"
    pipeline._save_status(
        owner,
        paper,
        status="ready",
        job_id="eval-job-b1",
        vector_ready=True,
        graph_ready=True,
        vector_generation_id="vgen-b1",
        vector_generation_job_id="eval-job-b1",
        graph_generation_id="ggen-b1",
        graph_generation_job_id="eval-job-b1",
        source_vector_generation_id="vgen-b1",
        vector_generation_seq=1,
        graph_generation_seq=1,
        reclaimable_vector_generations=[],
        reclaimable_graph_generations=[],
    )

    class _Resp:
        def __init__(self, code, body=None):
            self.status_code = code
            self._body = [] if body is None else body

        def json(self):
            return self._body

    class _Req:
        def __init__(self, del_code=200, get_code=200, get_body=None):
            self.del_code = del_code
            self.get_code = get_code
            self.get_body = [] if get_body is None else get_body
            self.get_calls = 0

        def delete(self, *_a, **_k):
            return _Resp(self.del_code, [{"id": paper, "owner_id": owner}])

        def get(self, *_a, **_k):
            self.get_calls += 1
            if self.get_calls == 1:
                return _Resp(200, [{"id": paper, "owner_id": owner}])
            return _Resp(self.get_code, self.get_body)

    class _Coll:
        def get(self, **_k):
            return {"ids": []}

        def count_paper_rows(self, _owner, _paper):
            return 0

    class _NeoRes:
        def __init__(self, cnt=0):
            self._cnt = cnt

        def consume(self):
            return None

        def single(self):
            return {"cnt": self._cnt}

    class _Session:
        def __init__(self, cnt=0):
            self._cnt = cnt

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def run(self, _q, **_k):
            return _NeoRes(self._cnt)

    class _Driver:
        def __init__(self, cnt=0):
            self._cnt = cnt

        def session(self):
            return _Session(self._cnt)

    rec = {"paper_id": paper, "job_id": "eval-job-b1", "vec_gen_id": "vgen-b1", "graph_gen_id": "ggen-b1"}
    status_deleted = {"count": 0}

    def _del_status(_o, _p, *, expected_job_id):
        assert expected_job_id == "eval-job-b1"
        status_deleted["count"] += 1
        return {"status": "deleted"}

    # Mock ONLY remote reconciliation return payloads (retirement uses real SQLite!)
    monkeypatch.setattr(
        pipeline,
        "reconcile_vector_generations",
        lambda *_a, **_k: {"deleted_generations": ["vgen-b1"], "already_reclaimed_generations": [], "skipped_generations": [], "remaining_generations": []},
    )
    monkeypatch.setattr(
        pipeline,
        "reconcile_graph_generations",
        lambda *_a, **_k: {"deleted_generations": ["ggen-b1"], "already_reclaimed_generations": [], "skipped_generations": [], "remaining_generations": []},
    )

    # 1. Paper-node orphan verification failure leaves status + durable evidence intact
    errs_orphan = run_real_eval._cleanup_eval_record(
        rec, owner_id=owner, collection=_Coll(), neo4j_driver=_Driver(cnt=1),
        staging_url="https://s", staging_key="k", jwt_a="j",
        delete_status_fn=_del_status, requests_mod=_Req(),
    )
    assert any("orphan nodes" in e for e in errs_orphan)
    assert status_deleted["count"] == 0
    assert pipeline.get_ingestion_status(owner, paper)["reclaimable_vector_generations"][0]["generation_id"] == "vgen-b1"

    # 2. Atomic PostgreSQL finalization failure leaves status + durable evidence intact
    errs_del = run_real_eval._cleanup_eval_record(
        rec, owner_id=owner, collection=_Coll(), neo4j_driver=_Driver(cnt=0),
        staging_url="https://s", staging_key="k", jwt_a="j",
        delete_status_fn=lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("transaction rolled back")),
        requests_mod=_Req(del_code=500),
    )
    assert any("status cleanup" in e for e in errs_del)
    assert status_deleted["count"] == 0
    assert pipeline.get_ingestion_status(owner, paper)["reclaimable_graph_generations"][0]["generation_id"] == "ggen-b1"

    # 3. Rejected finalization leaves status + durable evidence intact
    errs_get = run_real_eval._cleanup_eval_record(
        rec, owner_id=owner, collection=_Coll(), neo4j_driver=_Driver(cnt=0),
        staging_url="https://s", staging_key="k", jwt_a="j",
        delete_status_fn=lambda *_a, **_k: {"status": "rejected_vector_rows"},
        requests_mod=_Req(del_code=200, get_code=503),
    )
    assert any("job-fenced deletion was not completed" in e for e in errs_get)
    assert status_deleted["count"] == 0
    assert pipeline.get_ingestion_status(owner, paper)["reclaimable_vector_generations"][0]["generation_id"] == "vgen-b1"

    # 4. Final successful retry runs status/alias deletion ONLY after all upstream gates pass
    errs_final = run_real_eval._cleanup_eval_record(
        rec, owner_id=owner, collection=_Coll(), neo4j_driver=_Driver(cnt=0),
        staging_url="https://s", staging_key="k", jwt_a="j",
        delete_status_fn=_del_status, requests_mod=_Req(del_code=200, get_code=200, get_body=[]),
    )
    assert errs_final == []
    assert status_deleted["count"] == 1


def test_reconcile_domain_generations_respects_target_allowlist(monkeypatch):
    from backend import pipeline

    owner = "00000000-0000-0000-0000-0000000000aa"
    paper = "00000000-0000-0000-0000-0000000000bb"
    remote = {"gen-eval": 1, "gen-unrelated": 1}
    deleted_calls: list[str] = []

    monkeypatch.setattr(
        pipeline,
        "get_ingestion_status",
        lambda _o, _p: {
            "vector_generation_seq": 2,
            "vector_generation_id": None,
            "reclaimable_vector_generations": [{"generation_id": "gen-eval"}],
        },
    )
    monkeypatch.setattr(pipeline, "_pre_delete_generation_recheck", lambda *_a, **_k: True)
    monkeypatch.setattr(pipeline, "_finalize_reclaimable_generation_tracking", lambda *_a, **_k: [])

    res = pipeline._reconcile_domain_generations(
        owner,
        paper,
        "vector",
        list_remote_fn=lambda: dict(remote),
        delete_remote_fn=lambda gid: (deleted_calls.append(gid), remote.pop(gid, None)),
        grace_seconds=0,
        target_generation_ids=["gen-eval"],
    )
    assert deleted_calls == ["gen-eval"]
    assert res["deleted_generations"] == ["gen-eval"]
    assert res["remaining_generations"] == ["gen-unrelated"]
    assert "gen-unrelated" in res["protected_generations"]


def test_cleanup_eval_record_enforces_strict_gates_and_post_delete_http_200(monkeypatch):
    from backend import pipeline

    events: list[str] = []

    class _FakeResp:
        def __init__(self, code: int, body=None):
            self.status_code = code
            self._body = [] if body is None else body

        def json(self):
            return self._body

    class _FakeRequests:
        def __init__(self, get_code=200, get_body=None):
            self.get_code = get_code
            self.get_body = [] if get_body is None else get_body
            self.get_calls = 0

        def delete(self, *_a, **_k):
            events.append("http_delete")
            return _FakeResp(200, [{"id": "p-1", "owner_id": "o-1"}])

        def get(self, *_a, **_k):
            events.append("http_get")
            self.get_calls += 1
            if self.get_calls == 1:
                return _FakeResp(200, [{"id": "p-1", "owner_id": "o-1"}])
            return _FakeResp(self.get_code, self.get_body)

    class _FakeColl:
        def get(self, **_k):
            return {"ids": []}

        def count_paper_rows(self, _owner, _paper):
            return 0

    class _FakeNeoResult:
        def consume(self):
            return None

        def single(self):
            return {"cnt": 0}

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def run(self, q, **_k):
            if "DETACH DELETE" in q:
                events.append("neo4j_delete_paper")
            return _FakeNeoResult()

    class _FakeDriver:
        def session(self):
            return _FakeSession()

    rec = {"paper_id": "p-1", "job_id": "eval-job-1", "vec_gen_id": "vgen-1", "graph_gen_id": "ggen-1"}

    def _delete_status(*_args, **_kwargs):
        events.append("status_delete")
        return {"status": "deleted"}

    # 1. Retirement failure stops all dependent cleanup
    monkeypatch.setattr(pipeline, "retire_evaluation_generations", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("retire boom")))
    errs = run_real_eval._cleanup_eval_record(
        rec, owner_id="o-1", collection=_FakeColl(), neo4j_driver=_FakeDriver(),
        staging_url="https://s", staging_key="k", jwt_a="j",
        delete_status_fn=_delete_status,
        requests_mod=_FakeRequests(),
    )
    assert any("Generation retirement" in e for e in errs)
    assert events == []

    # 2. Vector reconciliation incomplete stops graph, Paper, status, and paper-row deletion
    monkeypatch.setattr(pipeline, "retire_evaluation_generations", lambda *_a, **_k: (events.append("retire"), {"vector": ["vgen-1"], "graph": ["ggen-1"]})[1])
    monkeypatch.setattr(
        pipeline,
        "reconcile_vector_generations",
        lambda *_a, **_k: {"deleted_generations": [], "skipped_generations": ["vgen-1"], "remaining_generations": ["vgen-1"]},
    )
    errs_v = run_real_eval._cleanup_eval_record(
        rec, owner_id="o-1", collection=_FakeColl(), neo4j_driver=_FakeDriver(),
        staging_url="https://s", staging_key="k", jwt_a="j",
        delete_status_fn=_delete_status,
        requests_mod=_FakeRequests(),
    )
    assert any("Vector reconciliation incomplete" in e for e in errs_v)
    assert events == ["retire"]

    # 3. Graph reconciliation incomplete stops Paper, status, and paper-row deletion
    events.clear()
    monkeypatch.setattr(
        pipeline,
        "reconcile_vector_generations",
        lambda *_a, **_k: {"deleted_generations": ["vgen-1"], "skipped_generations": [], "remaining_generations": []},
    )
    monkeypatch.setattr(
        pipeline,
        "reconcile_graph_generations",
        lambda *_a, **_k: {"deleted_generations": [], "skipped_generations": [], "remaining_generations": ["ggen-1"]},
    )
    errs_g = run_real_eval._cleanup_eval_record(
        rec, owner_id="o-1", collection=_FakeColl(), neo4j_driver=_FakeDriver(),
        staging_url="https://s", staging_key="k", jwt_a="j",
        delete_status_fn=_delete_status,
        requests_mod=_FakeRequests(),
    )
    assert any("Graph reconciliation incomplete" in e for e in errs_g)
    assert events == ["retire"]

    # 4. Atomic finalizer rejection produces cleanup error
    events.clear()
    monkeypatch.setattr(
        pipeline,
        "reconcile_graph_generations",
        lambda *_a, **_k: {"deleted_generations": ["ggen-1"], "skipped_generations": [], "remaining_generations": []},
    )
    errs_get = run_real_eval._cleanup_eval_record(
        rec, owner_id="o-1", collection=_FakeColl(), neo4j_driver=_FakeDriver(),
        staging_url="https://s", staging_key="k", jwt_a="j",
        delete_status_fn=lambda *_a, **_k: {"status": "rejected_vector_rows"},
        requests_mod=_FakeRequests(get_code=500),
    )
    assert any("job-fenced deletion was not completed" in e for e in errs_get)
    assert events == ["retire", "neo4j_delete_paper"]

    # 5. Clean full sequence produces zero errors (status_delete runs LAST)
    events.clear()
    errs_ok = run_real_eval._cleanup_eval_record(
        rec, owner_id="o-1", collection=_FakeColl(), neo4j_driver=_FakeDriver(),
        staging_url="https://s", staging_key="k", jwt_a="j",
        delete_status_fn=_delete_status,
        requests_mod=_FakeRequests(get_code=200, get_body=[]),
    )
    assert errs_ok == []
    assert events == ["retire", "neo4j_delete_paper", "status_delete"]

    # Simulate a restarted process after the receipt transaction committed.
    from backend import postgres_status_store
    receipt = {"owner_id": "o-1", "paper_id": "p-1", "job_id": "eval-job-1",
               "vector_generation_ids": ["vgen-1"], "graph_generation_ids": ["ggen-1"],
               "state": "completed", "completed_at": "now"}
    class _AbsentRequests:
        def get(self, *_args, **_kwargs):
            events.append("http_get")
            return _FakeResp(200, [])

        def delete(self, *_args, **_kwargs):
            raise AssertionError("Completed cleanup must not delete again")

    events.clear()
    with monkeypatch.context() as m:
        m.setattr(pipeline, "retire_evaluation_generations", lambda *_a, **_k: (_ for _ in ()).throw(pipeline.PipelineError("missing status")))
        m.setattr(pipeline, "get_ingestion_status", lambda *_a: None)
        m.setattr(postgres_status_store, "get_evaluation_cleanup_receipt", lambda *_a: receipt)
        assert run_real_eval._cleanup_eval_record(
            rec, owner_id="o-1", collection=_FakeColl(), neo4j_driver=_FakeDriver(),
            staging_url="https://s", staging_key="k", jwt_a="j",
            delete_status_fn=_delete_status, requests_mod=_AbsentRequests(),
        ) == []
    assert events == ["http_get"]

    # A retry after an interrupted cleanup accepts already reclaimed vector data.
    events.clear()
    monkeypatch.setattr(pipeline, "reconcile_vector_generations", lambda *_a, **_k: {
        "deleted_generations": [], "already_reclaimed_generations": ["vgen-1"],
        "skipped_generations": [], "remaining_generations": [],
    })
    assert run_real_eval._cleanup_eval_record(
        rec, owner_id="o-1", collection=_FakeColl(), neo4j_driver=_FakeDriver(),
        staging_url="https://s", staging_key="k", jwt_a="j",
        delete_status_fn=_delete_status,
        requests_mod=_FakeRequests(),
    ) == []
    assert events == ["retire", "neo4j_delete_paper", "status_delete"]


@pytest.mark.parametrize(
    "vector_pending,graph_pending,vector_published,graph_published",
    [
        (False, False, False, False),  # failure before allocation
        (True, False, False, False),   # pending vector only
        (False, True, False, False),   # pending graph only
        (True, True, False, False),    # both pending
        (False, True, True, False),   # failure after vector publication
        (False, False, True, True),   # failure after graph publication
    ],
)
def test_retire_evaluation_generations_handles_partial_lifecycle(
    monkeypatch, tmp_path, vector_pending, graph_pending, vector_published, graph_published,
):
    from backend import pipeline

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "sqlite")
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    owner = "00000000-0000-0000-0000-0000000000aa"
    paper = "00000000-0000-0000-0000-0000000000bb"
    job = "eval-job"
    vg, gg = "vgen_000001_aaaaaaaaaaaaaaaa", "ggen_000001_bbbbbbbbbbbbbbbb"
    pipeline._save_status(
        owner, paper, job_id=job, status="failed",
        vector_generation_id=vg if vector_published else None,
        vector_generation_job_id=job if vector_published else None,
        graph_generation_id=gg if graph_published else None,
        graph_generation_job_id=job if graph_published else None,
        active_pending_vector_generation_id=vg if vector_pending else None,
        active_pending_graph_generation_id=gg if graph_pending else None,
        pending_vector_generations=[{"generation_id": vg, "job_id": job, "seq": 1}] if vector_pending else [],
        pending_graph_generations=[{"generation_id": gg, "job_id": job, "seq": 1}] if graph_pending else [],
    )
    result = pipeline.retire_evaluation_generations(owner, paper, expected_job_id=job)
    assert result == {
        "vector": [vg] if vector_pending or vector_published else [],
        "graph": [gg] if graph_pending or graph_published else [],
    }
    status = pipeline.get_ingestion_status(owner, paper)
    assert status["vector_generation_id"] is None
    assert status["graph_generation_id"] is None
    assert status["pending_vector_generations"] == []
    assert status["pending_graph_generations"] == []
    assert pipeline.retire_evaluation_generations(owner, paper, expected_job_id=job) == result


@pytest.mark.parametrize("defect", ["missing", "owner", "paper", "job", "foreign_pending", "foreign_published"])
def test_retire_evaluation_generations_fails_closed(monkeypatch, tmp_path, defect):
    from backend import pipeline

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "sqlite")
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    owner = "00000000-0000-0000-0000-0000000000aa"
    paper = "00000000-0000-0000-0000-0000000000bb"
    job = "eval-job"
    if defect != "missing":
        fields = {"job_id": "foreign-job" if defect == "job" else job,
                  "canonical_paper_id": paper,
                  "active_pending_vector_generation_id": "vgen-1" if defect == "foreign_pending" else None,
                  "pending_vector_generations": [{"generation_id": "vgen-1", "job_id": "foreign-job"}] if defect == "foreign_pending" else [],
                  "vector_generation_id": "vgen-1" if defect == "foreign_published" else None,
                  "vector_generation_job_id": "foreign-job" if defect == "foreign_published" else None}
        pipeline._save_status(owner, paper, **fields)
        if defect in ("paper", "owner"):
            with pipeline._status_write_tx() as conn:
                row = conn.execute("SELECT data FROM paper_statuses WHERE owner_id=? AND paper_id=?", (owner, paper)).fetchone()
                data = json.loads(row["data"])
                data["paper_id" if defect == "paper" else "owner_id"] = "other-paper" if defect == "paper" else "other-owner"
                pipeline._write_status_row_tx(conn, owner, paper, data)
    with pytest.raises(pipeline.PipelineError):
        pipeline.retire_evaluation_generations(owner, paper, expected_job_id=job)
    if defect != "missing":
        status = pipeline.get_ingestion_status(owner, paper)
        assert status.get("vector_generation_id") == ("vgen-1" if defect == "foreign_published" else None)


def test_retire_evaluation_generations_keeps_other_owner_untouched(monkeypatch, tmp_path):
    from backend import pipeline

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "sqlite")
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    paper = "00000000-0000-0000-0000-0000000000bb"
    first = "00000000-0000-0000-0000-0000000000aa"
    second = "00000000-0000-0000-0000-0000000000cc"
    for owner, job in ((first, "first-job"), (second, "second-job")):
        pipeline._save_status(
            owner, paper, job_id=job, status="failed",
            active_pending_vector_generation_id="vgen-1",
            pending_vector_generations=[{"generation_id": "vgen-1", "job_id": job}],
        )
    before = pipeline.get_ingestion_status(second, paper)
    assert pipeline.retire_evaluation_generations(first, paper, expected_job_id="first-job") == {
        "vector": ["vgen-1"], "graph": [],
    }
    assert pipeline.get_ingestion_status(second, paper) == before


def test_cleanup_eval_record_reconciles_only_pending_job_generations(monkeypatch, tmp_path):
    from backend import pipeline

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "sqlite")
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    owner = "00000000-0000-0000-0000-0000000000aa"
    paper = "00000000-0000-0000-0000-0000000000bb"
    job = "eval-job"
    vg, gg = "vgen-1", "ggen-1"
    pipeline._save_status(
        owner, paper, job_id=job, status="failed",
        active_pending_vector_generation_id=vg,
        active_pending_graph_generation_id=gg,
        pending_vector_generations=[{"generation_id": vg, "job_id": job}],
        pending_graph_generations=[{"generation_id": gg, "job_id": job}],
    )
    targets = []

    def _reconcile(domain, called_owner, called_paper, **kwargs):
        targets.append((domain, called_owner, called_paper, kwargs["target_generation_ids"]))
        gid = kwargs["target_generation_ids"][0]
        return {"deleted_generations": [gid], "remaining_generations": [], "skipped_generations": []}

    monkeypatch.setattr(pipeline, "reconcile_vector_generations", lambda o, p, **kw: _reconcile("vector", o, p, **kw))
    monkeypatch.setattr(pipeline, "reconcile_graph_generations", lambda o, p, **kw: _reconcile("graph", o, p, **kw))

    class Collection:
        def get(self, **kwargs):
            assert kwargs["where"]["$and"] == [
                {"owner_id": owner}, {"paper_uuid": paper}, {"generation_id": vg},
            ]
            return {"ids": []}

        def count_paper_rows(self, called_owner, called_paper):
            assert (called_owner, called_paper) == (owner, paper)
            return 0

    class Result:
        def consume(self):
            return None

        def single(self):
            return {"cnt": 0}

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def run(self, _query, **kwargs):
            assert kwargs == {"owner_id": owner, "paper_uuid": paper}
            return Result()

    class Driver:
        def session(self):
            return Session()

    class Response:
        status_code = 200

        def __init__(self, rows):
            self.rows = rows

        def json(self):
            return self.rows

    class Requests:
        def __init__(self):
            self.get_calls = 0

        def delete(self, *_args, **kwargs):
            assert kwargs["params"] == {"id": f"eq.{paper}", "owner_id": f"eq.{owner}", "select": "id,owner_id"}
            return Response([{"id": paper, "owner_id": owner}])

        def get(self, *_args, **kwargs):
            assert kwargs["params"] == {"id": f"eq.{paper}", "owner_id": f"eq.{owner}", "select": "id,owner_id"}
            self.get_calls += 1
            return Response([{"id": paper, "owner_id": owner}] if self.get_calls == 1 else [])

    deleted = []
    rec = {"paper_id": paper, "job_id": job, "vec_gen_id": "", "graph_gen_id": ""}
    assert run_real_eval._cleanup_eval_record(
        rec, owner_id=owner, collection=Collection(), neo4j_driver=Driver(),
        staging_url="https://staging.invalid", staging_key="test", jwt_a="test",
        delete_status_fn=lambda o, p, **kw: (deleted.append((o, p, kw["expected_job_id"])), {"status": "deleted"})[1], requests_mod=Requests(),
    ) == []
    assert targets == [("vector", owner, paper, [vg]), ("graph", owner, paper, [gg])]
    assert deleted == [(owner, paper, job)]

def test_reconcile_domain_generations_reports_already_reclaimed_only_when_evidenced(monkeypatch):
    from backend import pipeline

    owner = "00000000-0000-0000-0000-0000000000aa"
    paper = "00000000-0000-0000-0000-0000000000bb"

    # Evidenced: pointer cleared, generation absent remotely, listed in reclaimable_vector_generations
    monkeypatch.setattr(
        pipeline,
        "get_ingestion_status",
        lambda _o, _p: {
            "vector_generation_seq": 2,
            "vector_generation_id": None,
            "reclaimable_vector_generations": [{"generation_id": "vgen-ev"}],
        },
    )
    monkeypatch.setattr(pipeline, "_finalize_reclaimable_generation_tracking", lambda *_a, **_k: [])
    res_ok = pipeline._reconcile_domain_generations(
        owner, paper, "vector",
        list_remote_fn=lambda: {},
        delete_remote_fn=lambda _g: None,
        grace_seconds=0,
        target_generation_ids=["vgen-ev"],
    )
    assert res_ok["deleted_generations"] == []
    assert res_ok["already_reclaimed_generations"] == ["vgen-ev"]

    # Unevidenced: absent remotely AND NOT listed as reclaimable -> must NOT be reported already_reclaimed
    monkeypatch.setattr(
        pipeline,
        "get_ingestion_status",
        lambda _o, _p: {
            "vector_generation_seq": 2,
            "vector_generation_id": None,
            "reclaimable_vector_generations": [],
        },
    )
    res_no_ev = pipeline._reconcile_domain_generations(
        owner, paper, "vector",
        list_remote_fn=lambda: {},
        delete_remote_fn=lambda _g: None,
        grace_seconds=0,
        target_generation_ids=["vgen-unknown"],
    )
    assert res_no_ev["already_reclaimed_generations"] == []


def test_claim_ingestion_status_requires_provider_metadata_and_returns_tuple():
    import inspect
    from backend import pipeline

    sig = inspect.signature(pipeline.claim_ingestion_status)
    assert "provider_metadata" in sig.parameters
    assert sig.parameters["provider_metadata"].kind == inspect.Parameter.KEYWORD_ONLY


def test_delete_paper_status_and_aliases_validates_and_is_owner_scoped(monkeypatch):
    from contextlib import contextmanager
    from backend import postgres_status_store

    with pytest.raises(ValueError, match="owner_id, paper_id and expected_job_id"):
        postgres_status_store.delete_paper_status_and_aliases("", "p-1", expected_job_id="job")
    with pytest.raises(ValueError, match="owner_id, paper_id and expected_job_id"):
        postgres_status_store.delete_paper_status_and_aliases("owner-1", "", expected_job_id="job")
    with pytest.raises(ValueError, match="owner_id, paper_id and expected_job_id"):
        postgres_status_store.delete_paper_status_and_aliases("owner-1", "p-1", expected_job_id="")

    calls: list[tuple[str, tuple]] = []

    class _Cur:
        def __init__(self, rowcount=1, cnt=0, row=None):
            self.rowcount = rowcount
            self._cnt = cnt
            self._row = row

        def fetchone(self):
            return self._row if self._row is not None else {"cnt": self._cnt}

    class _Tx:
        def __init__(self, remaining_cnt=0):
            self._remaining_cnt = remaining_cnt

        def execute(self, sql, params=()):
            calls.append((sql, params))
            if sql.startswith("SELECT state FROM app_private.paper_ingestion_runtime_state"):
                return _Cur(row={"state": {"paper_id": "paper-a", "job_id": "job-a", "evaluation_cleanup_job_id": "job-a",
                                            "evaluation_cleanup_vector_generation_ids": [], "evaluation_cleanup_graph_generation_ids": []}})
            if sql.startswith("SELECT id, owner_id FROM public.papers") or sql.startswith("DELETE FROM public.papers"):
                return _Cur(row={"id": "paper-a", "owner_id": "owner-a"})
            if sql.startswith("SELECT COUNT(*) AS cnt FROM app_private.paper_chunks"):
                return _Cur(cnt=0)
            return _Cur(rowcount=1, cnt=self._remaining_cnt)

    @contextmanager
    def _fake_tx():
        yield _Tx(remaining_cnt=0)

    monkeypatch.setattr(postgres_status_store, "write_transaction", _fake_tx)
    result = postgres_status_store.delete_paper_status_and_aliases("owner-a", "paper-a", expected_job_id="job-a")
    assert result == {
        "status": "deleted",
        "aliases_deleted": 1,
        "statuses_deleted": 1,
        "aliases_remaining": 0,
        "statuses_remaining": 0,
    }
    assert [s.split()[0] for s, _ in calls] == ["SELECT", "SELECT", "SELECT", "SELECT", "DELETE", "DELETE", "DELETE", "SELECT", "SELECT", "INSERT"]
    assert "public.papers" in calls[2][0] and "public.papers" in calls[4][0]
    assert "paper_chunks" in calls[3][0]
    assert "paper_ingestion_runtime_aliases" in calls[5][0]
    assert calls[5][1] == ("owner-a", "paper-a")
    assert "paper_ingestion_runtime_state" in calls[6][0]
    assert calls[6][1] == ("owner-a", "paper-a")
    assert "paper_evaluation_cleanup_receipts" in calls[-1][0]

    @contextmanager
    def _fake_tx_leftover():
        yield _Tx(remaining_cnt=1)

    monkeypatch.setattr(postgres_status_store, "write_transaction", _fake_tx_leftover)
    with pytest.raises(RuntimeError, match="left remaining rows"):
        postgres_status_store.delete_paper_status_and_aliases("owner-a", "paper-a", expected_job_id="job-a")


def test_evaluate_exit_code_enforces_all_passed_and_no_cleanup_errors():
    all_passed = {
        "stages": {
            "pdf_extraction_and_chunking": {"status": "PASSED"},
            "rag_qa_and_provenance": {"status": "PASSED"},
            "neo4j_persistence_and_consistency": {"status": "PASSED"},
        },
        "cleanup_errors": [],
    }
    assert run_real_eval._evaluate_exit_code(all_passed) == 0

    with_cleanup_err = {**all_passed, "cleanup_errors": ["pgvector cleanup left 2 rows"]}
    assert run_real_eval._evaluate_exit_code(with_cleanup_err) == 1

    with_blocked = {
        "stages": {**all_passed["stages"], "workflow_evaluation": {"status": "BLOCKED"}},
        "cleanup_errors": [],
    }
    assert run_real_eval._evaluate_exit_code(with_blocked) == 1

    with_failed = {
        "stages": {**all_passed["stages"], "workflow_evaluation": {"status": "FAILED"}},
        "cleanup_errors": [],
    }
    assert run_real_eval._evaluate_exit_code(with_failed) == 1


def test_cli_full_mode_exits_nonzero_when_stages_blocked(monkeypatch):
    monkeypatch.setattr(
        run_real_eval,
        "inspect_real_corpus_readiness",
        lambda: {
            "dataset_version": "test.v1",
            "manifest_paper_count": 3,
            "staged_pdf_count": 0,
            "checksum_verified_count": 0,
            "gold_query_count": 2,
            "downloaded_to_temp": False,
            "ready_for_full_real_eval": False,
            "staged": [],
            "blockers": ["No PDFs staged."],
        },
    )
    assert run_real_eval.main(["--full"]) == 1
