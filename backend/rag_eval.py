"""Reproducible retrieval evaluation harness for ResearchGraph AI Phase 9A RAG."""

from __future__ import annotations

import math
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable
from unittest.mock import patch

try:
    from . import pipeline
except ImportError:  # pragma: no cover - direct script execution support
    import pipeline  # type: ignore[no-redef]


def precision_at_k(retrieved_ids: list[str], relevant_ids: set[str], k: int = 5) -> float:
    """Fraction of top-k retrieved chunks that belong to relevant_ids."""
    if k <= 0:
        return 0.0
    top = retrieved_ids[:k]
    if not top:
        return 0.0
    hits = sum(1 for cid in top if cid in relevant_ids)
    return hits / len(top)


def recall_at_k(retrieved_ids: list[str], relevant_ids: set[str], k: int = 5) -> float:
    """Fraction of relevant_ids present in the top-k retrieved chunks."""
    if not relevant_ids or k <= 0:
        return 0.0
    top = set(retrieved_ids[:k])
    hits = sum(1 for cid in relevant_ids if cid in top)
    return hits / len(relevant_ids)


def mrr(retrieved_ids: list[str], relevant_ids: set[str]) -> float:
    """Mean Reciprocal Rank for a single query (1/rank of first relevant hit)."""
    for rank, cid in enumerate(retrieved_ids, start=1):
        if cid in relevant_ids:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(
    retrieved_ids: list[str],
    graded_relevance: dict[str, float] | set[str],
    k: int = 5,
) -> float:
    """Normalized Discounted Cumulative Gain @ K supporting binary sets or graded maps."""
    if k <= 0:
        return 0.0
    rel_map: dict[str, float] = (
        {cid: 1.0 for cid in graded_relevance}
        if isinstance(graded_relevance, set)
        else {str(cid): float(score) for cid, score in graded_relevance.items()}
    )
    if not rel_map:
        return 0.0

    def _dcg(ranked: Iterable[str]) -> float:
        total = 0.0
        for idx, cid in enumerate(ranked, start=1):
            gain = rel_map.get(cid, 0.0)
            if gain > 0.0:
                total += ((2.0 ** gain) - 1.0) / math.log2(idx + 1)
        return total

    actual_dcg = _dcg(retrieved_ids[:k])
    ideal_gains = sorted((g for g in rel_map.values() if g > 0.0), reverse=True)[:k]
    ideal_dcg = sum(((2.0 ** g) - 1.0) / math.log2(idx + 1) for idx, g in enumerate(ideal_gains, start=1))
    if ideal_dcg <= 0.0:
        return 0.0
    return actual_dcg / ideal_dcg


