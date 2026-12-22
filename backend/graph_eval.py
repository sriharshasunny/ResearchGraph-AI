"""Reproducible Knowledge Graph extraction, canonicalization, and retrieval evaluation harness (Phase 9B)."""

from __future__ import annotations

import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

try:
    from . import pipeline
except ImportError:  # pragma: no cover
    import pipeline  # type: ignore[no-redef]


def _prf1(predicted: set[Any], gold: set[Any]) -> tuple[float, float, float]:
    if not predicted and not gold:
        return 1.0, 1.0, 1.0
    if not predicted or not gold:
        return 0.0, 0.0, 0.0
    tp = len(predicted & gold)
    precision = tp / len(predicted)
    recall = tp / len(gold)
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0.0 else 0.0
    return round(precision, 4), round(recall, 4), round(f1, 4)


class _EvalRecord:
    def __init__(self, row: dict[str, Any]) -> None:
        self._row = row

    def data(self) -> dict[str, Any]:
        return dict(self._row)


class _EvalSession:
    def __init__(self, store: "InMemoryEvalGraphStore") -> None:
        self._store = store

    def __enter__(self) -> "_EvalSession":
        return self

    def __exit__(self, *_args: Any) -> bool:
        return False

    def run(self, cypher: str, **params: Any) -> list[_EvalRecord]:
        return self._store.execute(cypher, **params)


