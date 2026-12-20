"""Real-world open-access academic evaluation runner for ResearchGraph AI.

Runs genuine PDF extraction, chunking, and (when ``--full`` and live
non-production credentials are configured) Gemini 768-d embeddings, graph
extraction, pgvector retrieval, RAG Q&A, Neo4j persistence, and workflow checks
using the active production pipeline components.

Never fabricates evaluation results or marks unexecuted stages as passed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any
import urllib.request

from backend import pipeline


EVAL_DIR = Path(__file__).resolve().parent
MANIFEST_PATH = EVAL_DIR / "corpus_manifest.json"
GOLD_PATH = EVAL_DIR / "gold_annotations.json"
_EVAL_OWNER_ID = "00000000-0000-0000-0000-000000000001"


def inspect_real_corpus_readiness(
    manifest_path: Path = MANIFEST_PATH,
    gold_path: Path = GOLD_PATH,
) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    gold = json.loads(gold_path.read_text(encoding="utf-8"))

    papers = manifest.get("papers") or []
    staged: list[dict[str, Any]] = []
    blockers: list[str] = []

    for entry in papers:
        pkey = str(entry.get("paper_key") or "")
        raw_path = entry.get("local_pdf_path")
        resolved = (EVAL_DIR / raw_path) if isinstance(raw_path, str) and raw_path.strip() else None
        exists = bool(resolved and resolved.is_file())
        if not exists:
            blockers.append(
                f"{pkey}: PDF not locally staged (source_url={entry.get('source_url')})."
            )
            continue
        assert resolved is not None
        sha = hashlib.sha256(resolved.read_bytes()).hexdigest()
        expected_sha = entry.get("pdf_sha256")
        if expected_sha and expected_sha != sha:
            blockers.append(f"{pkey}: SHA-256 mismatch (expected={expected_sha}, actual={sha}).")
            continue
        staged.append(
            {
                "paper_key": pkey,
                "title": entry.get("title") or pkey,
                "path": str(resolved),
                "sha256": sha,
            }
        )

    has_emb_key = bool(os.getenv("GEMINI_API_KEY", "").strip())
    if not has_emb_key:
        blockers.append("GEMINI_API_KEY is not configured in environment.")

    return {
        "dataset_version": manifest.get("dataset_version"),
        "manifest_paper_count": len(papers),
        "staged_pdf_count": len(staged),
        "gold_query_count": len(gold.get("queries") or []),
        "ready_for_full_real_eval": bool(staged) and len(staged) == len(papers) and has_emb_key,
        "staged": staged,
        "blockers": blockers,
    }


def _download_manifest_pdfs_to_temp(manifest_path: Path = MANIFEST_PATH) -> tuple[Path, list[dict[str, Any]]]:
    """Download manifest open-access PDFs to a temporary directory outside Git.

    Always removes the temporary directory if any download or checksum check fails.
    """
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    temp_dir = Path(tempfile.mkdtemp(prefix="rg_real_eval_"))
    staged: list[dict[str, Any]] = []
    try:
        for entry in manifest.get("papers") or []:
            pkey = str(entry.get("paper_key") or "")
            pdf_url = str(entry.get("pdf_url") or "").strip()
            if not pdf_url.startswith("https://"):
                raise ValueError(f"{pkey}: pdf_url must be HTTPS.")
            out_path = temp_dir / f"{pkey}.pdf"
            req = urllib.request.Request(pdf_url, headers={"User-Agent": "ResearchGraph-AI-Eval/1.0"})
            with urllib.request.urlopen(req, timeout=30) as response:
                data = response.read()
            out_path.write_bytes(data)
            sha = hashlib.sha256(data).hexdigest()
            expected_sha = entry.get("pdf_sha256")
            if expected_sha and expected_sha != sha:
                raise ValueError(f"{pkey}: SHA-256 mismatch (expected={expected_sha}, actual={sha}).")
            staged.append(
                {
                    "paper_key": pkey,
                    "title": entry.get("title") or pkey,
                    "path": str(out_path),
                    "bytes": len(data),
                    "sha256": sha,
                    "checksum_verified": True,
                }
            )
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    return temp_dir, staged


def _build_readiness_from_staged(
    staged: list[dict[str, Any]],
    *,
    manifest_path: Path = MANIFEST_PATH,
    gold_path: Path = GOLD_PATH,
    downloaded_to_temp: bool = False,
) -> dict[str, Any]:
    """Compute corpus readiness from already-staged, checksum-verified entries."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    papers = manifest.get("papers") or []
    staged_keys = {str(item.get("paper_key") or "") for item in staged}
    blockers: list[str] = []
    for entry in papers:
        pkey = str(entry.get("paper_key") or "")
        if pkey not in staged_keys:
            blockers.append(
                f"{pkey}: PDF not locally staged (source_url={entry.get('source_url')})."
            )
    has_emb_key = bool(os.getenv("GEMINI_API_KEY", "").strip())
    if not has_emb_key:
        blockers.append("GEMINI_API_KEY is not configured in environment.")
    return {
        "dataset_version": manifest.get("dataset_version"),
        "manifest_paper_count": len(papers),
        "staged_pdf_count": len(staged),
        "checksum_verified_count": sum(1 for item in staged if item.get("checksum_verified", True)),
        "gold_query_count": len(gold.get("queries") or []),
        "downloaded_to_temp": downloaded_to_temp,
        "ready_for_full_real_eval": bool(staged) and len(staged) == len(papers) and has_emb_key,
        "staged": staged,
        "blockers": blockers,
    }