def _cosine_distance(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 1.0
    sim = max(-1.0, min(1.0, dot / (norm_a * norm_b)))
    return max(0.0, 1.0 - sim)


def _match_where(meta: dict[str, Any], where: dict[str, Any] | None) -> bool:
    if not where:
        return True
    if "$and" in where:
        return all(_match_where(meta, clause) for clause in where["$and"])
    if "$or" in where:
        return any(_match_where(meta, clause) for clause in where["$or"])
    return all(meta.get(key) == val for key, val in where.items())


class InMemoryEvalCollection:
    """Minimal Chroma-compatible in-memory collection implementing .query and .get with strict `where`."""

    def __init__(self, *, model: str = "eval-semantic-v1", dimension: int = 8) -> None:
        self.metadata = {
            "hnsw:space": "cosine",
            "rg:embedding_model": model,
            "rg:embedding_dimension": dimension,
            "rg:schema_version": "2",
        }
        self._records: list[dict[str, Any]] = []

    def add(
        self,
        *,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict[str, Any]],
        embeddings: list[list[float]],
    ) -> None:
        for rec_id, doc, meta, emb in zip(ids, documents, metadatas, embeddings):
            self._records.append(
                {
                    "id": rec_id,
                    "document": doc,
                    "metadata": dict(meta),
                    "embedding": [float(v) for v in emb],
                }
            )

    def upsert(
        self,
        *,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict[str, Any]],
        embeddings: list[list[float]],
    ) -> None:
        if not (len(ids) == len(documents) == len(metadatas) == len(embeddings)):
            raise ValueError("upsert arrays must have identical lengths")
        by_id = {row["id"]: row for row in self._records}
        for rec_id, doc, meta, emb in zip(ids, documents, metadatas, embeddings):
            by_id[rec_id] = {
                "id": rec_id,
                "document": doc,
                "metadata": dict(meta),
                "embedding": [float(v) for v in emb],
            }
        self._records = list(by_id.values())

    def delete(self, *, where: dict[str, Any]) -> None:
        self._records = [
            row for row in self._records
            if not _match_where(row["metadata"], where)
        ]

    def count(self) -> int:
        return len(self._records)

    def get(
        self,
        *,
        where: dict[str, Any] | None = None,
        limit: int | None = None,
        offset: int = 0,
        include: list[str] | None = None,
    ) -> dict[str, Any]:
        matched = [r for r in self._records if _match_where(r["metadata"], where)]
        matched = matched[max(0, offset):]
        if limit is not None:
            matched = matched[:limit]
        requested = set(include or ("documents", "metadatas"))
        result: dict[str, Any] = {"ids": [r["id"] for r in matched]}
        if "documents" in requested:
            result["documents"] = [r["document"] for r in matched]
        if "metadatas" in requested:
            result["metadatas"] = [dict(r["metadata"]) for r in matched]
        if "embeddings" in requested:
            result["embeddings"] = [list(r["embedding"]) for r in matched]
        return result

    def query(
        self,
        *,
        query_embeddings: list[list[float]],
        n_results: int = 8,
        where: dict[str, Any] | None = None,
        include: list[str] | None = None,
    ) -> dict[str, Any]:
        del include
        qvec = query_embeddings[0]
        scored = [
            (_cosine_distance(qvec, r["embedding"]), r)
            for r in self._records
            if _match_where(r["metadata"], where)
        ]
        scored.sort(key=lambda pair: (pair[0], str(pair[1]["id"])))
        top = scored[:n_results]
        return {
            "ids": [[item[1]["id"] for item in top]],
            "documents": [[item[1]["document"] for item in top]],
            "metadatas": [[dict(item[1]["metadata"]) for item in top]],
            "distances": [[item[0] for item in top]],
        }


# 8-dimensional deterministic concept space for synthetic semantic similarity evaluation:
# [0]=rag/retrieval, [1]=graph/kg, [2]=vision/vit, [3]=quantization/efficiency,
# [4]=evaluation/benchmarks, [5]=medical/biomedical, [6]=attention/positional, [7]=limitations/failure
_CONCEPT_GROUPS: list[tuple[str, ...]] = [
    ("retrieval", "rag", "passage", "chunk", "dense", "citation", "grounding", "hybrid"),
    ("graph", "neo4j", "knowledge", "entity", "relationship", "subgraph", "triple", "cypher"),
    ("vision", "image", "vit", "patch", "classification", "visual", "convolutional"),
    ("quantization", "qlora", "nf4", "memory", "lora", "adapter", "latency", "parameter"),
    ("benchmark", "dataset", "f1", "accuracy", "mrr", "recall", "precision", "evaluation"),
    ("clinical", "medical", "pubmed", "biomedical", "diagnosis", "radiology", "patient"),
    ("attention", "rope", "rotary", "positional", "context", "window", "token", "transformer"),
    ("limitation", "contradiction", "hallucination", "failure", "error", "out-of-domain", "bias"),
]


class DeterministicEvalEmbedder:
    """Concept-weighted deterministic embedder for reproducible unit/eval benchmarks."""

    model = "eval-semantic-v1"
    dimension = 8

    def embed(
        self,
        texts: list[str],
        *,
        task_type: str = "RETRIEVAL_DOCUMENT",
        expected_dimension: int | None = None,
        **_kw: object,
    ) -> list[list[float]]:
        del task_type, expected_dimension, _kw
        vectors: list[list[float]] = []
        for text in texts:
            lower = text.lower()
            vec = [0.05] * 8
            for idx, keywords in enumerate(_CONCEPT_GROUPS):
                hits = sum(1 for kw in keywords if kw in lower)
                if hits:
                    vec[idx] += float(hits)
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


def simple_lexical_overlap_reranker(question: str, texts: list[str]) -> list[float]:
    """Deterministic cross-encoder-style proxy scoring exact term coverage + phrase match."""
    q_terms = pipeline._tokenize_technical_terms(question)
    q_set = set(q_terms)
    q_lower = question.lower()
    scores: list[float] = []
    for doc in texts:
        d_tokens = pipeline._tokenize_technical_terms(doc)
        d_set = set(d_tokens)
        overlap = len(q_set & d_set) / max(len(q_set), 1)
        exact_bonus = 0.25 if any(tok in doc.lower() and len(tok) >= 4 for tok in q_set) else 0.0
        bigram_bonus = 0.0
        if len(q_terms) >= 2:
            for i in range(len(q_terms) - 1):
                if f"{q_terms[i]} {q_terms[i + 1]}" in q_lower and f"{q_terms[i]} {q_terms[i + 1]}" in doc.lower():
                    bigram_bonus += 0.2
        scores.append(overlap + exact_bonus + bigram_bonus)
    return scores