class InMemoryEvalGraphStore:
    """Isolated deterministic Neo4j graph store for unit & evaluation benchmarks."""

    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def add_paper_graph(
        self,
        *,
        owner_id: str,
        paper_uuid: str,
        paper_title: str,
        generation_id: str,
        chunks: list[dict[str, Any]],
        entities: list[dict[str, Any]],
        relations: list[dict[str, Any]],
    ) -> None:
        meta = {"id": paper_uuid, "paper_uuid": paper_uuid, "title": paper_title, "authors": [], "topics": []}
        entity_nodes, facts, _ = pipeline._normalize_graph_facts(owner_id, paper_uuid, meta, entities, relations, chunks)
        paper_node = {
            "owner_id": owner_id,
            "paper_uuid": paper_uuid,
            "paper_id": paper_uuid,
            "paper_node_key": pipeline.compute_paper_node_key(owner_id, paper_uuid),
            "title": paper_title,
            "source_url": f"https://example.org/papers/{paper_uuid}",
        }
        chunk_meta_by_id = {
            str((c.get("metadata") or {}).get("chunk_id") or c.get("id")): (c.get("metadata") or {})
            for c in chunks
        }
        for fact in facts:
            cmeta = chunk_meta_by_id.get(str(fact.get("chunk_id") or ""), {})
            ev_node = {
                "evidence_id": f"{generation_id}|{fact['predicate']}|{fact['object_key']}|{fact.get('chunk_id')}",
                "owner_id": owner_id,
                "paper_uuid": paper_uuid,
                "generation_id": generation_id,
                "predicate": fact["predicate"],
                "evidence_text": fact["evidence_text"],
                "source_kind": fact["source_kind"],
                "chunk_id": fact.get("chunk_id"),
                "page": fact.get("page") if fact.get("page") is not None else cmeta.get("page"),
                "section": fact.get("section") or cmeta.get("section"),
                "confidence": fact["confidence"],
                "extraction_method": fact.get("extraction_method") or "llm_evidence_validated",
            }
            subj_node = paper_node if fact["subject_type"] == "Paper" else entity_nodes[fact["subject_key"]]
            obj_node = paper_node if fact["object_type"] == "Paper" else entity_nodes[fact["object_key"]]
            self.records.append({"p": paper_node, "ev": ev_node, "s": subj_node, "o": obj_node})

    def execute(self, cypher: str, **params: Any) -> list[_EvalRecord]:
        owner_id = params.get("owner_id")
        paper_ids = set(params.get("paper_ids") or [])
        gen_ids = set(params.get("generation_ids") or [])
        limit = int(params.get("limit") or 50)

        def _base_match(rec: dict[str, Any]) -> bool:
            p, ev, s, o = rec["p"], rec["ev"], rec["s"], rec["o"]
            if p.get("owner_id") != owner_id or ev.get("owner_id") != owner_id:
                return False
            if s.get("owner_id") != owner_id or o.get("owner_id") != owner_id:
                return False
            if paper_ids and p.get("paper_uuid") not in paper_ids:
                return False
            if gen_ids and ev.get("generation_id") not in gen_ids:
                return False
            return True

        filtered = [r for r in self.records if _base_match(r)]

        if "RETURN p, ev, s, o" in cypher:
            return [_EvalRecord(r) for r in filtered[:limit]]

        if "RETURN coalesce(e.entity_key, e.key) AS id" in cypher:
            q_low = str(params.get("query") or "").lower()
            etype_filter = params.get("entity_type")
            out: list[_EvalRecord] = []
            for r in filtered:
                for node in (r["s"], r["o"]):
                    if "entity_key" not in node:
                        continue
                    if etype_filter and node.get("entity_type") != etype_filter:
                        continue
                    hay = [node.get("canonical_name", ""), node.get("normalized_name", "")] + list(node.get("aliases") or [])
                    if any(q_low in str(h).lower() for h in hay):
                        out.append(
                            _EvalRecord({
                                "id": node["entity_key"],
                                "label": node["canonical_name"],
                                "type": node["entity_type"],
                                "paperId": r["p"]["paper_uuid"],
                                "sourceUrl": r["p"].get("source_url"),
                                "generation_id": r["ev"]["generation_id"],
                                "owner_id": owner_id,
                                "p_owner_id": owner_id,
                                "ev_owner_id": owner_id,
                            })
                        )
            return out[:limit]

        if "AS via_entity" in cypher:
            seed_keys = set(params.get("seed_keys") or [])
            out_hop2: list[_EvalRecord] = []
            # Find papers linked to any seed entity, then emit other entities supported by the same paper
            for r1 in filtered:
                seed = r1["o"] if "entity_key" in r1["o"] and r1["o"]["entity_key"] in seed_keys else None
                if not seed:
                    continue
                for r2 in filtered:
                    if r2["p"]["paper_uuid"] != r1["p"]["paper_uuid"]:
                        continue
                    nbr = r2["o"] if "entity_key" in r2["o"] else None
                    if not nbr or nbr["entity_key"] == seed["entity_key"]:
                        continue
                    out_hop2.append(
                        _EvalRecord({
                            "paper_id": r2["p"]["paper_uuid"],
                            "paper_title": r2["p"]["title"],
                            "via_entity": seed["canonical_name"],
                            "entity_key": nbr["entity_key"],
                            "entity": nbr["canonical_name"],
                            "entity_type": nbr["entity_type"],
                            "relation": r2["ev"]["predicate"],
                            "evidence": r2["ev"]["evidence_text"],
                            "chunk_id": r2["ev"]["chunk_id"],
                            "page": r2["ev"].get("page"),
                            "section": r2["ev"].get("section"),
                            "confidence": r2["ev"].get("confidence"),
                            "g1": r1["ev"]["generation_id"],
                            "g2": r2["ev"]["generation_id"],
                            "p_owner_id": owner_id,
                            "e_owner_id": owner_id,
                            "ev_owner_id": owner_id,
                        })
                    )
            return out_hop2[:limit]

        # Standard entity term match (hop 1 / _query_graph)
        terms = [str(t).lower() for t in (params.get("terms") or [])]
        matched: list[_EvalRecord] = []
        for r in filtered:
            for node in (r["s"], r["o"]):
                if "entity_key" not in node:
                    continue
                hay = [node.get("canonical_name", "")] + list(node.get("aliases") or [])
                if any(term in str(h).lower() for term in terms for h in hay):
                    matched.append(
                        _EvalRecord({
                            "paper_id": r["p"]["paper_uuid"],
                            "paper_title": r["p"]["title"],
                            "entity_key": node["entity_key"],
                            "relation": r["ev"]["predicate"],
                            "entity": node["canonical_name"],
                            "entity_type": node["entity_type"],
                            "evidence": r["ev"]["evidence_text"],
                            "chunk_id": r["ev"]["chunk_id"],
                            "page": r["ev"].get("page"),
                            "section": r["ev"].get("section"),
                            "confidence": r["ev"].get("confidence"),
                            "extraction_method": r["ev"].get("extraction_method"),
                            "generation_id": r["ev"]["generation_id"],
                            "p_owner_id": owner_id,
                            "n_owner_id": owner_id,
                            "r_owner_id": owner_id,
                            "ev_owner_id": owner_id,
                            "e_owner_id": owner_id,
                        })
                    )
        return matched[:limit]


