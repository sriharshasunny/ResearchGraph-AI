"""Real-world open-access academic evaluation runner for ResearchGraph AI.

Runs genuine PDF extraction, chunking, and (when ``--full`` and live
non-production credentials are configured) Gemini 768-d embeddings, graph
extraction, pgvector retrieval, RAG Q&A, Neo4j persistence, and workflow checks
using the active production pipeline components.

Never fabricates evaluation results or marks unexecuted stages as passed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import math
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


class PublicationVerificationError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _verify_terminal_ingestion_status(
    status_row: dict[str, Any] | None,
    *,
    expected_owner_id: str,
    expected_paper_id: str,
    published_vector_map: dict[str, str],
) -> tuple[str, str]:
    """Validate terminal ingestion status and return ``(vector_generation_id, graph_generation_id)``."""
    if not isinstance(status_row, dict) or not status_row:
        raise PublicationVerificationError("status_missing", "Ingestion status is missing.")
    row_owner = str(status_row.get("owner_id") or "").strip()
    if row_owner and row_owner != expected_owner_id:
        raise PublicationVerificationError("owner_mismatch", "Ingestion status owner mismatch.")
    row_paper = str(status_row.get("paper_id") or status_row.get("paper_uuid") or "").strip()
    if row_paper and row_paper != expected_paper_id:
        raise PublicationVerificationError("paper_mismatch", "Ingestion status paper mismatch.")
    if str(status_row.get("status") or "").strip().lower() != "ready":
        raise PublicationVerificationError("status_not_ready", "Expected terminal status 'ready'.")
    if status_row.get("vector_ready") is not True:
        raise PublicationVerificationError("vector_not_ready", "vector_ready is not True after ingestion.")
    if status_row.get("graph_ready") is not True:
        raise PublicationVerificationError("graph_not_ready", "graph_ready is not True after ingestion.")
    pub_vec_gen = str(status_row.get("vector_generation_id") or "").strip()
    pub_graph_gen = str(status_row.get("graph_generation_id") or "").strip()
    src_vec_gen = str(status_row.get("source_vector_generation_id") or "").strip()
    if not pub_vec_gen:
        raise PublicationVerificationError("vector_not_published", "vector_generation_id was not published.")
    if not pub_graph_gen:
        raise PublicationVerificationError("graph_not_published", "graph_generation_id was not published.")
    if not src_vec_gen:
        raise PublicationVerificationError("graph_source_vector_missing", "source_vector_generation_id is empty.")
    if src_vec_gen != pub_vec_gen:
        raise PublicationVerificationError("graph_source_vector_mismatch", "source_vector_generation_id mismatch.")
    if published_vector_map.get(expected_paper_id) != pub_vec_gen:
        raise PublicationVerificationError("serving_vector_mismatch", "_published_vector_generations_for_papers mismatch.")
    return pub_vec_gen, pub_graph_gen


def _normalize_authoritative_chunk_map(
    auth_chunks: list[dict[str, Any]],
    *,
    expected_owner_id: str,
    expected_paper_id: str,
    expected_vector_generation_id: str,
) -> dict[str, dict[str, Any]]:
    """Extract and validate nested ``metadata`` dicts returned by ``pipeline.get_paper_chunks()``."""
    meta_map: dict[str, dict[str, Any]] = {}
    for ch in auth_chunks:
        if not isinstance(ch, dict):
            raise RuntimeError("Malformed chunk record returned by get_paper_chunks().")
        cid = str(ch.get("chunk_id") or "").strip()
        meta = ch.get("metadata")
        if not cid or not isinstance(meta, dict):
            raise RuntimeError(f"Chunk record {cid or '<missing>'} is missing nested metadata dict.")
        meta_owner = str(meta.get("owner_id") or "").strip()
        if meta_owner != expected_owner_id:
            raise RuntimeError(f"Chunk {cid} owner mismatch ({meta_owner!r} != {expected_owner_id!r}).")
        meta_paper = str(meta.get("paper_uuid") or meta.get("paper_id") or "").strip()
        if meta_paper != expected_paper_id:
            raise RuntimeError(f"Chunk {cid} paper mismatch ({meta_paper!r} != {expected_paper_id!r}).")
        meta_vgen = str(meta.get("generation_id") or "").strip()
        if meta_vgen != expected_vector_generation_id:
            raise RuntimeError(
                f"Chunk {cid} vector generation mismatch ({meta_vgen!r} != {expected_vector_generation_id!r})."
            )
        text = ch.get("text")
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError(f"Chunk {cid} is missing published passage text.")
        meta_map[cid] = {**meta, "published_text": text}
    return meta_map


def _verify_citations_against_chunks(
    citations: list[dict[str, Any]],
    retrieved_chunks_by_id: set[str] | dict[str, dict[str, Any]],
    *,
    expected_owner_id: str | None = None,
    expected_paper_id: str | None = None,
    expected_vector_generation_id: str | None = None,
    evidence_chunk_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Verify returned RAG citations against actual vector_evidence and authoritative metadata."""
    if not citations:
        return {
            "verified": False,
            "citation_count": 0,
            "matched_count": 0,
            "rejected_count": 0,
            "unmatched_chunk_ids": [],
            "provenance_failures": ["No citations returned."],
        }
    chunk_meta_map: dict[str, dict[str, Any]] | None = (
        retrieved_chunks_by_id if isinstance(retrieved_chunks_by_id, dict) else None
    )
    chunk_id_set = set(retrieved_chunks_by_id.keys() if isinstance(retrieved_chunks_by_id, dict) else retrieved_chunks_by_id)
    matched = 0
    unmatched: list[str] = []
    provenance_failures: list[str] = []
    for cit in citations:
        cid = str(cit.get("chunk_id") or "").strip()
        if not cid or cid not in chunk_id_set:
            unmatched.append(cid or "<missing>")
            continue
        if evidence_chunk_ids is not None and cid not in evidence_chunk_ids:
            provenance_failures.append(f"{cid}: not present in returned vector_evidence.")
            continue
        if expected_paper_id is not None:
            cit_pid = str(cit.get("paper_uuid") or cit.get("paper_id") or "").strip()
            if not cit_pid:
                provenance_failures.append(f"{cid}: missing explicit paper_uuid/paper_id.")
                continue
            if cit_pid != expected_paper_id:
                provenance_failures.append(f"{cid}: paper mismatch ({cit_pid} != {expected_paper_id}).")
                continue
        if chunk_meta_map is not None:
            auth_meta = chunk_meta_map.get(cid) or {}
            if expected_owner_id is not None:
                auth_owner = str(auth_meta.get("owner_id") or "").strip()
                if not auth_owner or auth_owner != expected_owner_id:
                    provenance_failures.append(f"{cid}: owner mismatch.")
                    continue
            if expected_vector_generation_id is not None:
                auth_vgen = str(auth_meta.get("generation_id") or "").strip()
                if not auth_vgen or auth_vgen != expected_vector_generation_id:
                    provenance_failures.append(f"{cid}: vector generation mismatch ({auth_vgen}).")
                    continue
            if cit.get("page") != auth_meta.get("page"):
                provenance_failures.append(f"{cid}: page mismatch ({cit.get('page')} != {auth_meta.get('page')}).")
                continue
            cit_sec = None if cit.get("section") is None else str(cit.get("section")).strip() or None
            auth_sec = None if auth_meta.get("section") is None else str(auth_meta.get("section")).strip() or None
            if cit_sec != auth_sec:
                provenance_failures.append(f"{cid}: section mismatch ({cit_sec!r} != {auth_sec!r}).")
                continue
            cit_url = None if cit.get("url") is None else str(cit.get("url")).strip() or None
            auth_url_raw = auth_meta.get("url") if "url" in auth_meta else auth_meta.get("source_url")
            auth_url = None if auth_url_raw is None else str(auth_url_raw).strip() or None
            if cit_url != auth_url:
                provenance_failures.append(f"{cid}: url mismatch ({cit_url!r} != {auth_url!r}).")
                continue
            cit_access = None if cit.get("access_type") is None else str(cit.get("access_type")).strip() or None
            auth_access = None if auth_meta.get("access_type") is None else str(auth_meta.get("access_type")).strip() or None
            if cit_access != auth_access:
                provenance_failures.append(f"{cid}: access_type mismatch ({cit_access!r} != {auth_access!r}).")
                continue
            if "published_text" in auth_meta:
                passage = cit.get("supporting_passage")
                if not isinstance(passage, str) or not passage.strip() or not auth_meta["published_text"].startswith(passage):
                    provenance_failures.append(f"{cid}: supporting passage does not match the published chunk.")
                    continue
        matched += 1
    return {
        "verified": len(unmatched) == 0 and len(provenance_failures) == 0 and matched > 0,
        "citation_count": len(citations),
        "matched_count": matched,
        "rejected_count": len(citations) - matched,
        "unmatched_chunk_ids": unmatched,
        "provenance_failures": provenance_failures,
    }