EVAL_OWNER_ID = "eval-owner-9a"

DEFAULT_EVAL_CORPUS: list[dict[str, Any]] = [
    {
        "paper_uuid": "eval-paper-rag",
        "title": "Grounded Hybrid RAG for Scientific Literature",
        "doi": "10.1000/eval.rag.2025",
        "access_type": "open_access_pdf",
        "chunks": [
            {
                "chunk_id": "rag-c1",
                "page": 2,
                "section": "Methods",
                "text": "Hybrid dense plus Okapi BM25 lexical retrieval fused via Reciprocal Rank Fusion (RRF-60) recovered rare identifier tokens missed by dense passage vectors.",
            },
            {
                "chunk_id": "rag-c2",
                "page": 5,
                "section": "Evaluation",
                "text": "On PubMedQA and BioASQ scientific claim verification, citation validation rejected unsupported bracket references and reduced answer hallucination rates by 41%.",
            },
            {
                "chunk_id": "rag-c3",
                "page": 7,
                "section": "Limitations",
                "text": "Dense-only cosine retrieval suffered recall drops on exact chemical formulas and gene nomenclature abbreviations such as BRCA1-deltaEx11.",
            },
        ],
    },
    {
        "paper_uuid": "eval-paper-kg",
        "title": "Dual-Store Knowledge Graph and Vector Evidence",
        "doi": "10.1000/eval.kg.2025",
        "access_type": "private_upload",
        "chunks": [
            {
                "chunk_id": "kg-c1",
                "page": 3,
                "section": "Architecture",
                "text": "Neo4j property graph traversals link paper nodes to canonical methods and datasets using REL-42 typed edges across workspace subgraphs.",
            },
            {
                "chunk_id": "kg-c2",
                "page": 6,
                "section": "Experiments",
                "text": "Graph-constrained retrieval preserved multi-hop provenance across 120 biomedical abstracts while enforcing owner isolation boundaries.",
            },
        ],
    },
    {
        "paper_uuid": "eval-paper-eff",
        "title": "Low-Memory Fine-Tuning and Long Context Scaling",
        "doi": "10.1000/eval.eff.2024",
        "access_type": "open_access_pdf",
        "chunks": [
            {
                "chunk_id": "eff-c1",
                "page": 4,
                "section": "Quantization",
                "text": "QLoRA applies 4-bit NormalFloat (NF4) double quantization with paged optimizers, enabling 65B adapter fine-tuning on a single 48GB GPU.",
            },
            {
                "chunk_id": "eff-c2",
                "page": 8,
                "section": "Positional Encoding",
                "text": "Rotary Position Embedding (RoPE) with YaRN frequency scaling extends context windows to 64k tokens with minimal perplexity degradation.",
            },
        ],
    },
    {
        "paper_uuid": "eval-paper-vit",
        "title": "Vision Transformers for Histopathology Grading",
        "doi": "10.1000/eval.vit.2024",
        "access_type": "open_access_pdf",
        "chunks": [
            {
                "chunk_id": "vit-c1",
                "page": 1,
                "section": "Abstract",
                "text": "ViT-L/14 pretrained with DINOv2 self-distillation achieved 0.91 macro-F1 on colorectal whole-slide tissue grading benchmarks.",
            },
            {
                "chunk_id": "vit-c2",
                "page": 9,
                "section": "Limitations",
                "text": "Out-of-domain stain shifts across scanner vendors caused calibration drift and elevated false-negative rates on biopsy slides.",
            },
        ],
    },
]