class _EvalDriver:
    def __init__(self, store: InMemoryEvalGraphStore) -> None:
        self._store = store

    def session(self, **_kwargs: Any) -> _EvalSession:
        return _EvalSession(self._store)

    def close(self) -> None:
        return None


GRAPH_EVAL_OWNER = "00000000-0000-4000-8000-000000000099"

DEFAULT_GRAPH_EVAL_FIXTURES: list[dict[str, Any]] = [
    {
        "paper_uuid": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1",
        "title": "Hybrid RAG Architectures for Biomedical Benchmarks",
        "chunks": [
            {
                "id": "g-ev-c1",
                "text": "Our BERT model pipeline uses Reciprocal Rank Fusion and evaluates F1 score on BioASQ.",
                "metadata": {"chunk_id": "g-ev-c1", "page": 2, "section": "Methods"},
            }
        ],
        "llm_response": {
            "entities": [
                {"type": "Model", "name": "BERT model", "aliases": ["BERT"]},
                {"type": "Algorithm", "name": "Reciprocal Rank Fusion"},
                {"type": "Dataset", "name": "BioASQ benchmark", "aliases": ["BioASQ"]},
                {"type": "Metric", "name": "F1 score"},
                {"type": "Dataset", "name": "HallucinatedCorpus"},  # absent from text -> should reject
            ],
            "relationships": [
                {
                    "source_type": "Paper",
                    "source_name": "Hybrid RAG Architectures for Biomedical Benchmarks",
                    "target_type": "Model",
                    "target_name": "BERT model",
                    "type": "USES_MODEL",
                    "evidence": "Our BERT model pipeline",
                    "chunk_id": "g-ev-c1",
                    "confidence": 0.94,
                },
                {
                    "source_type": "Paper",
                    "source_name": "Hybrid RAG Architectures for Biomedical Benchmarks",
                    "target_type": "Algorithm",
                    "target_name": "Reciprocal Rank Fusion",
                    "type": "USES_ALGORITHM",
                    "evidence": "uses Reciprocal Rank Fusion",
                    "chunk_id": "g-ev-c1",
                    "confidence": 0.91,
                },
                {
                    "source_type": "Paper",
                    "source_name": "Hybrid RAG Architectures for Biomedical Benchmarks",
                    "target_type": "Dataset",
                    "target_name": "BioASQ benchmark",
                    "type": "USES_DATASET",
                    "evidence": "evaluates F1 score on BioASQ",
                    "chunk_id": "g-ev-c1",
                    "confidence": 0.9,
                },
                {
                    "source_type": "Paper",
                    "source_name": "Hybrid RAG Architectures for Biomedical Benchmarks",
                    "target_type": "Metric",
                    "target_name": "F1 score",
                    "type": "REPORTS_METRIC",
                    "evidence": "evaluates F1 score on BioASQ",
                    "chunk_id": "g-ev-c1",
                    "confidence": 0.89,
                },
                {
                    "source_type": "Paper",
                    "source_name": "Hybrid RAG Architectures for Biomedical Benchmarks",
                    "target_type": "Dataset",
                    "target_name": "HallucinatedCorpus",
                    "type": "USES_DATASET",
                    "evidence": "This unsupported sentence is nowhere in the excerpt.",
                    "chunk_id": "g-ev-c1",
                    "confidence": 0.99,
                },
            ],
        },
        "expected_entities": {("Model", "bert"), ("Algorithm", "reciprocal rank fusion"), ("Dataset", "bioasq"), ("Metric", "f1")},
        "expected_relations": {
            ("USES_MODEL", "bert", "g-ev-c1"),
            ("USES_ALGORITHM", "reciprocal rank fusion", "g-ev-c1"),
            ("USES_DATASET", "bioasq", "g-ev-c1"),
            ("REPORTS_METRIC", "f1", "g-ev-c1"),
        },
        "rejected_candidate_count": 1,
    },
    {
        "paper_uuid": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2",
        "title": "Cross-Lingual Encoder Transfer in Scientific QA",
        "chunks": [
            {
                "id": "g-ev-c2",
                "text": "Fine-tuning Bidirectional Encoder Representations from Transformers addresses Fact Verification on BioASQ.",
                "metadata": {"chunk_id": "g-ev-c2", "page": 4, "section": "Experiments"},
            }
        ],
        "llm_response": {
            "entities": [
                {"type": "Model", "name": "Bidirectional Encoder Representations from Transformers"},
                {"type": "ResearchTask", "name": "Fact Verification"},
                {"type": "Dataset", "name": "BioASQ"},
            ],
            "relationships": [
                {
                    "source_type": "Paper",
                    "source_name": "Cross-Lingual Encoder Transfer in Scientific QA",
                    "target_type": "Model",
                    "target_name": "Bidirectional Encoder Representations from Transformers",
                    "type": "USES_MODEL",
                    "evidence": "Fine-tuning Bidirectional Encoder Representations from Transformers",
                    "chunk_id": "g-ev-c2",
                    "confidence": 0.93,
                },
                {
                    "source_type": "Paper",
                    "source_name": "Cross-Lingual Encoder Transfer in Scientific QA",
                    "target_type": "ResearchTask",
                    "target_name": "Fact Verification",
                    "type": "ADDRESSES_TASK",
                    "evidence": "addresses Fact Verification on BioASQ",
                    "chunk_id": "g-ev-c2",
                    "confidence": 0.88,
                },
                {
                    "source_type": "Paper",
                    "source_name": "Cross-Lingual Encoder Transfer in Scientific QA",
                    "target_type": "Dataset",
                    "target_name": "BioASQ",
                    "type": "USES_DATASET",
                    "evidence": "addresses Fact Verification on BioASQ",
                    "chunk_id": "g-ev-c2",
                    "confidence": 0.92,
                },
            ],
        },
        "expected_entities": {("Model", "bert"), ("ResearchTask", "fact verification"), ("Dataset", "bioasq")},
        "expected_relations": {
            ("USES_MODEL", "bert", "g-ev-c2"),
            ("ADDRESSES_TASK", "fact verification", "g-ev-c2"),
            ("USES_DATASET", "bioasq", "g-ev-c2"),
        },
        "rejected_candidate_count": 0,
    },
]