def _evaluate_rag_answer(
    question: str,
    response: dict[str, Any],
    published_chunks: dict[str, dict[str, Any]],
    *,
    owner_id: str,
    paper_id: str,
    vector_generation_id: str,
) -> dict[str, Any]:
    meta = response.get("rag_metadata") or {}
    evidence = response.get("vector_evidence") or []
    retrieved_count = int(meta.get("retrieved_count") or 0)
    citations = response.get("citations") or []
    provenance = _verify_citations_against_chunks(
        citations,
        published_chunks,
        expected_owner_id=owner_id,
        expected_paper_id=paper_id,
        expected_vector_generation_id=vector_generation_id,
        evidence_chunk_ids={row.get("chunk_id") for row in evidence if row.get("chunk_id")},
    )
    passed = (
        response.get("answer_type") == "grounded_generation"
        and retrieved_count > 0
        and bool(str(response.get("answer") or "").strip())
        and provenance["verified"]
    )
    return {
        "status": "PASSED" if passed else "FAILED",
        "question": question,
        "answer_type": response.get("answer_type"),
        "retrieval_mode": meta.get("retrieval_mode"),
        "retrieved_count": retrieved_count,
        "evidence_count": len(evidence),
        "evidence": [
            {key: row.get(key) for key in ("index", "chunk_id", "page", "section", "score")} for row in evidence
        ],
        "citation_failure": meta.get("citation_failure"),
        "provenance": provenance,
    }


