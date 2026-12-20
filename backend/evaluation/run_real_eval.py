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
    """Compute corpus readiness from staged entries and all required live credentials."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    papers = manifest.get("papers") or []
    verified_keys = {
        str(item.get("paper_key") or "")
        for item in staged
        if item.get("checksum_verified") is True
    }
    staged_keys = {str(item.get("paper_key") or "") for item in staged}
    blockers: list[str] = []
    for entry in papers:
        pkey = str(entry.get("paper_key") or "")
        if pkey not in staged_keys:
            blockers.append(
                f"{pkey}: PDF not locally staged (source_url={entry.get('source_url')})."
            )
        elif pkey not in verified_keys:
            blockers.append(f"{pkey}: SHA-256 checksum not verified.")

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
    has_staging_auth = bool(
        os.getenv("TEST_SUPABASE_URL", "").strip()
        and os.getenv("TEST_SUPABASE_PUBLISHABLE_KEY", "").strip()
        and os.getenv("TEST_SUPABASE_USER_A_JWT", "").strip()
    )
    if not has_gemini:
        blockers.append("GEMINI_API_KEY is not configured in environment.")
    if not has_staging_pg:
        blockers.append("TEST_POSTGRES_DSN and RG_STAGING_PROJECT_ALLOWLIST are required.")
    if not has_neo4j:
        blockers.append("TEST_NEO4J_URI, TEST_NEO4J_USER, and TEST_NEO4J_PASSWORD are required.")
    if not has_staging_auth:
        blockers.append(
            "TEST_SUPABASE_URL, TEST_SUPABASE_PUBLISHABLE_KEY, and TEST_SUPABASE_USER_A_JWT are required."
        )

    checksum_verified_count = sum(1 for item in staged if item.get("checksum_verified") is True)
    all_pdfs_verified = bool(papers) and checksum_verified_count == len(papers) and len(verified_keys) == len(papers)
    return {
        "dataset_version": manifest.get("dataset_version"),
        "manifest_paper_count": len(papers),
        "staged_pdf_count": len(staged),
        "checksum_verified_count": checksum_verified_count,
        "gold_query_count": len(gold.get("queries") or []),
        "downloaded_to_temp": downloaded_to_temp,
        "ready_for_full_real_eval": (
            all_pdfs_verified
            and has_gemini
            and has_staging_pg
            and has_neo4j
            and has_staging_auth
        ),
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


def _verify_citations_against_chunks(
    citations: list[dict[str, Any]],
    retrieved_chunk_ids: set[str],
) -> dict[str, Any]:
    """Verify every returned RAG citation references an actually retrieved chunk ID."""
    if not citations:
        return {"verified": False, "citation_count": 0, "matched_count": 0, "unmatched_chunk_ids": []}
    matched = 0
    unmatched: list[str] = []
    for cit in citations:
        cid = str(cit.get("chunk_id") or "").strip()
        if cid and cid in retrieved_chunk_ids:
            matched += 1
        else:
            unmatched.append(cid or "<missing>")
    return {
        "verified": len(unmatched) == 0 and matched > 0,
        "citation_count": len(citations),
        "matched_count": matched,
        "unmatched_chunk_ids": unmatched,
    }


def _evaluate_exit_code(full_eval: dict[str, Any]) -> int:
    """Return 0 only when every mandatory stage PASSED and cleanup_errors is empty."""
    stages = full_eval.get("stages") or {}
    cleanup_errors = full_eval.get("cleanup_errors") or []
    if cleanup_errors:
        return 1
    if not stages:
        return 1
    for info in stages.values():
        if str(info.get("status") or "").upper() != "PASSED":
            return 1
    return 0


def run_full_real_eval(staged_papers: list[dict[str, Any]]) -> dict[str, Any]:
    """Execute real production pipeline stages honestly; require all live creds for staging writes."""
    stages: dict[str, Any] = {}
    per_paper: list[dict[str, Any]] = []

    has_gemini = bool(os.getenv("GEMINI_API_KEY", "").strip())
    has_staging_pg = bool(
        os.getenv("TEST_POSTGRES_DSN", "").strip()
        and os.getenv("RG_STAGING_PROJECT_ALLOWLIST", "").strip()
    )
    has_staging_auth = bool(
        os.getenv("TEST_SUPABASE_URL", "").strip()
        and os.getenv("TEST_SUPABASE_PUBLISHABLE_KEY", "").strip()
        and os.getenv("TEST_SUPABASE_USER_A_JWT", "").strip()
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
            "cleanup_errors": [],
        }

    # All four live credential sets are mandatory before any persistent staging write.
    live_staging_ready = has_gemini and has_staging_pg and has_staging_auth and has_neo4j
    staging_owner_id: str | None = None
    collection: Any = None
    neo4j_driver: Any = None
    cleanup_errors: list[str] = []
    created_records: list[dict[str, str]] = []
    staging_url = ""
    staging_key = ""
    jwt_a = ""

    if live_staging_ready:
        from backend import paper_identity, postgres_status_store, staging_preflight
        from backend.auth import verify_access_token
        from backend.identifiers import normalize_doi
        from backend.postgres_vector_store import PostgresVectorCollection

        if any(item.get("checksum_verified") is not True for item in staged_papers):
            raise RuntimeError("Refusing live evaluation: one or more PDFs lack SHA-256 verification.")

        target = staging_preflight.verify_non_production_staging_target(
            require_allowlist=True,
            require_dsn=True,
        )
        if not target.get("verified_non_production"):
            raise RuntimeError(
                f"Refusing live evaluation against unverified target: {target.get('reason')}"
            )
        staging_url = os.environ["TEST_SUPABASE_URL"].strip().rstrip("/")
        staging_key = os.environ["TEST_SUPABASE_PUBLISHABLE_KEY"].strip()
        jwt_a = os.environ["TEST_SUPABASE_USER_A_JWT"].strip()
        staging_owner_id = str(verify_access_token(jwt_a))
        os.environ["NEO4J_URI"] = os.environ["TEST_NEO4J_URI"].strip()
        os.environ["NEO4J_USERNAME"] = os.environ["TEST_NEO4J_USER"].strip()
        os.environ["NEO4J_PASSWORD"] = os.environ["TEST_NEO4J_PASSWORD"].strip()
        neo4j_driver = pipeline._neo4j_driver()
        neo4j_driver.verify_connectivity()
        collection = PostgresVectorCollection(
            embedding_model=os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001").strip()
            or "gemini-embedding-001",
            embedding_dimension=768,
            schema_version="8c3.v1",
        )
        collection.heartbeat()

    import uuid as _uuid
    import requests as _requests

    run_tag = _uuid.uuid4().hex[:12]
    provider = pipeline.GeminiProvider() if has_gemini else None
    extracted_all = 0
    embedded_all = 0
    active_owner_id = staging_owner_id or _EVAL_OWNER_ID

    try:
        for item in staged_papers:
            pkey = item["paper_key"]
            pages = pipeline._extract_pdf(Path(item["path"]))
            metadata = {
                "id": pkey,
                "paper_id": pkey,
                "title": item.get("title") or pkey,
                "source_type": "public_open_access",
            }
            chunks = pipeline._chunks(metadata, pages, active_owner_id)
            extracted_all += len(chunks)

            paper_result: dict[str, Any] = {
                "paper_key": pkey,
                "sha256": item.get("sha256"),
                "pdf_parsing": "PASSED",
                "pages_extracted": len(pages),
                "chunks_created": len(chunks),
                "total_chars": sum(len(str(p.get("text") or "")) for p in pages),
                "embeddings": {"status": "BLOCKED", "count": 0, "reason": "GEMINI_API_KEY not configured."},
                "vector_storage_and_retrieval": {
                    "status": "BLOCKED",
                    "reason": "Requires GEMINI_API_KEY, TEST_POSTGRES_DSN, RG_STAGING_PROJECT_ALLOWLIST, staging Auth, and Neo4j.",
                },
                "graph_extraction": {"status": "BLOCKED", "entities": 0, "relations": 0},
                "neo4j_persistence": {"status": "BLOCKED"},
                "rag_qa": {"status": "BLOCKED"},
                "workflow": {"status": "BLOCKED"},
            }

            vecs: list[list[float]] = []
            sample_texts = [str(c.get("text") or "").strip() for c in chunks if str(c.get("text") or "").strip()]
            if provider is not None:
                try:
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
                    entities, relations = [], []
                    paper_result["graph_extraction"] = {
                        "status": "FAILED",
                        "entities": 0,
                        "relations": 0,
                        "error_type": type(exc).__name__,
                    }
            else:
                entities, relations = [], []
                paper_result["graph_extraction"]["reason"] = "GEMINI_API_KEY not configured."

            if live_staging_ready and collection is not None and provider is not None and neo4j_driver is not None:
                if paper_result["embeddings"]["status"] == "PASSED" and paper_result["graph_extraction"]["status"] == "PASSED":
                    vec_gen_id = f"gen-eval-vec-{pkey}-{run_tag}"
                    graph_gen_id = f"gen-eval-graph-{pkey}-{run_tag}"
                    try:
                        doi = normalize_doi(f"10.99999/rg-real-eval-{pkey}-{run_tag}")
                        created = paper_identity.resolve_or_create_paper(
                            access_token=jwt_a,
                            identifiers=[doi],
                            paper=paper_identity.PaperMetadataInput(
                                title=str(item.get("title") or pkey),
                                source_provider="manual_upload",
                            ),
                        )
                        pid = str(created.paper_id)
                        created_records.append(
                            {"paper_id": pid, "vec_gen_id": vec_gen_id, "graph_gen_id": graph_gen_id}
                        )
                        chunk_ids = [f"c{i}" for i in range(len(sample_texts))]
                        ids = [f"{active_owner_id}:{pid}:{vec_gen_id}:{cid}" for cid in chunk_ids]
                        metas = [
                            {
                                "owner_id": active_owner_id,
                                "paper_uuid": pid,
                                "paper_id": pid,
                                "generation_id": vec_gen_id,
                                "generation_seq": 1,
                                "chunk_id": cid,
                                "chunk_index": i,
                                "embedding_model": collection.embedding_model,
                                "embedding_dimension": 768,
                                "chunker_version": "section.v1",
                                "content_fingerprint": f"cf-{run_tag}",
                                "text_fingerprint": f"tf-{run_tag}-{i}",
                                "metadata_fingerprint": f"mf-{run_tag}",
                                "title": str(item.get("title") or pkey),
                            }
                            for i, cid in enumerate(chunk_ids)
                        ]
                        collection.upsert(ids=ids, documents=sample_texts, metadatas=metas, embeddings=vecs)

                        # Real semantic retrieval (vectors stay live until AFTER RAG completes)
                        q_text = f"What is the main method and contribution of {item.get('title') or pkey}?"
                        q_vec = provider.embed([q_text], task_type="RETRIEVAL_QUERY", expected_dimension=768)[0]
                        hits = collection.query(
                            query_embeddings=[q_vec],
                            n_results=5,
                            where={"$and": [{"owner_id": active_owner_id}, {"paper_uuid": pid}, {"generation_id": vec_gen_id}]},
                            include=["documents", "metadatas", "distances"],
                        )
                        returned_ids = hits["ids"][0] if hits.get("ids") else []
                        retrieved_chunk_ids = {
                            str((m or {}).get("chunk_id") or "")
                            for m in ((hits.get("metadatas") or [[]])[0])
                        }
                        paper_result["vector_storage_and_retrieval"] = {
                            "status": "PASSED" if len(returned_ids) > 0 else "FAILED",
                            "stored_count": len(ids),
                            "retrieved_count": len(returned_ids),
                            "generation_id": vec_gen_id,
                        }

                        # Real Neo4j canonical graph persistence using unique generation_id
                        paper_meta = {**metadata, "id": pid, "paper_uuid": pid}
                        graph_stats = pipeline._write_canonical_graph(
                            active_owner_id,
                            pid,
                            paper_meta,
                            chunks,
                            entities,
                            relations,
                            generation_id=graph_gen_id,
                            generation_seq=1,
                            source_vector_generation_id=vec_gen_id,
                            driver=neo4j_driver,
                        )
                        paper_result["neo4j_persistence"] = {
                            "status": "PASSED",
                            "generation_id": graph_gen_id,
                            "stats": graph_stats,
                        }

                        # Real production RAG answer generation and citation verification
                        rag_resp = pipeline.query_research(active_owner_id, q_text, paper_ids=[pid])
                        citations = list(rag_resp.get("citations") or [])
                        prov = _verify_citations_against_chunks(citations, retrieved_chunk_ids)
                        paper_result["rag_qa"] = {
                            "status": "PASSED" if prov["verified"] and str(rag_resp.get("answer") or "").strip() else "FAILED",
                            "answer_type": rag_resp.get("answer_type"),
                            "provenance": prov,
                        }

                        all_ok = (
                            paper_result["vector_storage_and_retrieval"]["status"] == "PASSED"
                            and paper_result["neo4j_persistence"]["status"] == "PASSED"
                            and paper_result["rag_qa"]["status"] == "PASSED"
                        )
                        paper_result["workflow"] = {"status": "PASSED" if all_ok else "FAILED"}
                    except Exception as exc:
                        paper_result["workflow"] = {"status": "FAILED", "error_type": type(exc).__name__}

            per_paper.append(paper_result)
    finally:
        # Clean ONLY records created by the current run; report every failure explicitly.
        for rec in created_records:
            pid = rec["paper_id"]
            if neo4j_driver is not None:
                try:
                    pipeline._delete_graph_generation_in_neo4j(
                        neo4j_driver, active_owner_id, pid, rec["graph_gen_id"]
                    )
                except Exception as exc:
                    cleanup_errors.append(f"Neo4j cleanup {rec['graph_gen_id']}: {type(exc).__name__}.")
            if collection is not None:
                try:
                    collection.delete(
                        where={"$and": [{"owner_id": active_owner_id}, {"paper_uuid": pid}, {"generation_id": rec["vec_gen_id"]}]}
                    )
                    rem = collection.get(
                        where={"$and": [{"owner_id": active_owner_id}, {"paper_uuid": pid}, {"generation_id": rec["vec_gen_id"]}]}
                    )
                    if rem.get("ids"):
                        cleanup_errors.append(f"pgvector cleanup left {len(rem['ids'])} rows for {rec['vec_gen_id']}.")
                except Exception as exc:
                    cleanup_errors.append(f"pgvector cleanup {rec['vec_gen_id']}: {type(exc).__name__}.")
            try:
                res = _requests.delete(
                    f"{staging_url}/rest/v1/papers",
                    params={"id": f"eq.{pid}"},
                    headers={"apikey": staging_key, "Authorization": f"Bearer {jwt_a}"},
                    timeout=10,
                )
                if res.status_code not in (200, 204):
                    cleanup_errors.append(f"DELETE paper {pid} returned HTTP {res.status_code}.")
            except Exception as exc:
                cleanup_errors.append(f"DELETE paper {pid} failed: {type(exc).__name__}.")
        if live_staging_ready:
            postgres_status_store.close_pool()

    def _agg(field: str, missing_reason: str) -> dict[str, Any]:
        statuses = [str(p[field]["status"]) for p in per_paper]
        if all(s == "PASSED" for s in statuses):
            return {"status": "PASSED"}
        if any(s == "FAILED" for s in statuses):
            return {"status": "FAILED"}
        return {"status": "BLOCKED", "reason": missing_reason}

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
    stages["graph_extraction"] = _agg("graph_extraction", "GEMINI_API_KEY is not configured.")
    stages["vector_storage_and_retrieval"] = _agg(
        "vector_storage_and_retrieval",
        "Requires GEMINI_API_KEY, TEST_POSTGRES_DSN, RG_STAGING_PROJECT_ALLOWLIST, staging Auth, and Neo4j.",
    )
    stages["neo4j_persistence_and_consistency"] = _agg(
        "neo4j_persistence",
        "Requires TEST_NEO4J_URI, TEST_NEO4J_USER, TEST_NEO4J_PASSWORD, and full live staging config.",
    )
    stages["rag_qa_and_provenance"] = _agg(
        "rag_qa",
        "Requires full live staging config (Gemini, pgvector, Auth, Neo4j).",
    )
    stages["workflow_evaluation"] = _agg(
        "workflow",
        "Requires full live staging config (Gemini, pgvector, Auth, Neo4j).",
    )
    return {"stages": stages, "per_paper": per_paper, "cleanup_errors": cleanup_errors}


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
        help="Execute full production pipeline stages; exits non-zero if any stage is BLOCKED/FAILED or cleanup fails.",
    )
    args = parser.parse_args(argv)

    temp_dir: Path | None = None
    exit_code = 0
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
            full_eval = run_full_real_eval(staged)
            report["full_evaluation"] = full_eval
            exit_code = _evaluate_exit_code(full_eval)
        elif staged:
            report["extraction_smoke"] = run_real_extraction_smoke(staged)
        print(json.dumps(report, indent=2))
    finally:
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