EXPECTED_SHARED_CROSS_PAPER: set[tuple[str, str]] = {
    ("Model", "bert"),
    ("Dataset", "bioasq"),
}


@contextmanager
def _eval_graph_environment(fixtures: list[dict[str, Any]]):
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        store = InMemoryEvalGraphStore()
        paper_ids: list[str] = []
        with (
            patch.object(pipeline, "_root", return_value=tmp_root),
            patch.object(pipeline, "_neo4j_driver", side_effect=lambda: _EvalDriver(store)),
            patch.dict(os.environ, {"GEMINI_API_KEY": "eval-dummy-key"}),
        ):
            for idx, item in enumerate(fixtures, start=1):
                pid = item["paper_uuid"]
                paper_ids.append(pid)
                vgen = f"vgen_00000{idx}_{pid[:12]}"
                ggen = f"ggen_00000{idx}_{pid[:12]}"
                meta = {"id": pid, "paper_uuid": pid, "title": item["title"], "authors": [], "topics": []}
                with patch.object(pipeline.GeminiProvider, "complete", return_value=json.dumps(item["llm_response"])):
                    entities, relations = pipeline._extract_graph(meta, item["chunks"])
                store.add_paper_graph(
                    owner_id=GRAPH_EVAL_OWNER,
                    paper_uuid=pid,
                    paper_title=item["title"],
                    generation_id=ggen,
                    chunks=item["chunks"],
                    entities=entities,
                    relations=relations,
                )
                pipeline._save_status(
                    GRAPH_EVAL_OWNER,
                    pid,
                    paper_uuid=pid,
                    paper=meta,
                    status="ready",
                    vector_ready=True,
                    vector_generation_seq=idx,
                    vector_generation_id=vgen,
                    graph_ready=True,
                    graph_generation_seq=idx,
                    graph_generation_id=ggen,
                    source_vector_generation_id=vgen,
                )
            yield store, paper_ids


