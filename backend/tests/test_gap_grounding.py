"""Exercise the workflow from retrieved rows to the public response, offline."""

import json
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from backend import pipeline, research_workflow_eval as fixtures, research_workflows as workflows

AUTHOR = "Our study is limited to daylight images of urban road traffic."
TRIAL = "We evaluated RetinaNet on UrbanSet for object detection."
SECOND = "We tested Faster RCNN on RoadSet for object detection."


def row(text, pid="a", cid="chunk", **metadata):
    return {"text": text, "chunk_id": cid, "metadata": {
        "paper_uuid": pid, "paper_id": pid, "generation_id": "published",
        "owner_id": "owner", "page": 4, "section": "Limitations", **metadata,
    }}


@pytest.fixture
def analyze(monkeypatch):
    profiles = {pid: {"paper_id": pid, "title": f"Study {pid}", "vector_generation_id": "published",
                      "doi": f"10.1234/{pid}"} for pid in ("a", "b")}
    monkeypatch.setattr(pipeline, "_load_paper_profiles", lambda *_: profiles)
    monkeypatch.setattr(pipeline, "_consistent_graph_generations_for_papers", lambda *_: {"a": "g"})
    monkeypatch.setattr(pipeline, "get_ingestion_status", lambda *_: {})
    monkeypatch.setattr(pipeline, "_fetch_consistent_canonical_subgraph", lambda *_, **kw: {"triples": [
        {"paper_id": "a", "chunk_id": "chunk", "generation_id": "g", "evidence": "Invented graph quotation"},
    ]})

    def run(*rows, question="Research gaps", model=None, duplicate=False):
        if duplicate:
            profiles["b"]["doi"] = "https://doi.org/10.1234/A"
        monkeypatch.setattr(pipeline, "get_paper_chunks", lambda *_, **kw: list(rows))
        monkeypatch.setenv("GEMINI_API_KEY", "test" if model else "")
        monkeypatch.setattr(pipeline.GeminiProvider, "complete", lambda *_, **kw: json.dumps(model))
        return workflows.run_research_workflow(
            "owner", workflows.WorkflowRequest(workflow_type="research_gap_analysis", question=question,
                                               allow_external_gap_ranking=model is not None), ["a", "b"]
        )

    return run


@pytest.mark.parametrize("text", [
    "", "Limitations include high multi-hop laten",
    "Our study is limited to corrupted � extracted content.",
    "Future work will evaluate a method on ...",
    "Previous studies suggest future work should investigate optical systems.",
    "This paper surveys limitations of other published approaches to detection.",
    "Our study is not limited to daylight images of urban traffic.",
    "The small sample size limits the generalizability of their findings.",
    "Previous studies argued that our results may not generalize to other regions.",
    "Their experiments were restricted to a single benchmark dataset.",
    "We did not evaluate the consequences of the.",
])
def test_insufficient_or_malformed(analyze, text):
    result = analyze(row(text))
    assert result.status == "insufficient_evidence"
    assert not result.claims and not result.citations
    assert result.gap_candidates[0].evidence_strength == "insufficient"
    assert not result.gap_candidates[0].citation_ids


@pytest.mark.parametrize("metadata", [
    {"owner_id": "other"}, {"paper_id": "b"}, {"generation_id": "old"},
    {"doi": "10.1234/other"}, {"page": -4}, {"access_type": "metadata_only"},
])
def test_ambiguous_or_stale_identity(analyze, metadata):
    assert not analyze(row(AUTHOR, **metadata)).claims


def test_irrelevant_or_invented_claim_cannot_reuse_a_valid_id(analyze):
    fake = {"candidates": [{"title": "Unsupported diagnosis", "gap_status": "author_reported_open_problem",
                            "description": "Invented limitation.", "citation_ids": ["S1"]}]}
    assert not analyze(row(AUTHOR), question="Cancer diagnosis", model=fake).claims
    result = analyze(row(AUTHOR), row("This experiment measured precision for all classes.", "b"), model=fake)
    assert "Invented" not in result.model_dump_json()
    assert result.model_metadata["llm_used"] is False
    assert result.gap_candidates[0].supporting_passages == [AUTHOR]
    assert result.evidence_ledger[0].retrieval_source == "vector"


def test_exact_author_span_and_duplicate_sources(analyze):
    quote = AUTHOR.replace("daylight images", "daylight  images")
    result = analyze(row("We used traffic cameras. " + quote), row(AUTHOR, "b"), row(AUTHOR, cid="overlap"))
    assert len(result.citations) == len(result.claims) == 1
    c = result.citations[0]
    assert (c["paper_id"], c["chunk_id"], c["page"], c["supporting_passage"]) == ("a", "chunk", 4, quote)
    gap = result.gap_candidates[0]
    assert gap.gap_status == "author_reported_open_problem"
    assert gap.evidence_strength == "moderate"
    assert gap.citation_ids == ["S1"] and quote in gap.description
    assert result.claims[0].supporting_source_count == 1