DEFAULT_EVAL_QUERIES: list[dict[str, Any]] = [
    {
        "id": "q_hybrid_rrf",
        "question": "How does RRF-60 and Okapi BM25 improve retrieval for BRCA1-deltaEx11?",
        "paper_ids": ["eval-paper-rag", "eval-paper-kg", "eval-paper-eff", "eval-paper-vit"],
        "relevant_chunk_ids": {"rag-c1", "rag-c3"},
    },
    {
        "id": "q_nf4_qlora",
        "question": "Which quantization format does QLoRA use for 48GB GPU adapter fine-tuning?",
        "paper_ids": ["eval-paper-rag", "eval-paper-eff"],
        "relevant_chunk_ids": {"eff-c1"},
    },
    {
        "id": "q_neo4j_rel",
        "question": "How are REL-42 typed edges used in Neo4j workspace subgraphs?",
        "paper_ids": ["eval-paper-rag", "eval-paper-kg", "eval-paper-vit"],
        "relevant_chunk_ids": {"kg-c1", "kg-c2"},
    },
    {
        "id": "q_rope_yarn",
        "question": "How does YaRN scaling extend RoPE context windows to 64k tokens?",
        "paper_ids": ["eval-paper-rag", "eval-paper-eff"],
        "relevant_chunk_ids": {"eff-c2"},
    },
    {
        "id": "q_vit_stain",
        "question": "What caused ViT-L/14 calibration drift on out-of-domain scanner slides?",
        "paper_ids": ["eval-paper-vit", "eval-paper-rag"],
        "relevant_chunk_ids": {"vit-c1", "vit-c2"},
    },
]


@contextmanager
def _temp_eval_status_db(corpus: list[dict[str, Any]], collection: InMemoryEvalCollection, embedder: DeterministicEvalEmbedder):
    """Create an isolated temporary SQLite ingestion status store for reproducible benchmark runs."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        with (
            patch.object(pipeline, "_root", return_value=tmp_root),
            patch.object(pipeline, "_chroma_collection", return_value=collection),
            patch.object(pipeline, "GeminiProvider", return_value=embedder),
            patch.dict(os.environ, {"GEMINI_EMBEDDING_MODEL": embedder.model, "GEMINI_EMBEDDING_DIMENSION": str(embedder.dimension)}),
        ):
            for paper in corpus:
                pid = paper["paper_uuid"]
                vgen = f"{pid}:v1"
                pipeline._save_status(
                    EVAL_OWNER_ID,
                    pid,
                    paper_uuid=pid,
                    status="ready",
                    chunk_count=len(paper["chunks"]),
                    vector_ready=True,
                    vector_generation_id=vgen,
                )
                docs = [c["text"] for c in paper["chunks"]]
                vecs = embedder.embed(docs)
                metas = [
                    {
                        "owner_id": EVAL_OWNER_ID,
                        "paper_uuid": pid,
                        "paper_id": pid,
                        "generation_id": vgen,
                        "chunk_id": c["chunk_id"],
                        "chunk_index": idx,
                        "title": paper["title"],
                        "doi": paper.get("doi") or "",
                        "page": c.get("page"),
                        "section": c.get("section") or "",
                        "access_type": paper.get("access_type") or "open_access_pdf",
                    }
                    for idx, c in enumerate(paper["chunks"])
                ]
                ids = [f"{EVAL_OWNER_ID}|{pid}|{vgen}|{c['chunk_id']}" for c in paper["chunks"]]
                collection.add(ids=ids, documents=docs, metadatas=metas, embeddings=vecs)
            yield


def evaluate_retrieval_queries(
    owner_id: str,
    queries: list[dict[str, Any]],
    *,
    k: int = 5,
    retrieval_mode: str = "hybrid",
    reranker: Callable[[str, list[str]], list[float]] | None = None,
) -> dict[str, Any]:
    """Run retrieval over labeled query cases and compute IR evaluation metrics."""
    per_query: list[dict[str, Any]] = []
    latencies: list[float] = []
    empty_or_miss = 0
    total_relevant_hits = 0
    total_retrieved = 0

    for case in queries:
        t0 = time.perf_counter()
        rows = pipeline._query_chunks(
            owner_id,
            case["question"],
            case["paper_ids"],
            limit=k,
            retrieval_mode=retrieval_mode,
            reranker=reranker,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)

        retrieved_ids = [str(row["chunk_id"]) for row in rows]
        relevant_raw = case.get("relevant_chunk_ids") or set()
        relevant_set = set(relevant_raw.keys()) if isinstance(relevant_raw, dict) else set(relevant_raw)
        hits = sum(1 for cid in retrieved_ids[:k] if cid in relevant_set)
        total_relevant_hits += hits
        total_retrieved += len(retrieved_ids[:k])
        if not retrieved_ids or hits == 0:
            empty_or_miss += 1

        per_query.append(
            {
                "id": case.get("id") or case["question"][:40],
                "retrieved_ids": retrieved_ids[:k],
                "precision_at_k": round(precision_at_k(retrieved_ids, relevant_set, k), 4),
                "recall_at_k": round(recall_at_k(retrieved_ids, relevant_set, k), 4),
                "mrr": round(mrr(retrieved_ids, relevant_set), 4),
                "ndcg_at_k": round(ndcg_at_k(retrieved_ids, relevant_raw, k), 4),
                "latency_ms": round(elapsed_ms, 3),
                "hits": hits,
            }
        )

    n = max(len(per_query), 1)
    sorted_lat = sorted(latencies)
    p95_idx = min(len(sorted_lat) - 1, int(0.95 * (len(sorted_lat) - 1))) if sorted_lat else 0
    return {
        "mode": retrieval_mode,
        "k": k,
        "query_count": len(per_query),
        "precision_at_k": round(sum(r["precision_at_k"] for r in per_query) / n, 4),
        "recall_at_k": round(sum(r["recall_at_k"] for r in per_query) / n, 4),
        "mrr": round(sum(r["mrr"] for r in per_query) / n, 4),
        "ndcg_at_k": round(sum(r["ndcg_at_k"] for r in per_query) / n, 4),
        "mean_latency_ms": round(sum(latencies) / n, 3),
        "p95_latency_ms": round(sorted_lat[p95_idx] if sorted_lat else 0.0, 3),
        "relevant_chunks_retrieved": total_relevant_hits,
        "total_chunks_retrieved": total_retrieved,
        "insufficient_retrieval_rate": round(empty_or_miss / n, 4),
        "per_query": per_query,
    }


def run_benchmark_comparison(
    *,
    k: int = 3,
    corpus: list[dict[str, Any]] | None = None,
    queries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compare dense-only, hybrid (dense + BM25 + RRF), and reranked retrieval reproducibly."""
    active_corpus = corpus or DEFAULT_EVAL_CORPUS
    active_queries = queries or DEFAULT_EVAL_QUERIES
    embedder = DeterministicEvalEmbedder()
    collection = InMemoryEvalCollection(model=embedder.model, dimension=embedder.dimension)

    with _temp_eval_status_db(active_corpus, collection, embedder):
        dense = evaluate_retrieval_queries(EVAL_OWNER_ID, active_queries, k=k, retrieval_mode="dense")
        hybrid = evaluate_retrieval_queries(EVAL_OWNER_ID, active_queries, k=k, retrieval_mode="hybrid")
        reranked = evaluate_retrieval_queries(
            EVAL_OWNER_ID,
            active_queries,
            k=k,
            retrieval_mode="reranked",
            reranker=simple_lexical_overlap_reranker,
        )

    return {
        "corpus_papers": len(active_corpus),
        "corpus_chunks": sum(len(p["chunks"]) for p in active_corpus),
        "k": k,
        "dense": dense,
        "hybrid": hybrid,
        "reranked": reranked,
    }


