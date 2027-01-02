"""Phase 9C automated test suite for ResearchWorkflows, Evidence Ledger, Deliverables & Security."""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from backend import main, paper_identity, pipeline, research_workflow_eval, research_workflows  # noqa: E402


USER_A = "00000000-0000-4000-8000-000000000001"
USER_B = "00000000-0000-4000-8000-000000000002"
WS_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
WS_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
P1 = "11111111-1111-4111-8111-111111111111"
P2 = "22222222-2222-4222-8222-222222222222"


# ---------------------------------------------------------------------------
# 1-10. Workflow Routing, Scope Validation & Retrieval Plan
# ---------------------------------------------------------------------------

def test_workflow_request_validation_and_bounded_retrieval_plan():
    with pytest.raises(Exception):
        research_workflows.WorkflowRequest(workflow_type="arbitrary_cypher_exec", question="hack")  # type: ignore[arg-type]

    req = research_workflows.WorkflowRequest(
        workflow_type="research_gap_analysis",
        question="Analyze Clinical QA limitations across BERT and RRF",
        workspace_id=WS_A,
        focus_areas=["latency", "calibration"],
        detail_level="standard",
    )
    plan = research_workflows.build_retrieval_plan(req, [P1, P2, P1])
    assert plan.authorized_paper_ids == [P1, P2]
    assert "Method" in plan.entity_types or "Dataset" in plan.entity_types
    assert plan.max_chunks_per_paper == 3


# ---------------------------------------------------------------------------
# 11-20. Evidence Ledger & Claim-Level Grounding Validation
# ---------------------------------------------------------------------------

def test_evidence_ledger_deduplicates_merges_vector_and_graph_and_rejects_bad_claims():
    profiles = {
        P1: {"title": "Study 1", "authors": ["A"], "year": 2025, "venue": "ACL", "doi": "10.1/a", "source_url": "https://example.org/a", "vector_generation_id": "vgen_1"},
    }
    citations = [
        {"index": 1, "paper_id": P1, "title": "Study 1", "chunk_id": "c-1", "supporting_passage": "BERT achieved 0.89 F1 on PubMedQA.", "page": 2, "section": "Results", "access_type": "private_upload"},
        {"index": 2, "paper_id": P1, "title": "Study 1", "chunk_id": "c-1-dup", "supporting_passage": "BERT  achieved   0.89 F1 on PubMedQA.", "page": 2, "section": "Results"},
        {"index": 3, "paper_id": "99999999-9999-4999-8999-999999999999", "title": "Foreign", "chunk_id": "c-x", "supporting_passage": "Unauthorized leak"},
    ]
    triples = [
        {"paper_id": P1, "paper_title": "Study 1", "relation": "USES_MODEL", "object": "BERT", "object_type": "Model", "chunk_id": "c-1", "evidence": "BERT achieved 0.89 F1 on PubMedQA."},
        {"paper_id": P1, "paper_title": "Study 1", "relation": "USES_DATASET", "object": "PubMedQA", "object_type": "Dataset", "chunk_id": "c-2", "evidence": "Evaluated further on PubMedQA.", "page": 4, "section": "Eval"},
        {"paper_id": P1, "paper_title": "Study 1", "relation": "USES_DATASET", "object": "StaleSet", "object_type": "Dataset", "chunk_id": "c-stale", "generation_id": "ggen_stale", "evidence": "Should be ignored without consistent map"},
    ]
    ledger, by_id = research_workflows.build_evidence_ledger(
        authorized_paper_ids=[P1],
        profiles=profiles,
        citations=citations,
        graph_triples=triples,
        consistent_graph_map={P1: "ggen_1"},
    )
    # Duplicate passage collapsed, unauthorized paper excluded, c-1 upgraded to 'both'
    assert [item.citation_id for item in ledger] == ["S1", "G2"]
    assert by_id["S1"].retrieval_source == "both"
    assert by_id["S1"].vector_generation_id == "vgen_1"
    assert by_id["S1"].graph_generation_id == "ggen_1"

    claims, notes = research_workflows.validate_claim_grounding(
        [
            {"claim_id": "c_ok", "text": "This proves globally unexplored gaps but uses BERT [S1].", "category": "direct_fact", "citation_ids": ["S1"]},
            {"claim_id": "c_bad", "text": "Fabricated study reached 99% [S99].", "category": "direct_fact", "citation_ids": ["S99"]},
            {"claim_id": "c_interp", "text": "Speculative interpretation without direct citations.", "category": "interpretation", "citation_ids": []},
        ],
        by_id,
        [P1],
    )
    # c_bad rejected cleanly, c_ok retained & rewritten without unsupported global novelty language, c_interp downgraded
    claim_ids = [c.claim_id for c in claims]
    assert "c_ok" in claim_ids
    assert "c_bad" not in claim_ids
    assert next(c for c in claims if c.claim_id == "c_interp").evidence_strength == "unverified"
    assert len(notes) >= 1