def test_ranking_cannot_swap_citations_or_raise_confidence(analyze):
    result = analyze(row(AUTHOR, page=None), row("We did not test our approach in foggy weather.", cid="two"),
                     model={"ranked_ids": ["gap-2", "gap-1"]})
    assert result.model_metadata["llm_used"]
    assert [g.citation_ids for g in result.gap_candidates] == [["S2"], ["S1"]]
    assert result.gap_candidates[1].evidence_strength == "limited"


def test_only_distinct_papers_support_a_corpus_pair(analyze):
    assert not analyze(row(TRIAL), row(SECOND, cid="two")).claims
    assert not analyze(row(TRIAL), row(SECOND, "b"), duplicate=True).claims


def test_corpus_observation_checks_counterevidence(analyze):
    result = analyze(row(TRIAL), row(SECOND, "b"), row("RetinaNet was tested on RoadSet.", cid="three"))
    assert len(result.claims) == 1
    gap = result.gap_candidates[0]
    assert gap.gap_status == "corpus_observed_underexplored_combination"
    assert gap.title.startswith("Faster RCNN on UrbanSet")
    assert gap.evidence_strength == "limited" and not gap.verified_global_novelty
    assert gap.supporting_passages == [SECOND, TRIAL] and gap.citation_ids == ["S2", "S1"]


def test_cross_domain_transfer_is_a_hypothesis(analyze):
    target = "We benchmarked DenseNet on SkinSet for lesion segmentation."
    result = analyze(row(TRIAL), row(target, "b"), question="Lesion segmentation")
    assert len(result.claims) == 1
    gap = result.gap_candidates[0]
    assert gap.gap_status == "cross_domain_research_hypothesis"
    assert "validation" in gap.description and gap.evidence_strength == "limited"
    assert result.claims[0].category == "interpretation"
    assert gap.supporting_papers == ["a", "b"]


def test_graph_only_and_empty_scope_have_no_quotes(analyze):
    result = analyze()
    assert result.status == "insufficient_evidence" and not result.evidence_ledger
    assert not result.citations and not result.claims


@pytest.mark.parametrize("statement", [
    "Our study is limited to daytime measurements from a single city.",
    "We did not evaluate our approach on independent datasets.",
    "A limitation of our study is the absence of long-term follow-up.",
    "Future work should investigate the impact of sensor noise.",
    "We leave robustness testing under distribution shift for future work.",
    "We were unable to assess performance on unseen patient groups.",
    "Our experiments were restricted to a single benchmark dataset.",
    "The small sample size limits the generalizability of our findings.",
    "Our results may not generalize to other geographic regions.",
    "We have not yet evaluated performance under severe occlusion.",
    "It remains unclear whether our results extend to younger patients.",
    "Further research is needed to validate our model in rural hospitals.",
])
def test_explicit_author_statements_retain_exact_wording(analyze, statement):
    result = analyze(row(statement))
    assert result.gap_candidates[0].gap_status == "author_reported_open_problem"
    assert result.citations[0]["supporting_passage"] == statement


@pytest.mark.parametrize("invalid", ["true", "yes", 1, None])
def test_external_ranking_requires_literal_boolean(invalid):
    with pytest.raises(ValidationError):
        workflows.WorkflowRequest(workflow_type="research_gap_analysis", allow_external_gap_ranking=invalid)


def test_private_workflow_consent_is_per_request(monkeypatch):
    """Use the real workflow and fixture vector adapter, including private_upload rows."""
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    private = "Dense indexing fails to preserve exact rare biomedical gene identifiers"
    with fixtures._workflow_eval_env(), patch.object(pipeline, "GeminiProvider") as provider:
        def run(**options):
            request = workflows.WorkflowRequest(workflow_type="research_gap_analysis", **options)
            assert "allow_external_gap_ranking" not in request.model_dump()
            return workflows.run_research_workflow(fixtures.WF_EVAL_OWNER, request, [fixtures.WF_PAPER_2])

        local = run()
        assert local.citations[0]["access_type"] == "private_upload"
        assert private in local.citations[0]["supporting_passage"]
        assert local.model_metadata["ranking"] == "local"
        run(question=private, allow_external_gap_ranking=False)
        provider.assert_not_called()

        provider.return_value.complete.return_value = '{"ranked_ids":["gap-1"]}'
        approved = run(allow_external_gap_ranking=True)
        assert approved.model_metadata["ranking"] == "gemini"
        provider.return_value.complete.assert_called_once()
        sent = json.loads(provider.return_value.complete.call_args.args[0][1]["content"])
        assert private in sent["findings"]["gap-1"]
        assert fixtures.WF_EVAL_OWNER not in str(sent)
        assert fixtures.WF_PAPER_2 not in str(sent)
        assert "GraphRAG" not in str(sent)
        provider.return_value.embed.assert_not_called()
        provider.reset_mock()
        assert run().gap_candidates == local.gap_candidates
        provider.assert_not_called()