def evaluate_custom_dataset(
    owner_id: str,
    queries: list[dict[str, Any]],
    *,
    k: int = 5,
    modes: tuple[str, ...] = ("dense", "hybrid"),
) -> dict[str, dict[str, Any]]:
    """Run retrieval evaluation on real workspace papers supplied by a developer/operator."""
    return {
        mode: evaluate_retrieval_queries(
            owner_id,
            queries,
            k=k,
            retrieval_mode=mode,
            reranker=simple_lexical_overlap_reranker if mode == "reranked" else None,
        )
        for mode in modes
    }


if __name__ == "__main__":  # pragma: no cover
    report = run_benchmark_comparison(k=3)
    print(f"ResearchGraph Phase 9A Retrieval Evaluation (papers={report['corpus_papers']}, chunks={report['corpus_chunks']}, K={report['k']})")
    for label in ("dense", "hybrid", "reranked"):
        row = report[label]
        print(
            f"- {label:8s} | P@{row['k']}={row['precision_at_k']:.4f} | "
            f"R@{row['k']}={row['recall_at_k']:.4f} | MRR={row['mrr']:.4f} | "
            f"nDCG@{row['k']}={row['ndcg_at_k']:.4f} | Hits={row['relevant_chunks_retrieved']} | "
            f"EmptyRate={row['insufficient_retrieval_rate']:.4f} | MeanMs={row['mean_latency_ms']:.3f}"
        )