def run_graph_evaluation_benchmark(fixtures: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Run reproducible extraction, canonicalization, cross-paper discovery, and query latency checks."""
    dataset = fixtures or DEFAULT_GRAPH_EVAL_FIXTURES
    predicted_entities_all: set[tuple[str, str]] = set()
    gold_entities_all: set[tuple[str, str]] = set()
    predicted_rels_all: set[tuple[str, str, str]] = set()
    gold_rels_all: set[tuple[str, str, str]] = set()
    aligned_rel_count = 0
    total_rel_count = 0
    total_noisy_candidates = sum(int(item.get("rejected_candidate_count") or 0) for item in dataset)
    rejected_noisy_count = 0
    canonical_model_keys: set[str] = set()

    with patch.dict(os.environ, {"GEMINI_API_KEY": "eval-dummy-key"}):
        for item in dataset:
            pid = item["paper_uuid"]
            meta = {"id": pid, "paper_uuid": pid, "title": item["title"], "authors": [], "topics": []}
            chunk_texts = {str(c["id"]): str(c["text"]) for c in item["chunks"]}
            with patch.object(pipeline.GeminiProvider, "complete", return_value=json.dumps(item["llm_response"])):
                entities, relations = pipeline._extract_graph(meta, item["chunks"])
            ent_nodes, _, _ = pipeline._normalize_graph_facts(GRAPH_EVAL_OWNER, pid, meta, entities, relations, item["chunks"])
            ent_name_by_key = {e["key"]: e["name"].casefold() for e in entities}

            for e in entities:
                predicted_entities_all.add((e["type"], e["name"].casefold()))
            for e_node in ent_nodes.values():
                if e_node["entity_type"] == "Model" and "bert" in e_node["normalized_name"]:
                    canonical_model_keys.add(e_node["entity_key"])
            for rel in relations:
                if rel.get("source_kind") != "chunk":
                    continue
                total_rel_count += 1
                target_name = ent_name_by_key.get(rel["target_key"], rel["target_key"])
                cid = str(rel.get("chunk_id") or "")
                predicted_rels_all.add((rel["type"], target_name, cid))
                if cid in chunk_texts and pipeline._evidence_matches_chunk(str(rel.get("evidence") or ""), chunk_texts[cid]):
                    aligned_rel_count += 1

            gold_entities_all |= set(item["expected_entities"])
            gold_rels_all |= set(item["expected_relations"])
            rejected_noisy_count += max(
                0,
                len(item["llm_response"]["relationships"]) - len([r for r in relations if r.get("source_kind") == "chunk"]),
            )

    ent_p, ent_r, ent_f1 = _prf1(predicted_entities_all, gold_entities_all)
    rel_p, rel_r, rel_f1 = _prf1(predicted_rels_all, gold_rels_all)
    dedup_accuracy = 1.0 if len(canonical_model_keys) == 1 else 0.0
    evidence_alignment_acc = round(aligned_rel_count / max(total_rel_count, 1), 4)
    unsupported_rejection_rate = round(
        rejected_noisy_count / max(total_noisy_candidates, 1), 4
    ) if total_noisy_candidates else 1.0

    # Retrieval & cross-paper discovery timing on consistent in-memory Neo4j store
    t0 = time.perf_counter()
    with _eval_graph_environment(dataset) as (_store, paper_ids):
        insights = pipeline.discover_graph_insights(
            GRAPH_EVAL_OWNER,
            paper_ids=paper_ids,
            query="BERT BioASQ",
            max_hops=2,
        )
        search_hits = pipeline.get_graph_search(GRAPH_EVAL_OWNER, "BERT", paper_ids=paper_ids)
    query_latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    discovered_shared = {
        (item["entity_type"], item["entity"].casefold())
        for item in insights.get("shared_entities", [])
    }
    shared_p, shared_r, shared_f1 = _prf1(discovered_shared, EXPECTED_SHARED_CROSS_PAPER)
    coverage = round(len(insights.get("paper_ids", [])) / max(len(dataset), 1), 4)

    return {
        "papers_evaluated": len(dataset),
        "entity_precision": ent_p,
        "entity_recall": ent_r,
        "entity_f1": ent_f1,
        "relation_precision": rel_p,
        "relation_recall": rel_r,
        "relation_f1": rel_f1,
        "evidence_alignment_accuracy": evidence_alignment_acc,
        "entity_deduplication_accuracy": dedup_accuracy,
        "unsupported_relationship_rejection_rate": unsupported_rejection_rate,
        "cross_paper_connection_precision": shared_p,
        "cross_paper_connection_recall": shared_r,
        "cross_paper_connection_f1": shared_f1,
        "graph_result_coverage": coverage,
        "search_hits_returned": len(search_hits),
        "multihop_paths_returned": len(insights.get("multihop_paths", [])),
        "graph_query_latency_ms": query_latency_ms,
    }


def evaluate_live_graph_dataset(
    owner_id: str,
    paper_ids: list[str],
    expected_shared_entities: set[tuple[str, str]] | None = None,
    query: str | None = None,
) -> dict[str, Any]:
    """Run read-only coverage & cross-paper discovery metrics against configured real Neo4j data."""
    t0 = time.perf_counter()
    insights = pipeline.discover_graph_insights(owner_id, paper_ids=paper_ids, query=query, max_hops=2)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    discovered = {(item["entity_type"], item["entity"].casefold()) for item in insights.get("shared_entities", [])}
    out: dict[str, Any] = {
        "indexed": insights.get("indexed", False),
        "graph_consistent": insights.get("graph_consistent", False),
        "paper_count_requested": len(paper_ids),
        "paper_count_consistent": len(insights.get("paper_ids", [])),
        "coverage": round(len(insights.get("paper_ids", [])) / max(len(paper_ids), 1), 4),
        "shared_entity_count": len(discovered),
        "graph_connection_count": len(insights.get("graph_connections", [])),
        "graph_query_latency_ms": elapsed_ms,
    }
    if expected_shared_entities is not None:
        sp, sr, sf1 = _prf1(discovered, expected_shared_entities)
        out.update({"cross_paper_precision": sp, "cross_paper_recall": sr, "cross_paper_f1": sf1})
    return out


if __name__ == "__main__":  # pragma: no cover
    metrics = run_graph_evaluation_benchmark()
    print(f"ResearchGraph Phase 9B Graph Evaluation (papers={metrics['papers_evaluated']})")
    for key, val in metrics.items():
        if key != "papers_evaluated":
            print(f"- {key}: {val}")
