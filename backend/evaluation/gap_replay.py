"""Offline, read-only comparison of an authorized five-paper export.

Run in a separate process with python -m backend.evaluation.gap_replay PRIVATE.json.
Keep the input outside Git. The JSON object must contain owner_id, workspace_id,
previous (original workflow response), papers (five canonical profiles with
owner_id, paper_id, title, vector_generation_id and chunks in stored order).
Each chunk needs chunk_id, text and original metadata including owner_id,
paper_uuid, generation_id, page and section when available. Optional gold is
a list of manually verified author statements with paper_id, chunk_id and quote.
The CLI prints counts only. inspect_replay returns the private comparison in
memory for authorized review. No staging credentials, database or model needed.
"""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

from backend import pipeline, research_workflows as workflows


def require(condition):
    if not condition:
        raise ValueError("Invalid or inconsistent replay scope or provenance")


def inspect_replay(snapshot):
    owner, workspace = snapshot["owner_id"], snapshot["workspace_id"]
    previous = snapshot["previous"]
    scope = previous["authorized_scope"]
    ids = scope["paper_ids"]
    require(owner and workspace and workspace == scope["workspace_id"])
    require(previous["workflow_type"] == "research_gap_analysis")
    profiles = {p["paper_id"]: p for p in snapshot["papers"]}
    require(len(snapshot["papers"]) == len(ids) == len(profiles) == 5 and set(ids) == set(profiles))
    sources = {}
    for pid, profile in profiles.items():
        require(pid and profile["owner_id"] == owner and profile["vector_generation_id"] and profile["chunks"])
        for chunk in profile["chunks"]:
            meta = chunk["metadata"]
            key = pid, chunk["chunk_id"]
            require(key not in sources and key[1] and chunk["text"])
            require(meta["owner_id"] == owner and meta["paper_uuid"] == pid)
            require(meta["generation_id"] == profile["vector_generation_id"])
            require(meta.get("chunk_id", key[1]) == key[1])
            sources[key] = chunk

    def read_chunks(caller, pid, limit):
        require(caller == owner and pid in profiles)
        return profiles[pid]["chunks"][:limit]

    request = workflows.WorkflowRequest(
        workflow_type="research_gap_analysis", question=previous["question"],
        workspace_id=workspace, paper_ids=ids,
    )
    with (
        patch.object(pipeline, "_load_paper_profiles", return_value=profiles),
        patch.object(pipeline, "get_paper_chunks", side_effect=read_chunks),
        patch.object(pipeline, "get_ingestion_status", return_value={}),
        patch.object(pipeline, "_consistent_graph_generations_for_papers", return_value={}),
        patch.object(pipeline, "GeminiProvider", side_effect=AssertionError("External AI disabled")),
    ):
        current = workflows.run_research_workflow(owner, request, ids).model_dump()

    def summarize(response):
        citations = {}
        for item in response["citations"]:
            label = f"S{item['index']}"
            key = item["paper_id"], item["chunk_id"]
            quote = item["supporting_passage"]
            require(label not in citations and key[0] in profiles)
            source = sources.get(key)
            citations[label] = {
                "paper_id": key[0], "chunk_id": key[1], "page": item.get("page"), "quote": quote,
                "exact": bool(source and quote and quote in source["text"]
                              and item.get("page") == source["metadata"].get("page")),
            }
        return {
            "citations": citations,
            "findings": [{field: gap[field] for field in ("title", "gap_status", "evidence_strength", "citation_ids")}
                         for gap in response["gap_candidates"]],
        }

    before, after = summarize(previous), summarize(current)
    require(all(c["exact"] for c in after["citations"].values()))
    matches = {
        label: [new for new, c in after["citations"].items()
                if (c["paper_id"], c["chunk_id"]) == (old["paper_id"], old["chunk_id"])]
        for label, old in before["citations"].items()
    }
    gold = set()
    for ref in snapshot.get("gold", []):
        key = ref["paper_id"], ref["chunk_id"]
        require(key in sources and ref["quote"] and ref["quote"] in sources[key]["text"])
        gold.add((*key, ref["quote"]))

    def missed(report):
        cited = {
            (c["paper_id"], c["chunk_id"], c["quote"])
            for gap in report["findings"] if gap["gap_status"] == "author_reported_open_problem"
            for label in gap["citation_ids"] if (c := report["citations"].get(label)) and c["exact"]
        }
        return sum(not any(p == pid and k == cid and text in quote for p, k, quote in cited)
                   for pid, cid, text in gold) if gold else None

    return {"before": before, "after": after, "matches": matches, "counts": {
        "before_citations": len(before["citations"]), "after_citations": len(after["citations"]),
        "gold": len(gold), "missed_before": missed(before), "missed_after": missed(after),
    }}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(inspect_replay(json.loads(args.snapshot.read_text(encoding="utf-8")))["counts"]))
    except Exception:
        raise SystemExit("Replay failed. Check the authorized export and source identities.") from None