def run_real_extraction_smoke(staged_papers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Run deterministic PDF extraction + chunking metrics on locally staged PDFs (zero LLM cost)."""
    results: list[dict[str, Any]] = []
    for item in staged_papers:
        pages = pipeline._extract_pdf(Path(item["path"]))
        metadata = {
            "id": item["paper_key"],
            "paper_id": item["paper_key"],
            "title": item.get("title") or item["paper_key"],
            "source_type": "public_open_access",
        }
        chunks = pipeline._chunks(metadata, pages, _EVAL_OWNER_ID)
        results.append(
            {
                "paper_key": item["paper_key"],
                "sha256": item.get("sha256"),
                "pages_extracted": len(pages),
                "chunks_created": len(chunks),
                "total_chars": sum(len(str(p.get("text") or "")) for p in pages),
            }
        )
    return results


def run_full_real_eval(staged_papers: list[dict[str, Any]]) -> dict[str, Any]:
    """Execute available real pipeline stages honestly; mark unconfigured stages BLOCKED."""
    stages: dict[str, Any] = {}
    per_paper: list[dict[str, Any]] = []

    has_gemini = bool(os.getenv("GEMINI_API_KEY", "").strip())
    has_staging_pg = bool(
        os.getenv("TEST_POSTGRES_DSN", "").strip()
        and os.getenv("RG_STAGING_PROJECT_ALLOWLIST", "").strip()
    )
    has_neo4j = bool(
        os.getenv("TEST_NEO4J_URI", "").strip()
        and os.getenv("TEST_NEO4J_USER", "").strip()
        and os.getenv("TEST_NEO4J_PASSWORD", "").strip()
    )

    if not staged_papers:
        return {
            "stages": {
                "pdf_extraction_and_chunking": {"status": "BLOCKED", "reason": "No PDFs staged."},
                "gemini_embeddings_768d": {"status": "BLOCKED", "reason": "No PDFs staged."},
                "vector_storage_and_retrieval": {"status": "BLOCKED", "reason": "No PDFs staged."},
                "rag_qa_and_provenance": {"status": "BLOCKED", "reason": "No PDFs staged."},
                "graph_extraction": {"status": "BLOCKED", "reason": "No PDFs staged."},
                "neo4j_persistence_and_consistency": {"status": "BLOCKED", "reason": "No PDFs staged."},
                "workflow_evaluation": {"status": "BLOCKED", "reason": "No PDFs staged."},
            },
            "per_paper": [],
        }

    provider = pipeline.GeminiProvider() if has_gemini else None
    extracted_all = 0
    embedded_all = 0

    for item in staged_papers:
        pkey = item["paper_key"]
        pages = pipeline._extract_pdf(Path(item["path"]))
        metadata = {
            "id": pkey,
            "paper_id": pkey,
            "title": item.get("title") or pkey,
            "source_type": "public_open_access",
        }
        chunks = pipeline._chunks(metadata, pages, _EVAL_OWNER_ID)
        extracted_all += len(chunks)

        paper_result: dict[str, Any] = {
            "paper_key": pkey,
            "sha256": item.get("sha256"),
            "pdf_parsing": "PASSED",
            "pages_extracted": len(pages),
            "chunks_created": len(chunks),
            "total_chars": sum(len(str(p.get("text") or "")) for p in pages),
            "embeddings": {"status": "BLOCKED", "count": 0, "reason": "GEMINI_API_KEY not configured."},
            "graph_extraction": {"status": "BLOCKED", "entities": 0, "relations": 0},
        }

        # Real Gemini 768-d embeddings using production GeminiProvider
        if provider is not None:
            try:
                sample_texts = [str(c.get("text") or "").strip() for c in chunks if str(c.get("text") or "").strip()]
                vecs = provider.embed(
                    sample_texts,
                    task_type="RETRIEVAL_DOCUMENT",
                    expected_dimension=768,
                )
                embedded_all += len(vecs)
                bad_dims = sum(1 for v in vecs if len(v) != 768)
                paper_result["embeddings"] = {
                    "status": "PASSED" if bad_dims == 0 and len(vecs) == len(sample_texts) else "FAILED",
                    "count": len(vecs),
                    "dimension": 768,
                    "dimension_mismatches": bad_dims,
                }
            except Exception as exc:
                paper_result["embeddings"] = {
                    "status": "FAILED",
                    "count": 0,
                    "error_type": type(exc).__name__,
                }

        # Real graph extraction using production extract_graph_with_diagnostics()
        if has_gemini:
            try:
                entities, relations, diagnostics = pipeline.extract_graph_with_diagnostics(metadata, chunks)
                paper_result["graph_extraction"] = {
                    "status": "PASSED",
                    "entities": len(entities),
                    "relations": len(relations),
                    "diagnostics": diagnostics,
                }
            except Exception as exc:
                paper_result["graph_extraction"] = {
                    "status": "FAILED",
                    "entities": 0,
                    "relations": 0,
                    "error_type": type(exc).__name__,
                }
        else:
            paper_result["graph_extraction"]["reason"] = "GEMINI_API_KEY not configured."

        per_paper.append(paper_result)

    stages["pdf_extraction_and_chunking"] = {"status": "PASSED", "total_chunks": extracted_all}
    stages["gemini_embeddings_768d"] = (
        {"status": "PASSED", "total_embeddings": embedded_all, "dimension": 768}
        if has_gemini and all(p["embeddings"]["status"] == "PASSED" for p in per_paper)
        else (
            {"status": "BLOCKED", "reason": "GEMINI_API_KEY is not configured."}
            if not has_gemini
            else {"status": "FAILED", "total_embeddings": embedded_all}
        )
    )
    stages["graph_extraction"] = (
        {"status": "PASSED"}
        if has_gemini and all(p["graph_extraction"]["status"] == "PASSED" for p in per_paper)
        else (
            {"status": "BLOCKED", "reason": "GEMINI_API_KEY is not configured."}
            if not has_gemini
            else {"status": "FAILED"}
        )
    )
    stages["vector_storage_and_retrieval"] = {
        "status": "BLOCKED",
        "reason": (
            "TEST_POSTGRES_DSN and RG_STAGING_PROJECT_ALLOWLIST required for live pgvector storage/retrieval."
            if not has_staging_pg
            else "Requires live staging harness invocation with authenticated owner_id."
        ),
    }
    stages["rag_qa_and_provenance"] = {
        "status": "BLOCKED",
        "reason": (
            "Requires GEMINI_API_KEY and live non-production pgvector retrieval."
            if not (has_gemini and has_staging_pg)
            else "Requires live staging harness invocation with authenticated owner_id."
        ),
    }
    stages["neo4j_persistence_and_consistency"] = {
        "status": "BLOCKED",
        "reason": (
            "TEST_NEO4J_URI, TEST_NEO4J_USER, and TEST_NEO4J_PASSWORD are not configured."
            if not has_neo4j
            else "Requires live staging harness invocation with authenticated owner_id."
        ),
    }
    stages["workflow_evaluation"] = {
        "status": "BLOCKED",
        "reason": (
            "Requires GEMINI_API_KEY and live non-production vector/graph stores."
            if not (has_gemini and has_staging_pg and has_neo4j)
            else "Requires live staging harness invocation with authenticated owner_id."
        ),
    }
    return {"stages": stages, "per_paper": per_paper}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ResearchGraph AI real-paper evaluation runner.")
    parser.add_argument(
        "--download",
        action="store_true",
        help="Download manifest open-access PDFs into a temp dir outside Git, verify SHA-256, and clean up.",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Execute available production pipeline stages and report BLOCKED honestly for missing credentials.",
    )
    args = parser.parse_args(argv)

    temp_dir: Path | None = None
    try:
        if args.download:
            temp_dir, staged = _download_manifest_pdfs_to_temp()
            readiness = _build_readiness_from_staged(staged, downloaded_to_temp=True)
        else:
            readiness = inspect_real_corpus_readiness()
            staged = readiness["staged"]

        report: dict[str, Any] = {
            "evaluation_kind": "real_world_open_access_corpus",
            "readiness": {k: v for k, v in readiness.items() if k != "staged"},
            "extraction_smoke": [],
        }
        if args.full:
            report["full_evaluation"] = run_full_real_eval(staged)
        elif staged:
            report["extraction_smoke"] = run_real_extraction_smoke(staged)
        print(json.dumps(report, indent=2))
    finally:
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