def _verify_graph_read_after_write(
    graph_read: dict[str, Any],
    *,
    expected_paper_id: str,
    expected_graph_generation_id: str,
    expected_vector_generation_id: str,
    published_chunk_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Validate production get_graph_for_paper() camelCase edge schema and provenance."""
    nodes = list(graph_read.get("nodes") or [])
    edges = list(graph_read.get("edges") or [])
    failures: list[str] = []
    if graph_read.get("indexed") is not True:
        failures.append("graph indexed is not True")
    if graph_read.get("graph_consistent") is not True:
        failures.append("graph_consistent is not True")
    if not nodes:
        failures.append("no graph nodes returned")
    if not edges:
        failures.append("no graph edges returned")
    evidence_count = 0
    for edge in edges:
        e_pid = str(edge.get("paperId") or "").strip()
        if not e_pid:
            failures.append("edge missing required paperId")
            break
        if e_pid != expected_paper_id:
            failures.append(f"edge paperId mismatch: {e_pid}")
            break
        e_gen = str(edge.get("generationId") or "").strip()
        if not e_gen:
            failures.append("edge missing required generationId")
            break
        if e_gen != expected_graph_generation_id:
            failures.append(f"edge generationId mismatch: {e_gen}")
            break
        e_chunk = str(edge.get("chunkId") or "").strip()
        source_kind = str(edge.get("sourceKind") or "").strip()
        if source_kind == "chunk":
            if not e_chunk:
                failures.append("edge missing required chunkId")
                break
            if published_chunk_ids is None or e_chunk not in published_chunk_ids:
                failures.append(f"edge references unknown chunkId: {e_chunk}")
                break
        elif source_kind == "metadata":
            if e_chunk or not str(edge.get("evidence") or "").strip():
                failures.append("metadata evidence has invalid provenance")
                break
        else:
            failures.append("edge missing or unknown sourceKind")
            break
        evidence_count += 1
    src_vgen = str(graph_read.get("source_vector_generation_id") or "").strip()
    if src_vgen and src_vgen != expected_vector_generation_id:
        failures.append(f"source_vector_generation_id mismatch: {src_vgen}")
    return {
        "status": "PASSED" if not failures else "FAILED",
        "indexed": graph_read.get("indexed") is True,
        "graph_consistent": graph_read.get("graph_consistent") is True,
        "published_graph_generation_id": expected_graph_generation_id,
        "source_vector_generation_id": expected_vector_generation_id,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "evidence_count": evidence_count,
        "failures": failures,
    }


def _cleanup_eval_record(
    rec: dict[str, str],
    *,
    owner_id: str,
    collection: Any,
    neo4j_driver: Any,
    staging_url: str,
    staging_key: str,
    jwt_a: str,
    delete_status_fn: Any,
    requests_mod: Any,
) -> list[str]:
    """Strictly sequential, failure-gated cleanup for a single evaluation paper record."""
    errors: list[str] = []
    pid = str(rec.get("paper_id") or "").strip()
    job_id = str(rec.get("job_id") or "").strip()
    if not owner_id or not pid or not job_id:
        errors.append(f"Cleanup gate refused incomplete identity for owner {owner_id or '<missing>'}, paper {pid or '<missing>'}; pre-claim residue requires manual review.")
        return errors

    from backend import postgres_status_store

    def _receipt_verified(receipt: dict[str, Any] | None) -> bool:
        if not isinstance(receipt, dict):
            return False
        if str(receipt.get("owner_id")) != owner_id or str(receipt.get("paper_id")) != pid or str(receipt.get("job_id")) != job_id:
            return False
        if receipt.get("state") != "completed" or not receipt.get("completed_at"):
            return False
        vec_ids = receipt.get("vector_generation_ids")
        graph_ids = receipt.get("graph_generation_ids")
        if not isinstance(vec_ids, list) or not isinstance(graph_ids, list):
            return False
        if any(not isinstance(g, str) or not g.strip() for g in vec_ids + graph_ids):
            return False
        if rec.get("vec_gen_id") and rec["vec_gen_id"] not in vec_ids:
            return False
        if rec.get("graph_gen_id") and rec["graph_gen_id"] not in graph_ids:
            return False
        if collection.count_paper_rows(owner_id, pid) != 0:
            return False
        with neo4j_driver.session() as session:
            nodes = session.run(
                "MATCH (n) WHERE n.owner_id = $owner_id AND n.paper_uuid = $paper_uuid "
                "AND (n:Paper OR n:Chunk OR n:Evidence) RETURN count(n) AS cnt",
                owner_id=owner_id, paper_uuid=pid,
            ).single()
            if nodes is None or int(nodes["cnt"] or 0) != 0:
                return False
        check = requests_mod.get(
            f"{staging_url}/rest/v1/papers",
            params={"id": f"eq.{pid}", "owner_id": f"eq.{owner_id}", "select": "id,owner_id"},
            headers={"apikey": staging_key, "Authorization": f"Bearer {jwt_a}"}, timeout=10,
        )
        return check.status_code == 200 and check.json() == []

    def _completed_receipt_if_status_gone() -> bool:
        try:
            if pipeline.get_ingestion_status(owner_id, pid) is not None:
                return False
            return _receipt_verified(postgres_status_store.get_evaluation_cleanup_receipt(owner_id, pid, job_id))
        except Exception:
            return False

    # Gate 1: Status and job are checked transactionally before any generation is retired.
    try:
        generations = pipeline.retire_evaluation_generations(
            owner_id,
            pid,
            expected_job_id=job_id,
            expected_vector_generation_id=str(rec.get("vec_gen_id") or ""),
            expected_graph_generation_id=str(rec.get("graph_gen_id") or ""),
        )
        vec_gens = generations["vector"]
        graph_gens = generations["graph"]
    except Exception as exc:
        if _completed_receipt_if_status_gone():
            return []
        errors.append(f"Generation retirement {pid}: {type(exc).__name__}.")
        return errors

    # Gates 2 and 3: Reconcile only status-proven exact generation IDs.
    for vec_gen in vec_gens:
      try:
        vec_rec = pipeline.reconcile_vector_generations(
            owner_id,
            pid,
            collection=collection,
            grace_seconds=0,
            target_generation_ids=[vec_gen],
        )
        deleted_v = set(vec_rec.get("deleted_generations") or [])
        already_v = set(vec_rec.get("already_reclaimed_generations") or [])
        remaining_v = set(vec_rec.get("remaining_generations") or [])
        skipped_v = set(vec_rec.get("skipped_generations") or [])
        if vec_gen not in (deleted_v | already_v) or vec_gen in remaining_v or vec_gen in skipped_v:
            errors.append(f"Vector reconciliation incomplete for {vec_gen}.")
            return errors
        rem = collection.get(
            where={"$and": [{"owner_id": owner_id}, {"paper_uuid": pid}, {"generation_id": vec_gen}]}
        )
        if rem.get("ids"):
            errors.append(f"pgvector cleanup left {len(rem['ids'])} rows for {vec_gen}.")
            return errors
      except Exception as exc:
        errors.append(f"pgvector reconciliation {vec_gen}: {type(exc).__name__}.")
        return errors

    # Gate 3: Reconcile ONLY the exact evaluation graph generation. Stop on failure.
    for graph_gen in graph_gens:
      try:
        graph_rec = pipeline.reconcile_graph_generations(
            owner_id,
            pid,
            driver=neo4j_driver,
            grace_seconds=0,
            target_generation_ids=[graph_gen],
        )
        deleted_g = set(graph_rec.get("deleted_generations") or [])
        already_g = set(graph_rec.get("already_reclaimed_generations") or [])
        remaining_g = set(graph_rec.get("remaining_generations") or [])
        skipped_g = set(graph_rec.get("skipped_generations") or [])
        if graph_gen not in (deleted_g | already_g) or graph_gen in remaining_g or graph_gen in skipped_g:
            errors.append(f"Graph reconciliation incomplete for {graph_gen}.")
            return errors
      except Exception as exc:
        errors.append(f"Graph reconciliation {graph_gen}: {type(exc).__name__}.")
        return errors

    # Gate 4: Remove evaluation Paper node only; shared ResearchEntity nodes stay intact.
    try:
        with neo4j_driver.session() as session:
            session.run(
                "MATCH (p:Paper {owner_id: $owner_id, paper_uuid: $paper_uuid}) DETACH DELETE p",
                owner_id=owner_id,
                paper_uuid=pid,
            ).consume()
            leftover = session.run(
                "MATCH (n) WHERE n.owner_id = $owner_id AND n.paper_uuid = $paper_uuid "
                "AND (n:Paper OR n:Chunk OR n:Evidence) RETURN count(n) AS cnt",
                owner_id=owner_id,
                paper_uuid=pid,
            ).single()
            count = leftover["cnt"] if leftover is not None else None
            if isinstance(count, bool) or not isinstance(count, int) or count != 0:
                errors.append(f"Neo4j cleanup could not verify zero orphan nodes for {pid}.")
                return errors
    except Exception as exc:
        errors.append(f"Neo4j Paper cleanup {pid}: {type(exc).__name__}.")
        return errors

    # The adapter's get() filters by embedding model. This direct table count
    # checks every generation and model for the exact owner/paper.
    try:
        remaining_vectors = collection.count_paper_rows(owner_id, pid)
        if isinstance(remaining_vectors, bool) or not isinstance(remaining_vectors, int) or remaining_vectors != 0:
            errors.append(f"pgvector final owner/paper verification failed for {pid}.")
            return errors
    except Exception as exc:
        errors.append(f"pgvector final verification {pid}: {type(exc).__name__}.")
        return errors

    # Gate 5 (FINAL): One backend PostgreSQL transaction deletes the owned
    # paper, status and aliases, then writes the durable receipt.
    try:
        deletion = delete_status_fn(owner_id, pid, expected_job_id=job_id)
        if isinstance(deletion, dict) and deletion.get("status") == "already_completed":
            if not _receipt_verified(deletion.get("receipt")):
                errors.append(f"status cleanup {pid}: completion receipt verification failed.")
                return errors
        elif not isinstance(deletion, dict) or deletion.get("status") != "deleted":
            errors.append(f"status cleanup {pid}: job-fenced deletion was not completed.")
            return errors
    except Exception as exc:
        errors.append(f"status cleanup {pid}: {type(exc).__name__}.")
        return errors
    return errors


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


def _reported_retry_after_seconds(value: str | None) -> float | None:
    """Parse Retry-After for reporting without applying a retry delay cap."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        delay = float(value)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value.strip())
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None
    return delay if math.isfinite(delay) and delay >= 0 else None


def _safe_provider_failure(exc: Exception) -> dict[str, Any]:
    """Expose structured provider diagnostics without echoing provider text."""
    result: dict[str, Any] = {
        "error_type": type(exc).__name__,
        "error_description": "Evaluation stage failed.",
    }
    if isinstance(exc, PublicationVerificationError):
        result.update(failure_code=exc.code, error_description=str(exc))
        return result
    if not isinstance(exc, pipeline.AIProviderRequestError):
        return result
    categories = {
        "connection_or_timeout", "invalid_api_key", "permission_error",
        "model_or_endpoint_not_found", "quota_exhausted", "rate_limit_or_quota",
        "invalid_config_or_request", "provider_unavailable", "request_failed",
    }
    status = exc.status_code
    status = status if type(status) is int and 100 <= status <= 599 else None
    category = exc.category if exc.category in categories else "request_failed"
    if status is not None and exc.category == f"http_{status}":
        category = f"http_{status}"
    result.update({
        "error_description": "Gemini provider request failed.",
        "provider_category": category,
        "http_status_code": status,
        "retryable": exc.retryable,
    })
    code = exc.error_code
    if isinstance(code, str) and (
        code in pipeline._ALLOWLISTED_GEMINI_STATUSES or code in pipeline._ALLOWLISTED_GEMINI_REASONS
    ):
        result["error_code"] = code
    # Copy only a parsed delay, never arbitrary headers or provider metadata.
    delay = _reported_retry_after_seconds(exc.rate_limit_metadata.get("retry_after"))
    if delay is not None:
        result["retry_after_seconds"] = delay
    return result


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
    temp_pdf_copies: list[Path] = []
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
    provider = pipeline.GeminiProvider() if has_gemini and not live_staging_ready else None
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
            if live_staging_ready:
                paper_result["embeddings"]["reason"] = "Awaiting verified ingestion vectors."
                paper_result["graph_extraction"]["reason"] = "Awaiting verified ingestion graph."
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
                        **_safe_provider_failure(exc),
                    }

            if has_gemini and not live_staging_ready:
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
                        **_safe_provider_failure(exc),
                    }
            elif not has_gemini:
                entities, relations = [], []
                paper_result["graph_extraction"]["reason"] = "GEMINI_API_KEY not configured."

            if live_staging_ready and collection is not None and neo4j_driver is not None:
                eval_stage = "paper_identity"
                pid = ""
                job_id = ""
                ingestion_failure: dict[str, Any] = {}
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
                    rec_entry: dict[str, str] = {"paper_id": pid, "job_id": "", "vec_gen_id": "", "graph_gen_id": ""}
                    created_records.append(rec_entry)

                    # Copy PDF and register immediately for guaranteed outer cleanup.
                    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
                        pdf_copy = Path(tf.name)
                        temp_pdf_copies.append(pdf_copy)
                    shutil.copy2(Path(item["path"]), pdf_copy)
                    provider_meta = {
                        "id": pid,
                        "paper_uuid": pid,
                        "title": str(item.get("title") or pkey),
                        "doi": doi.normalized_value,
                        "source_provider": "private_upload",
                        "access_type": "private_upload",
                    }
                    eval_stage = "status_claim"
                    claimed_status, should_enqueue = pipeline.claim_ingestion_status(
                        active_owner_id,
                        pid,
                        provider_metadata=provider_meta,
                    )
                    if not should_enqueue:
                        raise RuntimeError(f"claim_ingestion_status did not grant enqueue ownership for {pid}.")
                    job_id = str((claimed_status or {}).get("job_id") or "").strip()
                    if not job_id:
                        raise RuntimeError(f"claim_ingestion_status returned no job_id for {pid}.")
                    rec_entry["job_id"] = job_id
                    eval_stage = "ingestion"
                    pipeline.ingest_paper(
                        active_owner_id,
                        pid,
                        provider_metadata=provider_meta,
                        job_id=job_id,
                        private_pdf_fetcher=lambda p=pdf_copy: p,
                        raise_provider_failure=True,
                        on_failure=ingestion_failure.update,
                    )

                    # Explicitly verify strict terminal ingestion status & generation pointers.
                    eval_stage = "publication_verification"
                    status_row = pipeline.get_ingestion_status(active_owner_id, pid)
                    pub_pairs = pipeline._published_vector_generations_for_papers(active_owner_id, [pid])
                    pub_vec_gen, pub_graph_gen = _verify_terminal_ingestion_status(
                        status_row,
                        expected_owner_id=active_owner_id,
                        expected_paper_id=pid,
                        published_vector_map=dict(pub_pairs),
                    )
                    rec_entry["vec_gen_id"] = pub_vec_gen
                    rec_entry["graph_gen_id"] = pub_graph_gen

                    # Authoritative owner-scoped chunk retrieval via production API (nested metadata dict).
                    expected_count = int(status_row.get("chunk_count") or 0)
                    auth_chunks = pipeline.get_paper_chunks(active_owner_id, pid, limit=max(100, expected_count + 1))
                    published_chunk_meta_map = _normalize_authoritative_chunk_map(
                        auth_chunks,
                        expected_owner_id=active_owner_id,
                        expected_paper_id=pid,
                        expected_vector_generation_id=pub_vec_gen,
                    )
                    paper_result["vector_storage_and_retrieval"] = {
                        "status": "PASSED" if len(published_chunk_meta_map) > 0 else "FAILED",
                        "published_generation_id": pub_vec_gen,
                        "stored_count": len(published_chunk_meta_map),
                    }
                    vector_count = len(published_chunk_meta_map)
                    embedded_all += vector_count
                    paper_result["embeddings"] = {
                        "status": "PASSED" if vector_count > 0 and vector_count == expected_count else "FAILED",
                        "count": vector_count, "dimension": 768,
                    }

                    # Strict camelCase Neo4j read-after-write verification.
                    graph_read = pipeline.get_graph_for_paper(active_owner_id, pid)
                    paper_result["neo4j_persistence"] = _verify_graph_read_after_write(
                        graph_read,
                        expected_paper_id=pid,
                        expected_graph_generation_id=pub_graph_gen,
                        expected_vector_generation_id=pub_vec_gen,
                        published_chunk_ids=set(published_chunk_meta_map.keys()),
                    )
                    paper_result["graph_extraction"] = {
                        "status": paper_result["neo4j_persistence"]["status"],
                        "entities": status_row.get("entity_count", 0),
                        "relations": status_row.get("relationship_count", 0),
                        "diagnostics": status_row.get("graph_diagnostics") or {},
                    }

                    # Production RAG answer generation & full evidence/provenance verification.
                    q_text = f"What is the main method and contribution of {item.get('title') or pkey}?"
                    rag_resp = pipeline.query_research(
                        active_owner_id, q_text, paper_ids=[pid], require_full_text_citations=True,
                    )
                    paper_result["rag_qa"] = _evaluate_rag_answer(
                        q_text,
                        rag_resp,
                        published_chunk_meta_map,
                        owner_id=active_owner_id,
                        paper_id=pid,
                        vector_generation_id=pub_vec_gen,
                    )

                    all_ok = (
                        paper_result["embeddings"]["status"] == "PASSED"
                        and paper_result["vector_storage_and_retrieval"]["status"] == "PASSED"
                        and paper_result["neo4j_persistence"]["status"] == "PASSED"
                        and paper_result["rag_qa"]["status"] == "PASSED"
                    )
                    paper_result["workflow"] = {"status": "PASSED" if all_ok else "FAILED"}
                except Exception as exc:
                    try:
                        state = (pipeline.get_ingestion_status(active_owner_id, pid) if pid else None) or {}
                        status_read_error = None
                    except Exception as status_exc:
                        state = {}
                        status_read_error = type(status_exc).__name__
                    failed_stage = ingestion_failure.get("processing_stage") or state.get("stage")
                    failed_gate = {"embeddings": "embeddings", "knowledge_graph": "graph_extraction"}.get(failed_stage)
                    if str(ingestion_failure.get("operation") or "") in {"graph_open", "graph_allocate", "graph_write", "graph_publish", "graph_published"}:
                        failed_gate = "neo4j_persistence"
                    if failed_gate and paper_result[failed_gate]["status"] == "BLOCKED":
                        paper_result[failed_gate].update(
                            status="FAILED", **_safe_provider_failure(exc), ingestion_failure=ingestion_failure or None,
                        )
                    visible_paper_row: bool | None = None
                    if pid:
                        try:
                            probe = _requests.get(
                                f"{staging_url}/rest/v1/papers",
                                params={"id": f"eq.{pid}", "owner_id": f"eq.{active_owner_id}", "select": "id,owner_id"},
                                headers={"apikey": staging_key, "Authorization": f"Bearer {jwt_a}"},
                                timeout=10,
                            )
                            if probe.status_code == 200 and probe.json() == [{"id": pid, "owner_id": active_owner_id}]:
                                visible_paper_row = True
                        except Exception:
                            pass
                    paper_result["workflow"] = {
                        "status": "FAILED", "stage": eval_stage,
                        "owner_id": active_owner_id, "paper_id": pid or None,
                        "failure_before_job_claim": not bool(job_id),
                        "paper_row_remains": visible_paper_row,
                        "manual_review_required": bool(pid and not job_id),
                        **_safe_provider_failure(exc),
                        "ingestion_failure": ingestion_failure or None,
                        "status_read_error_type": status_read_error,
                        "processing_stage": failed_stage,
                        "status_claimed": bool(state.get("job_id")),
                        "pending_vector_generation_id": state.get("active_pending_vector_generation_id"),
                        "pending_graph_generation_id": state.get("active_pending_graph_generation_id"),
                        "published_vector_generation_id": state.get("vector_generation_id"),
                        "published_graph_generation_id": state.get("graph_generation_id"),
                    }

            per_paper.append(paper_result)
    finally:
        # Always remove tracked temporary PDF copies even if copy/claim/ingest failed early.
        for pdf_copy_path in temp_pdf_copies:
            try:
                if pdf_copy_path.exists():
                    pdf_copy_path.unlink(missing_ok=True)
            except Exception as exc:
                cleanup_errors.append(f"temp PDF cleanup failed: {type(exc).__name__}.")
        # Clean ONLY records created by the current run via strictly gated retirement + reconciliation.
        for rec in created_records:
            cleanup_errors.extend(
                _cleanup_eval_record(
                    rec,
                    owner_id=active_owner_id,
                    collection=collection,
                    neo4j_driver=neo4j_driver,
                    staging_url=staging_url,
                    staging_key=staging_key,
                    jwt_a=jwt_a,
                    delete_status_fn=postgres_status_store.delete_paper_status_and_aliases,
                    requests_mod=_requests,
                )
            )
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