def test_no_external_fallback_when_local_retrieval_fails(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    with fixtures._workflow_eval_env(), patch.object(pipeline, "GeminiProvider") as provider, patch.object(
        pipeline, "get_paper_chunks", side_effect=pipeline.PipelineError("unavailable")
    ):
        result = workflows.run_research_workflow(
            fixtures.WF_EVAL_OWNER, workflows.WorkflowRequest(workflow_type="research_gap_analysis"),
            [fixtures.WF_PAPER_2],
        )
        assert result.status == "insufficient_evidence"
        provider.assert_not_called()


def test_publication_year_context_and_passage_vs_independent_paper_counts(monkeypatch):
    profiles = {
        "a": {"paper_id": "a", "title": "Study Alpha", "vector_generation_id": "published", "year": 2018, "doi": "10.1000/alpha"},
        "b": {"paper_id": "b", "title": "Study Beta", "vector_generation_id": "published", "year": 2021, "doi": "10.1000/beta"},
    }
    monkeypatch.setattr(pipeline, "_load_paper_profiles", lambda *_: profiles)
    monkeypatch.setattr(pipeline, "_consistent_graph_generations_for_papers", lambda *_: {})
    monkeypatch.setattr(pipeline, "get_ingestion_status", lambda *_: {})
    monkeypatch.setattr(pipeline, "_fetch_consistent_canonical_subgraph", lambda *_, **kw: {"triples": []})
    monkeypatch.setattr(pipeline, "get_paper_chunks", lambda *_, **kw: [
        row(AUTHOR, "a", "c1"),
        row(TRIAL, "a", "c2", section="Experiments"),
        row(SECOND, "b", "c3", section="Experiments"),
    ])
    monkeypatch.setenv("GEMINI_API_KEY", "")

    result = workflows.run_research_workflow(
        "owner",
        workflows.WorkflowRequest(workflow_type="research_gap_analysis", question="object detection road traffic"),
        ["a", "b"],
    )
    assert result.model_metadata["ranking"] == "local"
    author_gap = next(g for g in result.gap_candidates if g.gap_status == "author_reported_open_problem")
    assert author_gap.supporting_passages == [AUTHOR]
    assert "published in 2018" in author_gap.description
    assert "1 passage(s) across 1 independent paper(s) (of 2 selected)." == author_gap.observed_corpus_coverage

    corpus_gap = next(g for g in result.gap_candidates if g.gap_status == "corpus_observed_underexplored_combination")
    assert "(2018)" in corpus_gap.description and "(2021)" in corpus_gap.description
    assert "2 passage(s) across 2 independent paper(s) (of 2 selected)." == corpus_gap.observed_corpus_coverage
    corpus_claim = next(c for c in result.claims if c.claim_id == f"{corpus_gap.gap_id}-claim")
    assert corpus_claim.supporting_source_count == 2


@pytest.mark.parametrize(
    ("chunk_access", "profile_access", "expected_accepted"),
    [
        ("open_access_pdf", "metadata_only", False),
        ("metadata_only", "open_access_pdf", False),
        ("private_upload", "metadata_only", False),
        ("metadata_only", "private_upload", False),
        ("METADATA_ONLY", "open_access_pdf", False),
        ("open_access_pdf", " METADATA_ONLY ", False),
        ("open_access_pdf", "open_access_pdf", True),
    ],
)
def test_conflicting_metadata_only_access_type_rejected(monkeypatch, chunk_access, profile_access, expected_accepted):
    profiles = {
        "a": {
            "paper_id": "a",
            "title": "Study Alpha",
            "vector_generation_id": "published",
            "access_type": profile_access,
        }
    }
    monkeypatch.setattr(pipeline, "_load_paper_profiles", lambda *_: profiles)
    monkeypatch.setattr(pipeline, "_consistent_graph_generations_for_papers", lambda *_: {})
    monkeypatch.setattr(pipeline, "get_ingestion_status", lambda *_: {})
    monkeypatch.setattr(pipeline, "_fetch_consistent_canonical_subgraph", lambda *_, **kw: {"triples": []})
    monkeypatch.setattr(pipeline, "get_paper_chunks", lambda *_, **kw: [
        row(AUTHOR, "a", "c1", access_type=chunk_access),
    ])
    monkeypatch.setenv("GEMINI_API_KEY", "")

    result = workflows.run_research_workflow(
        "owner",
        workflows.WorkflowRequest(workflow_type="research_gap_analysis", question="Research gaps"),
        ["a"],
    )
    assert bool(result.claims) is expected_accepted
    assert bool(result.citations) is expected_accepted