# ---------------------------------------------------------------------------
# 21-49. Literature Review, Paper Comparison, Gap Analysis & Question Workflows
# ---------------------------------------------------------------------------

def test_compare_papers_includes_12_dimensions_not_reported_and_comparability_safeguard(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    long_abstract = "Full source abstract describes the complete clinical research problem. " * 80
    full_result_passage = "Our method reached 0.88 F1 on PubMedQA. " + ("Complete supporting experimental passage. " * 60)
    pipeline._save_status(USER_A, P1, paper={"id": P1, "paper_uuid": P1, "title": "P1 Clinical", "year": 2025, "abstract": long_abstract, "authors": [], "source_provider": "OpenAlex"}, vector_ready=True, vector_generation_id="v1")
    pipeline._save_status(USER_A, P2, paper={"id": P2, "paper_uuid": P2, "title": "P2 Vision", "year": 2024, "abstract": "Address classification.", "authors": []}, vector_ready=True, vector_generation_id="v2")

    with (
        patch.object(
            pipeline,
            "_gather_rag_chunks_for_papers",
            return_value=[
                {"chunk_id": "c1", "text": full_result_passage, "metadata": {"paper_uuid": P1, "paper_id": P1, "title": "P1 Clinical", "page": 2}},
                {"chunk_id": "c2", "text": "Baseline achieved 0.79 accuracy on ImageNet.", "metadata": {"paper_uuid": P2, "paper_id": P2, "title": "P2 Vision", "page": 3}},
            ],
        ),
        patch.object(pipeline, "_consistent_graph_generations_for_papers", return_value={}),
    ):
        monkeypatch.setattr(pipeline, "_has_gemini_api_key", lambda: True)
        monkeypatch.setattr(pipeline, "GeminiProvider", lambda: pytest.fail("Initial retrieval must not invoke Gemini"))
        res = pipeline.compare_papers(USER_A, [P1, P2], include_synthesis=False)

    for req_key in ("problem", "objective", "method", "architecture", "algorithms", "dataset", "metrics", "results", "baselines", "main_contribution", "limitations", "future_work"):
        assert req_key in res["matrix"][P1]
    assert res["matrix"][P1]["baselines"] == "Not reported in the selected source"
    assert res["matrix"][P1]["problem"] == long_abstract.strip()
    assert full_result_passage in res["matrix"][P1]["results"]
    assert res["citations"][0]["supporting_passage"] == full_result_passage.strip()
    assert res["synthesis"] is None and res["synthesis_status"] == "not_requested"
    assert res["cell_citations"][P1]["results"] == [1]
    assert res["contradictions"][0]["status"] == "not_directly_comparable"
    assert res["contradictions"][0]["comparable"] is False

    class FakeGemini:
        def complete(self, *_args, **_kwargs):
            return json.dumps({"summary": {
                "recommendation": "Review both studies [S1] [S2]",
                "key_conflicts": "No direct contradiction verified.",
                "connections_narrative": "No common graph entity was verified.",
            }})

    monkeypatch.setattr(pipeline, "GeminiProvider", FakeGemini)
    with (
        patch.object(
            pipeline,
            "_gather_rag_chunks_for_papers",
            return_value=[
                {"chunk_id": "c1", "text": full_result_passage, "metadata": {"paper_uuid": P1, "paper_id": P1, "title": "P1 Clinical", "page": 2}},
                {"chunk_id": "c2", "text": "Baseline achieved 0.79 accuracy on ImageNet.", "metadata": {"paper_uuid": P2, "paper_id": P2, "title": "P2 Vision", "page": 3}},
            ],
        ),
        patch.object(pipeline, "_consistent_graph_generations_for_papers", return_value={}),
    ):
        synthesized = pipeline.compare_papers(USER_A, [P1, P2], include_synthesis=True)
    assert synthesized["synthesis_status"] == "complete"
    assert synthesized["synthesis"]["recommendation"].endswith("[S1] [S2]")
    assert synthesized["matrix"] == res["matrix"]


def test_research_gap_analysis_prevents_global_novelty_and_rejects_uncited_llm_gaps(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    with research_workflow_eval._workflow_eval_env():
        fake_llm_json = json.dumps({
            "candidates": [
                {
                    "title": "Latency bottleneck in unindexed clinical GraphRAG",
                    "description": "No research has ever been done globally, though Paper 1 notes high latency on clinical corpora.",
                    "gap_status": "author_reported_open_problem",
                    "citation_ids": ["S2"],
                    "related_entities": ["BERT"],
                    "reason_to_investigate": "Reported bottleneck in source passage.",
                    "alternative_explanations": "Caching systems in external benchmarks may solve this.",
                    "recommended_searches": ["Clinical GraphRAG caching"],
                },
                {
                    "title": "Hallucinated uncited gap",
                    "description": "Invented gap without any citation",
                    "gap_status": "corpus_observed_underexplored_combination",
                    "citation_ids": ["S99"],
                },
            ]
        })
        with patch.object(pipeline.GeminiProvider, "complete", return_value=fake_llm_json) as rank:
            wf = research_workflows.run_research_workflow(
                research_workflow_eval.WF_EVAL_OWNER,
                research_workflows.WorkflowRequest(
                    workflow_type="research_gap_analysis",
                    question="Open gaps in Clinical QA",
                    allow_external_gap_ranking=True,
                ),
                [research_workflow_eval.WF_PAPER_1, research_workflow_eval.WF_PAPER_2],
            )
            rank.assert_called_once()

    assert len(wf.gap_candidates) == 1  # S99 candidate rejected cleanly
    assert wf.gap_candidates[0].verified_global_novelty is False
    assert "unverified globally" in wf.gap_candidates[0].description.lower()
    assert "no research has ever been done" not in wf.gap_candidates[0].description.lower()


def test_workflow_handles_llm_failure_and_empty_scope_safely(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    with research_workflow_eval._workflow_eval_env():
        with patch.object(pipeline.GeminiProvider, "complete", side_effect=pipeline.PipelineError("LLM rate limit 429")):
            wf = research_workflows.run_research_workflow(
                research_workflow_eval.WF_EVAL_OWNER,
                research_workflows.WorkflowRequest(workflow_type="research_question_analysis", question="Which models are used in Clinical QA?"),
                [research_workflow_eval.WF_PAPER_1, research_workflow_eval.WF_PAPER_2],
            )
    assert wf.status == "partial"
    assert len(wf.citations) >= 1
    assert wf.follow_up_questions

    # Empty corpus returns insufficient_evidence
    with research_workflow_eval._workflow_eval_env():
        empty_wf = research_workflows.run_research_workflow(
            research_workflow_eval.WF_EVAL_OWNER,
            research_workflows.WorkflowRequest(workflow_type="literature_review", question="Empty test"),
            [],
        )
    assert empty_wf.status == "insufficient_evidence"


# ---------------------------------------------------------------------------
# 50-58. FastAPI Routes, Deliverable Security & Cross-Owner Isolation
# ---------------------------------------------------------------------------

def test_workflow_api_and_deliverables_isolation_and_owner_derivation():
    client = TestClient(main.app, raise_server_exceptions=False)
    caller_a = main.AuthenticatedCaller(user_id=USER_A, access_token="tok-a")
    deliv_id = str(uuid.uuid4())
    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: caller_a
    try:
        # 1. Unauthorized workspace fails closed with 404
        with patch.object(main, "resolve_authorized_paper_uuids", side_effect=paper_identity.WorkspaceNotFoundError("Not found")):
            bad_ws = client.post("/api/workflows/run", json={"workflow_type": "research_gap_analysis", "workspace_id": WS_B, "question": "Gaps?"})
            assert bad_ws.status_code == 404

        # 2. Invalid workflow_type rejected 422
        bad_wf = client.post("/api/workflows/run", json={"workflow_type": "drop_database"})
        assert bad_wf.status_code == 422

        # 3. Deliverable save & fetch verifies caller isolation
        saved_record = {
            "id": deliv_id,
            "owner_id": USER_A,
            "workspace_id": WS_A,
            "workflow_type": "research_gap_analysis",
            "title": "Saved Gap Study",
            "question": "Clinical QA gaps",
            "status": "completed",
            "scoped_paper_ids": [P1],
            "output_payload": {"status": "completed"},
            "citations": [],
        }
        with (
            patch.object(main, "_resolve_scope_paper_ids_for_caller", return_value=[P1]),
            patch.object(main, "create_workflow_deliverable", return_value=saved_record),
            patch.object(main, "list_workflow_deliverables", return_value=[saved_record]),
            patch.object(main, "get_workflow_deliverable", return_value=saved_record),
            patch.object(main, "delete_workflow_deliverable", return_value=None),
        ):
            r_post = client.post("/api/workflows/deliverables", json={
                "workflow_type": "research_gap_analysis",
                "title": "Saved Gap Study",
                "workspace_id": WS_A,
                "paper_ids": [P1],
                "output_payload": {"status": "completed"},
            })
            assert r_post.status_code == 200 and r_post.json()["id"] == deliv_id
            assert client.get(f"/api/workflows/deliverables?workspace_id={WS_A}").json()["deliverables"][0]["id"] == deliv_id
            assert client.get(f"/api/workflows/deliverables/{deliv_id}").status_code == 200
            assert client.delete(f"/api/workflows/deliverables/{deliv_id}").json()["deleted"] is True

        # 4. Cross-owner deliverable lookup returns 404
        caller_b = main.AuthenticatedCaller(user_id=USER_B, access_token="tok-b")
        main.app.dependency_overrides[main.get_authenticated_caller] = lambda: caller_b
        with patch.object(main, "get_workflow_deliverable", side_effect=paper_identity.WorkspaceResourceNotFoundError("Workflow deliverable not found.")):
            assert client.get(f"/api/workflows/deliverables/{deliv_id}").status_code == 404
    finally:
        main.app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Evaluation Harness Verification
# ---------------------------------------------------------------------------

def test_research_workflow_eval_benchmark_runs_cleanly():
    report = research_workflow_eval.run_workflow_evaluation_benchmark()
    assert report["literature_review"]["evidence_coverage"] == 1.0
    assert report["literature_review"]["section_completeness"] == 1.0
    assert report["literature_review"]["citation_validity_rate"] == 1.0
    assert report["paper_comparison"]["numerical_comparability_safeguard"] is True
    assert report["research_gap_analysis"]["author_limitation_extracted"] is True
    assert report["research_gap_analysis"]["unsupported_global_novelty_claim_rate"] == 0.0
    assert report["research_gap_analysis"]["insufficient_evidence_classification_ok"] is True
    assert report["general_quality"]["owner_isolation_verified"] is True


def test_deliverable_auto_save_includes_execution_id_and_evidence_ledger(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    client = TestClient(main.app, raise_server_exceptions=False)
    eval_owner = research_workflow_eval.WF_EVAL_OWNER
    caller_a = main.AuthenticatedCaller(user_id=eval_owner, access_token="tok-a")
    deliv_id = str(uuid.uuid4())
    saved_calls: list[dict] = []
    activity_calls: list[dict] = []

    def _fake_save(*_args, **kwargs):
        saved_calls.append(dict(kwargs))
        return {
            "id": deliv_id,
            "owner_id": eval_owner,
            "workspace_id": kwargs.get("workspace_id"),
            "workflow_type": kwargs.get("workflow_type"),
            "title": kwargs.get("title"),
            "question": kwargs.get("question"),
            "status": kwargs.get("status"),
            "scoped_paper_ids": list(kwargs.get("scoped_paper_ids") or []),
            "output_payload": dict(kwargs.get("output_payload") or {}),
            "citations": list(kwargs.get("citations") or []),
            "workflow_execution_id": kwargs.get("workflow_execution_id"),
        }

    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: caller_a
    try:
        with (
            research_workflow_eval._workflow_eval_env(),
            patch.object(main, "_resolve_scope_paper_ids_for_caller", return_value=[research_workflow_eval.WF_PAPER_1, research_workflow_eval.WF_PAPER_2]),
            patch.object(main, "create_workflow_deliverable", side_effect=_fake_save),
            patch.object(main, "_record_activity_after_success", side_effect=lambda _c, payload: activity_calls.append(dict(payload))),
            patch.object(pipeline.GeminiProvider, "complete", side_effect=pipeline.PipelineError("deterministic fallback")),
        ):
            resp = client.post("/api/workflows/run", json={
                "workflow_type": "research_gap_analysis",
                "workspace_id": WS_A,
                "question": "Open gaps in Clinical QA",
                "save_deliverable": True,
                "deliverable_title": "Gap Analysis: Clinical QA",
            })
        assert resp.status_code == 200
        body = resp.json()
        assert body["deliverable_id"] == deliv_id
        assert body["workflow_execution_id"]
        assert len(saved_calls) == 1
        assert saved_calls[0]["workflow_execution_id"] == body["workflow_execution_id"]
        assert "evidence_ledger" in saved_calls[0]["output_payload"]
        assert saved_calls[0]["output_payload"]["workflow_execution_id"] == body["workflow_execution_id"]
        assert len(activity_calls) == 1
        meta = activity_calls[0]["metadata"]
        assert meta["deliverable_id"] == deliv_id
        assert meta["deliverable_saved"] is True
        assert meta["workflow_execution_id"] == body["workflow_execution_id"]

        # Without save_deliverable, activity event records summary-only metadata honestly.
        activity_calls.clear()
        saved_calls.clear()
        with (
            research_workflow_eval._workflow_eval_env(),
            patch.object(main, "_resolve_scope_paper_ids_for_caller", return_value=[research_workflow_eval.WF_PAPER_1]),
            patch.object(main, "create_workflow_deliverable", side_effect=_fake_save),
            patch.object(main, "_record_activity_after_success", side_effect=lambda _c, payload: activity_calls.append(dict(payload))),
            patch.object(pipeline.GeminiProvider, "complete", side_effect=pipeline.PipelineError("deterministic fallback")),
        ):
            resp2 = client.post("/api/workflows/run", json={
                "workflow_type": "research_gap_analysis",
                "workspace_id": WS_A,
                "question": "Transient run",
            })
        assert resp2.status_code == 200
        assert saved_calls == []
        assert activity_calls[0]["metadata"]["deliverable_saved"] is False
        assert "deliverable_id" not in activity_calls[0]["metadata"]
        assert activity_calls[0]["metadata"]["workflow_execution_id"] == resp2.json()["workflow_execution_id"]
    finally:
        main.app.dependency_overrides.clear()


def test_deliverable_deduplication_and_owner_isolation_in_paper_identity(monkeypatch):
    caller_a = main.AuthenticatedCaller(user_id=USER_A, access_token="tok-a")
    caller_b = main.AuthenticatedCaller(user_id=USER_B, access_token="tok-b")
    exec_id = str(uuid.uuid4())
    stored_rows: list[dict] = []
    post_calls: list[dict] = []

    monkeypatch.setattr(paper_identity, "_supabase_rpc_config", lambda: ("https://example.supabase.co", "sb_publishable_test"))
    monkeypatch.setattr(paper_identity, "_normalize_scoped_paper_uuids", lambda _caller, ids: tuple(ids))

    def _fake_ws(caller, ws_id):
        return caller.user_id, caller.access_token, type("WS", (), {"workspace_id": uuid.UUID(str(ws_id))})()

    def _fake_get(**kwargs):
        params = kwargs.get("params") or {}
        owner_filter = str(params.get("owner_id") or "").removeprefix("eq.")
        exec_filter = str(params.get("output_payload->>workflow_execution_id") or "").removeprefix("eq.")
        return [
            row for row in stored_rows
            if row["owner_id"] == owner_filter
            and row["output_payload"].get("workflow_execution_id") == exec_filter
        ]

    def _fake_post(_method, **kwargs):
        body = dict(kwargs.get("json_body") or {})
        row = {
            "id": str(uuid.uuid4()),
            **body,
            "created_at": "2027-01-02T14:30:00Z",
            "updated_at": "2027-01-02T14:30:00Z",
        }
        stored_rows.append(row)
        post_calls.append(body)
        return [row]

    monkeypatch.setattr(paper_identity, "_require_owned_workspace", _fake_ws)
    monkeypatch.setattr(paper_identity, "_postgrest_get", _fake_get)
    monkeypatch.setattr(paper_identity, "_postgrest_request", _fake_post)

    first = paper_identity.create_workflow_deliverable(
        caller_a,
        workflow_type="research_gap_analysis",
        title="Gap Study A",
        question="Q?",
        workspace_id=WS_A,
        scoped_paper_ids=[P1],
        output_payload={"status": "completed", "gap_candidates": []},
        workflow_execution_id=exec_id,
    )
    second = paper_identity.create_workflow_deliverable(
        caller_a,
        workflow_type="research_gap_analysis",
        title="Gap Study A",
        question="Q?",
        workspace_id=WS_A,
        scoped_paper_ids=[P1],
        output_payload={"status": "completed", "gap_candidates": []},
        workflow_execution_id=exec_id,
    )
    assert first["id"] == second["id"]
    assert first["workflow_execution_id"] == exec_id
    assert len(post_calls) == 1

    # Two requests can both miss the first lookup. Recover only the exact insert winner.
    with monkeypatch.context() as race:
        def conflict(_method, **kwargs):
            assert kwargs["json_body"]["id"] == first["id"]
            raise paper_identity.AliasConflictError("concurrent insert")

        def lookup(**kwargs):
            filters = kwargs["params"]
            if "id" not in filters:
                return []
            assert filters["id"] == f"eq.{first['id']}"
            assert filters["workspace_id"] == f"eq.{WS_A}"
            return stored_rows[:1]

        race.setattr(paper_identity, "_postgrest_get", lookup)
        race.setattr(paper_identity, "_postgrest_request", conflict)
        recovered = paper_identity.create_workflow_deliverable(
            caller_a, workflow_type="research_gap_analysis", title="Gap Study A",
            question="Q?", workspace_id=WS_A, scoped_paper_ids=[P1],
            output_payload={"status": "completed", "gap_candidates": []},
            workflow_execution_id=exec_id,
        )
        assert recovered["id"] == first["id"]

    # User B with same execution ID gets their own isolated record and cannot see User A's row.
    other = paper_identity.create_workflow_deliverable(
        caller_b,
        workflow_type="research_gap_analysis",
        title="Gap Study B",
        question="Q?",
        workspace_id=WS_B,
        scoped_paper_ids=[P2],
        output_payload={"status": "completed", "gap_candidates": []},
        workflow_execution_id=exec_id,
    )
    assert other["id"] != first["id"]
    assert other["owner_id"] == USER_B
    assert len(post_calls) == 2

    def save_version(text):
        return paper_identity.create_workflow_deliverable(
            caller_a, workflow_type="literature_review", title="Review", question="Topic",
            workspace_id=WS_A, scoped_paper_ids=[P1],
            output_payload={"sections": [{"content": text}]},
        )["id"]

    original = save_version("first")
    assert save_version("first") == original
    assert save_version("edited") != original
