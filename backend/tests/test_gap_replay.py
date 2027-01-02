"""Synthetic export contract tests only. These are not production papers."""

import pytest

from backend.evaluation.gap_replay import inspect_replay


@pytest.fixture
def export():
    papers, gold = [], []
    for index in range(5):
        pid = f"paper-{index}"
        quote = f"Our study is limited to observations from region {index} during summer."
        chunk = {
            "chunk_id": "section", "text": quote,
            "metadata": {"paper_uuid": pid, "owner_id": "fixture", "generation_id": "v1",
                         "page": 2, "section": "Limitations", "access_type": "private_upload"},
        }
        papers.append({"owner_id": "fixture", "paper_id": pid, "title": pid,
                       "vector_generation_id": "v1", "chunks": [chunk]})
        gold.append({"paper_id": pid, "chunk_id": "section", "quote": quote})
    previous = {
        "workflow_type": "research_gap_analysis", "question": "Research gaps",
        "authorized_scope": {"workspace_id": "test", "paper_ids": [p["paper_id"] for p in papers]},
        "citations": [{"index": i, "paper_id": "paper-0", "chunk_id": "section", "page": 2,
                       "supporting_passage": gold[0]["quote"] if i == 3 else "broken fragment"} for i in (3, 5)],
        "gap_candidates": [{"title": "Fixture", "gap_status": "author_reported_open_problem",
                            "evidence_strength": "strong", "citation_ids": ["S3", "S5"]}],
    }
    return {"owner_id": "fixture", "workspace_id": "test", "papers": papers, "previous": previous, "gold": gold}


def test_replay_matches_source_identity_instead_of_position(export):
    report = inspect_replay(export)
    assert report["matches"] == {"S3": ["S1"], "S5": ["S1"]}
    assert report["before"]["citations"]["S3"]["exact"]
    assert not report["before"]["citations"]["S5"]["exact"]
    assert report["after"]["citations"]["S1"]["quote"] == export["gold"][0]["quote"]
    assert report["after"]["findings"][0]["evidence_strength"] == "moderate"
    assert report["counts"]["missed_before"] == 4 and report["counts"]["missed_after"] == 0


@pytest.mark.parametrize("field", ["paper_uuid", "owner_id", "generation_id"])
def test_replay_rejects_unrelated_rows(export, field):
    export["papers"][0]["chunks"][0]["metadata"][field] = "foreign"
    with pytest.raises(ValueError):
        inspect_replay(export)
