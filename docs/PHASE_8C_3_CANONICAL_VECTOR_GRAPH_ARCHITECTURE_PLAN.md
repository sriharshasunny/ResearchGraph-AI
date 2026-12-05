# Phase 8C.3 — Canonical ChromaDB & Neo4j Architecture Design and Implementation Plan

**Mode:** Architecture Design & Implementation Plan Only (Zero Application Code, Migration, Collection, Graph, SQLite, or Environment Changes)  
**Repository:** `sriharshasunny/ResearchGraph-AI`  
**Branch:** `feature/unified-workspace-rag-kg`  
**Audited HEAD:** `bbdbae70b9edfefd5df34bce1cb2d15fd457098a` (`bbdbae7 feat(ingestion): integrate transactional paper identity`)  
**Prerequisites Completed:** Phase 8A (`backend/identifiers.py`), Phase 8B (`resolve_or_create_paper` RPC), Phase 8C.1 (`AuthenticatedCaller`), Phase 8C.2 (transactional identity & SQLite lease fencing), Clean-Slate Reset (`paper_statuses=0`, local Chroma collections `=0`, test Supabase `eeipjpnxbqjbgmqlxpxp` paper tables `=0`), and Review Revisions 1–6 (Monotonic Counters, Job-Bound Pending Ownership & Non-Adoption Fencing, Permanent Terminal Expired-Lease Fencing, Mandatory Reconciliation Runner/Scheduler, Pre-Delete Re-Check Concurrency Guards, Verified Zero-Reembedding CoW Metadata Copy, 4-Key Chroma Schema Compatibility, Neo4j Community/Enterprise Constraint Accuracy, Strict 3-Condition Graph-Only Consistency, Consistent Status Examples)  
**Target Recommendation:** **`READY FOR PHASE 8C.3A`**

---

## 1. Executive Summary

Following the clean-slate reset of development and test research stores, ChromaDB and Neo4j are designed around **Supabase canonical internal paper UUIDs (`public.papers.id`)** paired with **ABA-immune, monotonically sequenced Copy-on-Write (CoW) generations, repeatable orphan reconciliation, and fenced cross-store publication pointers** inside SQLite (`paper_statuses`).

The architecture eliminates all identified distributed concurrency, staleness, and compatibility hazards without changing SQLite DDL or assuming cross-store distributed ACID transactions:

1. **Durable Monotonic Generation Counters, Permanent Expired-Lease Fencing & Non-Adoption (`vector_generation_seq`, `graph_generation_seq`):** SQLite allocates strictly increasing `(owner_id, paper_uuid)`-scoped integer sequence numbers under `BEGIN IMMEDIATE` and `expected_job_id` fencing *before* remote writes begin (`vgen_{seq:06d}_{uuid4_hex16}`, `ggen_{seq:06d}_{uuid4_hex16}` with 64-bit random suffix for additional collision resistance). Counters never decrement or reset across retries, lease recovery, or `_consolidate_owner_status_candidates()`, guaranteeing strict per-`(owner_id, paper_uuid)` non-reuse even under `A -> B -> A` (`A2 != A1`). Expired leases are permanently terminal for that `job_id` (heartbeats/renewals fail even before a replacement worker arrives); replacement workers claim a new `job_id`, allocate a strictly higher sequence and new generation ID, and never adopt or publish a prior worker's pending generation.
2. **Mandatory Scheduled Late-Write Orphan Reconciliation (`backend/reconciler.py`, ChromaDB & Neo4j):** Periodic reconciliation runs independently of ingestion via `ReconciliationRunner` in FastAPI's `lifespan` loop and `python -m backend.reconciler`, reading durable `status.sqlite3` state across restarts with visible `health_status()` failure telemetry and overlap safety. Pending generations carry `{generation_id, seq, job_id, allocated_at}` ownership and are protected **only** when matching `active_pending_*_generation_id`, matching current `job_id`, AND `_is_row_active()` confirms a valid unexpired lease; post-snapshot `seq > snapshot_seq` and published generations stay protected, while unprotected `seq <= snapshot_seq` orphans (including abandoned `seq == snapshot_seq` and resurrected late writes) are deleted after SQLite `BEGIN IMMEDIATE` re-verification.
3. **Citation Metadata Fingerprint & Verified Zero-Reembedding CoW Copy:** Separates `vector_text_fingerprint` from canonical `vector_metadata_fingerprint`. Metadata-only updates query source chunks via `where={"$and": [{"owner_id": owner_id}, {"paper_uuid": paper_uuid}, {"generation_id": old_vgen}]}` with `include=["embeddings", "documents", "metadatas"]` and pagination, sort zipped `(id, embedding, document, metadata)` records by `chunk_index`, verify `sha256(normalize(document)) == content_hash`, actual `len(embedding) == embedding_dimension`, `chunk_id`, `metadata_fingerprint`, and 1-to-1 `vector_record_id` mapping—performing `0` embed calls when verified and falling back cleanly to full re-embedding on any anomaly.
4. **Causal Vector-to-Graph Consistency (`source_vector_generation_id` + `graph_content_fingerprint`):** Every published `graph_generation_id` binds explicitly to its source vector generation and hashes a canonical, sorted JSON manifest of normalized extracted facts. Hybrid RAG refuses to combine stale graph evidence (`source_vector_generation_id != current_vector_generation_id`) with newer vectors, and graph-only endpoints fail closed unless `vector_generation_id` is non-`None`, `source_vector_generation_id` is non-`None`, and both match cleanly.
5. **Race-Free Neo4j Cleanup & 4-Key ChromaDB Compatibility:** Independent two-statement Neo4j cleanup handles 0-Evidence generations cleanly; populated Chroma collections must validate all four metadata keys (`hnsw:space`, `rg:embedding_model`, `rg:embedding_dimension`, `rg:schema_version`) and fail closed (`PipelineError`) on any missing or mismatched key—matching model and dimension alone never accepts an incompatible or missing schema version, with zero `peek(limit=1)` guesswork or racy `Collection.modify()` mutations.
6. **Preserved Core ResearchGraph Architecture:** Single shared ChromaDB collection (`researchgraph_public`), flat scalar metadata, optional `external_id` (omitted/`None` when absent; never `paper_uuid`), owner-scoped `(:Paper)` / `(:Chunk)` / `(:Entity)` / `(:Evidence)` graph with 5 static relationship types, RLS workspaces (`workspaces` / `workspace_papers`), JWT-free background workers, unchanged SQLite DDL, and existing Phase 8C.2 identity logic remain intact.

---

## 2. Actual Current Architecture

### Clean-Slate Operational Baseline
- **Production `.env`:** Root [`.env`](../.env) defines `VITE_SUPABASE_URL` pointing to production project `uhwsbovuzmwvbgrynfiy` and is strictly off-limits for live testing or mutations.
- **Test / Dev State:** Test Supabase (`eeipjpnxbqjbgmqlxpxp`), local SQLite [`data/researchgraph/status.sqlite3`](../data/researchgraph/status.sqlite3) (`paper_statuses = 0`), and local ChromaDB [`data/researchgraph/chroma/chroma.sqlite3`](../data/researchgraph/chroma/chroma.sqlite3) (`0` collections) are empty. Remote ChromaDB and Neo4j are unconfigured (`CHROMA_API_KEY`, `CHROMA_HOST`, `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` unset).
- **Clean-Slate Sequence Reset Invariant:** Clearing `paper_statuses` resets `vector_generation_seq` and `graph_generation_seq` implicitly to `0`. This is safe **only because** the corresponding ChromaDB collection and Neo4j graph records for those papers were also completely reset. Never truncate or delete SQLite `paper_statuses` while historical remote ChromaDB vectors or Neo4j `:Chunk`/`:Evidence` nodes remain live.

### Current Implementation Findings (`backend/`)
1. **ChromaDB in [`backend/pipeline.py`](../backend/pipeline.py):** `_chroma_collection()` (`1007–1029`), `EmbeddingProvider` (`971–1005`), `_chunks()` (`948–968`), `_index_chunks()` (`1205–1234`), `ingest_paper()` (`1247–1404`), `_query_chunks()` (`1418–1462`), `get_paper_chunks()` (`1548–1565`), `health_status()` (`1663–1693`) still key records on external `metadata["id"]` with no `collection.delete`, dimension checks, metadata fingerprint, or generation IDs.
2. **Neo4j in [`backend/pipeline.py`](../backend/pipeline.py):** `_neo4j_driver()` (`1032–1044`), `_extract_graph()` (`1047–1106` discards `chunk["id"]`), `_write_graph()` (`1114–1202`), `_query_graph()` (`1465–1503`), `get_graph_for_paper()` (`1568–1603`), `get_graph()` (`1606–1635`), `get_graph_search()` (`1638–1660`).
3. **Auth, Identity & Routes (`backend/main.py`, `backend/paper_identity.py`, `backend/auth.py`):** `POST /api/papers/ingest` (`532–621`) uses `get_authenticated_caller`, SQLite leases (`149–694`), and JWT-free workers; retrieval routes (`main.py:633–728`) still inject `get_current_user`; `workspaces`/`workspace_papers` exist in Supabase RLS migrations without backend helpers yet.

---

## 3. ChromaDB Target Model, ABA Counters, Metadata Fingerprint & Compatibility

### Collection Topology & `chromadb 1.5.9` Validation Rules
Retain **one shared reusable collection** (`CHROMA_COLLECTION`, default `"researchgraph_public"`, metadata `{"hnsw:space": "cosine", "rg:embedding_model": ..., "rg:embedding_dimension": ..., "rg:schema_version": ...}`) rather than per-user or per-workspace collections. `chromadb 1.5.9` requires flat scalar metadata (`str`, `int`, `float`, `bool`, `SparseVector`, or non-empty homogeneous lists; `None` stripped before upsert) and single-key top-level `where` dicts (`$and`/`$or` >= 2 clauses; `$in` non-empty lists; `[]` short-circuits before calling Chroma).

### Four-Level Vector Identity & Citation Metadata Fingerprint

```python
# 1. Logical Chunk Identity (cross-store invariant for provenance & citations)
content_hash = hashlib.sha256(normalized_chunk_text.encode("utf-8")).hexdigest()
chunk_id = hashlib.sha256(
    f"{owner_id}|{paper_uuid}|{chunker_version}|{chunk_index}|{content_hash}".encode("utf-8")
).hexdigest()

# 2A. Text & Embedding Fingerprint (determines whether embeddings can be reused)
content_manifest_hash = hashlib.sha256(
    "\n".join(f"{c['chunk_index']}:{c['content_hash']}" for c in ordered_chunks).encode("utf-8")
).hexdigest()
vector_text_fingerprint = hashlib.sha256(
    f"{owner_id}|{paper_uuid}|{content_manifest_hash}|{chunker_version}|{embedding_model}|{embedding_dimension}".encode("utf-8")
).hexdigest()

# 2B. Canonical Citation & Retrieval Metadata Fingerprint
# Includes all persisted retrieval/citation-relevant attributes across document & ordered chunks
metadata_manifest = {
    "source_type": source_type,          # e.g. "open_access_pdf" | "abstract_only" | "private_upload"
    "access_type": access_type,          # e.g. "open_access_pdf" | "abstract_only" | "private_upload"
    "title": canonical_title,
    "doi": canonical_doi_or_none,
    "external_id": genuine_external_id_or_none,
    "source_url": source_url_or_none,
    "chunk_citations": [
        {
            "chunk_index": c["chunk_index"],
            "page": c["metadata"].get("page"),
            "section": c["metadata"].get("section"),
        }
        for c in ordered_chunks
    ],
}
vector_metadata_fingerprint = hashlib.sha256(
    json.dumps(metadata_manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
).hexdigest()

# Combined Vector Content+Metadata Fingerprint
vector_content_fingerprint = hashlib.sha256(
    f"{vector_text_fingerprint}|{vector_metadata_fingerprint}".encode("utf-8")
).hexdigest()

# 3. Durable Monotonically Sequenced Physical Generation ID
# Allocated inside SQLite BEGIN IMMEDIATE + expected_job_id fence: vector_generation_seq += 1
generation_id = f"vgen_{next_seq:06d}_{uuid.uuid4().hex[:16]}"

# 4. Physical ChromaDB Record ID (Chroma ids[i])
vector_record_id = hashlib.sha256(
    f"{owner_id}|{paper_uuid}|{generation_id}|{chunk_id}".encode("utf-8")
).hexdigest()
```

### Vector Reuse vs Metadata-Only CoW Refresh vs Full Rebuild Decision Matrix

| Condition (`current` published state vs computed fingerprints) | Behavior |
|---|---|
| `not force_rebuild` AND `vector_ready == True` AND `vector_generation_id` exists AND `vector_text_fingerprint` matches AND `vector_metadata_fingerprint` matches | **Exact Reuse:** Skip Chroma write and reuse existing published `vector_generation_id` (`0` embed calls, `0` Chroma ops). |
| `not force_rebuild` AND `vector_ready == True` AND `vector_text_fingerprint` matches **AND ONLY `vector_metadata_fingerprint` changed** (e.g., updated `page`, `section`, `title`, `doi`, `external_id`, `source_url`, `access_type`) | **Verified Zero-Reembedding Metadata-Only CoW Copy:** Increment `vector_generation_seq` -> allocate new `vgen_...` bound to `job_id` -> paginate source chunks (`where={"$and": [{"owner_id": owner_id}, {"paper_uuid": paper_uuid}, {"generation_id": old_vgen}]}`, `include=["embeddings", "documents", "metadatas"]`) -> sort zipped records by `chunk_index` -> verify exact count, `sha256(normalize(doc)) == content_hash`, `len(embedding) == embedding_dimension`, `chunk_id`, `metadata_fingerprint`, and 1-to-1 `vector_record_id` alignment -> upsert refreshed metadata (**`0` embedding API calls!**) -> fenced publish -> mark `old_vgen` reclaimable. **Fallback/Abort:** On any missing, duplicated, misordered, corrupted, or dimension/model/fingerprint-incompatible record, abort metadata copy cleanly (without publishing) and fall back to full `EmbeddingProvider.embed()`. |
| Changed text (`vector_text_fingerprint` differs), unready/missing published vector, OR `force_rebuild == True` | **Full CoW Build:** Increment `vector_generation_seq` -> allocate fresh `vgen_...` bound to `job_id` -> compute embeddings -> upsert -> fenced publish -> reclaim obsolete generations. |

**Why CoW Zero-Reembedding Refresh beats mutating `old_vgen` in place:** Concurrent readers never observe partially updated page/citation metadata across multi-batch updates, expired workers still cannot corrupt published generations, and unchanged text avoids redundant Embedding API charges. *(Vector generations remain completely immutable once written!)*

### Verified Zero-Reembedding Metadata-Only CoW Copy Protocol

1. **Paginated Source Query:** Read source records using explicit filter `where={"$and": [{"owner_id": owner_id}, {"paper_uuid": paper_uuid}, {"generation_id": old_vgen}]}` and `include=["embeddings", "documents", "metadatas"]` in deterministic `limit=page_size` (`500`), `offset` pages until exhausted (ensuring large multi-page papers are never truncated).
2. **Zip & Strict `chunk_index` Alignment:** For each page, confirm equal-length non-`None` `ids`, `embeddings`, `documents`, and `metadatas`, zip `(src_id, src_emb, src_doc, src_meta)` tuples, verify `isinstance(chunk_index, int)` with zero duplicates/gaps covering `[0, ..., len(ordered_chunks) - 1]`, and sort all records strictly by `chunk_index`.
3. **Integrity & Dimension Verification:** Pair sorted source records 1-to-1 against `ordered_chunks` and verify for every index `i`: (a) `sha256(normalize_text(src_doc)) == src_meta.get("content_hash") == ordered_chunks[i]["content_hash"]`, (b) `src_meta.get("chunk_id") == ordered_chunks[i]["chunk_id"]`, (c) `src_meta.get("metadata_fingerprint") == current.vector_metadata_fingerprint` (confirming uncorrupted source provenance), (d) `src_emb is not None` and actual `len(src_emb) == active_embedding_dimension` (and `embedding_model == active_embedding_model`), and (e) exact 1-to-1 alignment mapping source `(chunk_index, chunk_id)` to destination `vector_record_id = sha256(f"{owner_id}|{paper_uuid}|{new_vgen}|{chunk_id}")`.
4. **Abort / Full Re-Embed Fallback:** Any missing record, duplicate or invalid `chunk_index`, unparseable/corrupt `document`, `chunk_id`/`metadata_fingerprint` mismatch, or vector dimension/model mismatch **aborts metadata copy immediately before publication** (`new_vgen` remains unpublished/reclaimable) and executes full `EmbeddingProvider.embed()`. Only verified runs write refreshed metadata with **`0` embed calls**.

### Target ChromaDB Metadata Schema

| Metadata Key | Presence | Type | Semantics & Constraints |
|---|---|---|---|
| `owner_id` | Mandatory | `str` (UUID) | Verified owner UUID (`_require_owner_id`). |
| `paper_uuid` | Mandatory | `str` (UUID) | Canonical Supabase `public.papers.id` UUID. |
| `paper_id` | Mandatory | `str` (UUID) | Equal to `paper_uuid` (compatibility key; never external ID). |
| `generation_id` | Mandatory | `str` | Monotonic physical generation ID (`vgen_{seq:06d}_{uuid4_hex16}`). |
| `generation_seq` | Mandatory | `int` (`>= 1`) | Durable monotonic sequence integer for ordering & reconciliation guards. |
| `content_fingerprint` | Mandatory | `str` (64-hex) | Combined `vector_content_fingerprint`. |
| `text_fingerprint` | Mandatory | `str` (64-hex) | `vector_text_fingerprint` (text manifest + chunker + model + dim). |
| `metadata_fingerprint` | Mandatory | `str` (64-hex) | Canonical `vector_metadata_fingerprint` covering page, section, title, doi, external_id, source_url, source_type, access_type. |
| `chunk_id` | Mandatory | `str` (64-hex) | Stable logical chunk identity shared with Neo4j & citations. |
| `chunk_index` | Mandatory | `int` (`>= 0`) | Deterministic 0-based ordinal within document chunks. |
| `source_type` | Mandatory | `str` | `"open_access_pdf"` \| `"abstract_only"` \| `"private_upload"`. |
| `content_hash` | Mandatory | `str` (64-hex) | SHA-256 of normalized chunk text. |
| `chunker_version` | Mandatory | `str` | Configured chunker version tag. |
| `embedding_model` | Mandatory | `str` | Active embedding model identifier. |
| `embedding_dimension` | Mandatory | `int` (`> 0`) | Verified vector dimension matching the collection. |
| `external_id` | **Optional** | `str` | Present **only** when a genuine external identifier exists; omitted on private uploads without external aliases; **never populated with `paper_uuid` or placeholder text**. |
| `source_url` | Optional | `str` | Public landing URL when available (`None` omitted). |
| `title`, `doi`, `page`, `section`, `access_type` | Citations | `str` / `int` | Grounded RAG citation attributes (`None` omitted). |

### Strict ChromaDB Collection Compatibility Verification Policy

Never rely on `collection.peek(limit=1)` to infer homogeneity across vectors, and never rely on racy post-create `Collection.modify()` calls. Every compatibility check MUST validate **all four metadata keys** (`hnsw:space`, `rg:embedding_model`, `rg:embedding_dimension`, `rg:schema_version`):

1. **Brand-new collection:** Create inside an exclusive initialization path (`get_or_create_collection(name=..., metadata={"hnsw:space": "cosine", "rg:embedding_model": expected_model, "rg:embedding_dimension": expected_dim, "rg:schema_version": CHROMA_SCHEMA_VERSION})`) + verify all four keys match the active configuration (`PipelineError` on mismatch).
2. **Existing populated collection (`count() > 0`):** Validate **all four values**:
   - `hnsw:space == "cosine"`
   - `rg:embedding_model == active_embedding_model`
   - `rg:embedding_dimension == active_embedding_dimension`
   - `rg:schema_version == CHROMA_SCHEMA_VERSION`
   If **any** of the four keys is missing or mismatched, fail closed immediately with **`PipelineError`** and require a new versioned `CHROMA_COLLECTION` or controlled rebuild. Matching `rg:embedding_model`, `rg:embedding_dimension`, and `hnsw:space` alone MUST NOT allow a collection with a missing or outdated `rg:schema_version` to proceed.
3. **Empty existing collection (`count() == 0`) with missing or mismatched metadata among the four keys:** Do not use racy `Collection.modify()`; fail closed or re-create cleanly under an exclusive initialization path verifying all four keys (`PipelineError` if still mismatched).
4. **Legacy populated collection (`count() > 0`) lacking any of the four compatibility keys:** **Reject immediately (`PipelineError`)**; require a new versioned collection or controlled rebuild.

---

## 4. Neo4j Target Model, Monotonic Counters & Clean Reclamation

### 4-Node, 5-Relationship Reified Provenance Model

```mermaid
erDiagram
    PAPER {
        string owner_id
        string paper_uuid
        string external_id
        string title
        string source_provider
        string doi
        string source_url
        string paper_node_key
    }
    CHUNK {
        string owner_id
        string paper_uuid
        string generation_id
        int generation_seq
        string source_vector_generation_id
        string chunk_id
        string chunk_node_key
        int chunk_index
        string content_hash
        int page
        string section
    }
    EVIDENCE {
        string owner_id
        string evidence_id
        string paper_uuid
        string generation_id
        int generation_seq
        string source_vector_generation_id
        string graph_content_fingerprint
        string chunk_id
        string predicate
        float confidence
        string extraction_version
        string evidence_text
        string source_kind
    }
    ENTITY {
        string owner_id
        string entity_key
        string canonical_name
        string entity_type
        string normalized_name
    }

    PAPER ||--o{ CHUNK : "HAS_CHUNK"
    PAPER ||--o{ EVIDENCE : "HAS_EVIDENCE"
    EVIDENCE }o--o| CHUNK : "SUPPORTED_BY"
    EVIDENCE }o--|| ENTITY : "SUBJECT"
    EVIDENCE }o--|| ENTITY : "OBJECT"
```

### Canonical Graph Content Fingerprint & Monotonic Graph Generation Counter

1. **Canonical Fact Manifest (`graph_content_fingerprint`):**
   Normalize every fact `(source_kind, chunk_id, subject_type, subject_identity, predicate, object_type, object_identity, evidence_hash, confidence)` (`evidence_hash = sha256(" ".join(evidence_text.split()))`, `confidence = f"{min(1.0, max(0.0, float(confidence))):.4f}"`), deduplicate, sort lexicographically across the full 9-tuple into `sorted_unique_fact_tuples`, and hash an explicit canonical dictionary:
   ```python
   canonical_payload = {
       "owner_id": owner_id,
       "paper_uuid": paper_uuid,
       "source_vector_generation_id": active_vector_gen_id,
       "extraction_version": extraction_version,
       "graph_schema_version": GRAPH_SCHEMA_VERSION,
       "facts": sorted_unique_fact_tuples,
   }
   graph_content_fingerprint = hashlib.sha256(
       json.dumps(canonical_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
   ).hexdigest()
   ```
2. **Monotonic Graph Generation ID (`graph_generation_id`):**
   Allocated under `BEGIN IMMEDIATE` + `expected_job_id` before any Neo4j write transaction: increment `graph_generation_seq += 1`, compute `graph_generation_id = f"ggen_{graph_generation_seq:06d}_{uuid.uuid4().hex[:16]}"`.
   - Reuse rule: if `not force_rebuild`, `current.graph_ready is True`, `current.source_vector_generation_id == active_vector_gen_id`, AND `current.graph_content_fingerprint == computed_graph_content_fingerprint`, reuse `current.graph_generation_id` cleanly. Any changed facts, vector generation, extraction/schema version, or forced rebuild increments `graph_generation_seq` and allocates a brand-new `ggen_*` incarnation.
   - Store `generation_id`, `generation_seq`, and `source_vector_generation_id` on every `:Chunk` and `:Evidence` node. (`:Paper` keeps optional `external_id`, `null`/omitted on private uploads; `:Entity` remains owner-scoped via `entity_key`.)

### Fixed Independent Neo4j Stale-Generation Cleanup

Inside a single ACID `session.execute_write` transaction for `obsolete_gen != current.graph_generation_id`:
- **Statement 1 (Delete obsolete Evidence):**
  ```cypher
  MATCH (p:Paper {owner_id:$owner_id, paper_uuid:$paper_uuid})-[:HAS_EVIDENCE]->(ev:Evidence {owner_id:$owner_id, paper_uuid:$paper_uuid, generation_id:$obsolete_gen})
  DETACH DELETE ev
  ```
- **Statement 2 (Unconditionally delete obsolete Chunks even if Evidence count == 0):**
  ```cypher
  MATCH (p:Paper {owner_id:$owner_id, paper_uuid:$paper_uuid})-[:HAS_CHUNK]->(c:Chunk {owner_id:$owner_id, paper_uuid:$paper_uuid, generation_id:$obsolete_gen})
  DETACH DELETE c
  ```
Leaves `:Paper` and active `:Entity` nodes untouched.

### Neo4j Version-Compatible Constraint & Index DDL (`neo4j>=5.28,<7.0`, Driver `6.4.1`)

| Constraint / Index | Cypher DDL (`IF NOT EXISTS`) | Compatibility |
|---|---|---|
| **Paper Composite Uniqueness** | `CREATE CONSTRAINT rg_paper_owner_uuid_unique IF NOT EXISTS FOR (p:Paper) REQUIRE (p.owner_id, p.paper_uuid) IS UNIQUE` | **All Neo4j `5.x+` Editions (Community, Enterprise & AuraDB)** — always applied unconditionally (never skipped on Community). |
| **Paper Portable Key & Lookup** | `CREATE CONSTRAINT rg_paper_node_key_unique IF NOT EXISTS FOR (p:Paper) REQUIRE p.paper_node_key IS UNIQUE` <br> `CREATE INDEX rg_paper_owner_uuid_idx IF NOT EXISTS FOR (p:Paper) ON (p.owner_id, p.paper_uuid)` | **All Neo4j `5.x+` Editions (Community, Enterprise & AuraDB)**. |
| **Chunk Uniqueness & Gen Lookup** | `CREATE CONSTRAINT rg_chunk_node_key_unique IF NOT EXISTS FOR (c:Chunk) REQUIRE c.chunk_node_key IS UNIQUE` <br> `CREATE INDEX rg_chunk_owner_paper_gen_idx IF NOT EXISTS FOR (c:Chunk) ON (c.owner_id, c.paper_uuid, c.generation_id)` | **All Neo4j `5.x+` Editions (Community, Enterprise & AuraDB)**. |
| **Entity Uniqueness & Lookup** | `CREATE CONSTRAINT rg_entity_key_unique IF NOT EXISTS FOR (e:Entity) REQUIRE e.entity_key IS UNIQUE` <br> `CREATE INDEX rg_entity_owner_type_norm_idx IF NOT EXISTS FOR (e:Entity) ON (e.owner_id, e.entity_type, e.normalized_name)` | **All Neo4j `5.x+` Editions (Community, Enterprise & AuraDB)**. |
| **Evidence Uniqueness & Gen Lookup** | `CREATE CONSTRAINT rg_evidence_id_unique IF NOT EXISTS FOR (ev:Evidence) REQUIRE ev.evidence_id IS UNIQUE` <br> `CREATE INDEX rg_evidence_owner_paper_gen_idx IF NOT EXISTS FOR (ev:Evidence) ON (ev.owner_id, ev.paper_uuid, ev.generation_id)` | **All Neo4j `5.x+` Editions (Community, Enterprise & AuraDB)**. |
| **Enterprise-Only Property Existence / Node Key (Optional)** | e.g. `CREATE CONSTRAINT rg_paper_owner_uuid_node_key IF NOT EXISTS FOR (p:Paper) REQUIRE (p.owner_id, p.paper_uuid) IS NODE KEY`, `FOR (c:Chunk) REQUIRE c.generation_id IS NOT NULL` | **Enterprise / AuraDB ONLY** — `dbms.components()` Enterprise edition check is used **strictly** for `IS NODE KEY` and `IS NOT NULL` property existence constraints (never to skip composite `IS UNIQUE`). |

---

## 5. SQLite Publication Pointers, Counter Persistence & Owner Isolation

Keep `status.sqlite3` DDL verbatim (`paper_statuses(owner_id, paper_id, data, updated_at)`, `PRIMARY KEY(owner_id, paper_id)`). All sequence, lease, publication, and reconciliation state resides in JSON `data`, illustrated below using two internally consistent states:

#### Example A — Published Quiescent State (`status: "ready"`)

```json
{
  "paper_id": "33333333-3333-4333-8333-333333333333",
  "canonical_paper_id": "33333333-3333-4333-8333-333333333333",
  "external_id": null,
  "status": "ready",
  "stage": "complete",
  "job_id": "job-a-uuid",
  "attempt": 3,
  "heartbeat_at": "2026-12-05T16:10:05Z",
  "lease_expires_at": null,
  "vector_ready": true,
  "graph_ready": true,
  "vector_generation_seq": 2,
  "vector_generation_id": "vgen_000002_a91f...",
  "vector_text_fingerprint": "sha256-text-fp",
  "vector_metadata_fingerprint": "sha256-citation-meta-fp",
  "vector_content_fingerprint": "sha256-combined-vector-fp",
  "embedding_model": "text-embedding-3-small",
  "embedding_dimension": 1536,
  "active_pending_vector_generation_id": null,
  "pending_vector_generations": [],
  "reclaimable_vector_generations": [
    {"generation_id": "vgen_000001_71cc...", "seq": 1, "retired_at": "2026-12-05T16:10:00Z", "verified_empty_passes": 1}
  ],
  "graph_generation_seq": 2,
  "graph_generation_id": "ggen_000002_44de...",
  "source_vector_generation_id": "vgen_000002_a91f...",
  "graph_content_fingerprint": "sha256-canonical-fact-manifest",
  "active_pending_graph_generation_id": null,
  "pending_graph_generations": [],
  "reclaimable_graph_generations": [
    {"generation_id": "ggen_000001_0e2b...", "seq": 1, "retired_at": "2026-12-05T16:10:05Z", "verified_empty_passes": 1}
  ]
}
```

#### Example B — Active Build State After Lease Takeover (`status: "processing"`)

Shows Worker B (`job-b-uuid`) holding the active lease and building `vgen_000004_c31d...` while Worker A's abandoned `vgen_000003_dead...` (`job-a-uuid`) remains unpublished and unprotected pending reclamation:

```json
{
  "paper_id": "33333333-3333-4333-8333-333333333333",
  "canonical_paper_id": "33333333-3333-4333-8333-333333333333",
  "external_id": null,
  "status": "processing",
  "stage": "indexing_vectors",
  "job_id": "job-b-uuid",
  "attempt": 4,
  "heartbeat_at": "2026-12-05T16:12:00Z",
  "lease_expires_at": "2026-12-05T16:17:00Z",
  "vector_ready": true,
  "graph_ready": true,
  "vector_generation_seq": 4,
  "vector_generation_id": "vgen_000002_a91f...",
  "vector_text_fingerprint": "sha256-prev-text-fp",
  "vector_metadata_fingerprint": "sha256-prev-meta-fp",
  "vector_content_fingerprint": "sha256-prev-vector-fp",
  "embedding_model": "text-embedding-3-small",
  "embedding_dimension": 1536,
  "active_pending_vector_generation_id": "vgen_000004_c31d...",
  "pending_vector_generations": [
    {
      "generation_id": "vgen_000003_dead...",
      "seq": 3,
      "job_id": "job-a-uuid",
      "allocated_at": "2026-12-05T16:10:30Z"
    },
    {
      "generation_id": "vgen_000004_c31d...",
      "seq": 4,
      "job_id": "job-b-uuid",
      "allocated_at": "2026-12-05T16:12:00Z"
    }
  ],
  "reclaimable_vector_generations": [],
  "graph_generation_seq": 2,
  "graph_generation_id": "ggen_000002_44de...",
  "source_vector_generation_id": "vgen_000002_a91f...",
  "graph_content_fingerprint": "sha256-prev-fact-manifest",
  "active_pending_graph_generation_id": null,
  "pending_graph_generations": [],
  "reclaimable_graph_generations": []
}
```

### Monotonic Counter, Permanent Lease Fencing & Takeover Rules
1. **Strict Non-Decrement Invariant:** `vector_generation_seq` and `graph_generation_seq` MUST NEVER decrement or reset while any remote records for that `(owner_id, paper_uuid)` can exist. Every `ingest_paper()` error handler, `release_failed_claim()`, `claim_ingestion_status()`, and `_consolidate_owner_status_candidates()` (`backend/pipeline.py:457–643`) takes `max(seq)` across existing/candidate rows and preserves `pending_*_generations` and `reclaimable_*_generations` unconditionally (clearing `active_pending_*_generation_id = None` on new claim without erasing un-reconciled `pending_*` tracking).
2. **Permanent Expired-Lease Fencing (Heartbeat & Renewal):** Every SQLite heartbeat, status update, and lease-renewal operation (`_save_status_for_job` at `backend/pipeline.py:246–288`, `_renew_lease` at `291–303`) MUST verify ALL THREE conditions atomically inside `_status_write_tx()` (`BEGIN IMMEDIATE`):
   - `current.get("job_id") == expected_job_id` (expected `job_id` matches the current job);
   - `lease_exp is not None and lease_exp > now_utc` (the lease has NOT already expired); AND
   - `_is_row_active(current, now_utc, grace)` / `current.get("status") in _ACTIVE_INGESTION_STATUSES` (the worker still owns the active claim, not released, failed, superseded, or completed).
   **An expired lease is permanently terminal for that `job_id`.** A worker MUST NOT revive, heartbeat, or extend its expired lease (`LeaseLostError`), **even if no replacement worker has claimed the paper yet**.
3. **Pending-Generation Ownership Allocation Before Remote Writes:** Inside SQLite `BEGIN IMMEDIATE` (passing all three active-lease checks above with `expected_job_id == current["job_id"]`), increment `seq += 1`, set `active_pending_*_generation_id = new_gen`, append `{"generation_id": new_gen, "seq": seq, "job_id": expected_job_id, "allocated_at": now_iso}` to `pending_*_generations`, and commit *before* dispatching Chroma upsert or Neo4j `execute_write`.
4. **Prohibition on Pending-Generation Adoption & Publication Impossibility Proof:**
   - **No Pending Adoption on Takeover:** A replacement worker (`job-b-uuid`) claiming an expired lease (`job-a-uuid`) MUST claim a new `job_id` via `claim_ingestion_status()` and is **strictly prohibited** from adopting, resuming writes into, or publishing Worker A's pending generation (`A1`). Only a pre-existing *published*, fingerprint-matched healthy `vector_generation_id` / `graph_generation_id` may be reused; every lease takeover that needs a new build MUST allocate a strictly higher sequence (`seq_B > seq_A`) and a brand-new `generation_id` (`B1`, bound to `job_B`), updating `active_pending_*_generation_id = B1` while superseded `A1` becomes non-active (`A1.job_id != current["job_id"]`).
   - **Why a Generation Selected for Deletion Can Never Become Published:** Reconciliation/cleanup marks `A1` for deletion **only** after a `BEGIN IMMEDIATE` SQLite re-check confirms `A1` is NOT `published_gen` AND does NOT satisfy active pending ownership (`A1 == active_pending` AND `A1.job_id == S["job_id"]` AND `_is_row_active(S)`). Because expired leases are permanently terminal for `job_A` (even with no replacement yet) and any takeover gives `job_B != job_A` while forbidding pending adoption, `expected_job_id == current["job_id"]` + unexpired `_is_row_active()` rejects any delayed heartbeat or publish attempt by Worker A (`LeaseLostError`), and Worker B cannot adopt `A1`. Thus `A1` can never transition into `published` even if Worker A finishes a delayed HTTP upsert or Bolt transaction afterward—it remains unpublished orphan state reclaimed on subsequent sweep.
5. **Per-`(owner_id, paper_uuid)` Non-Reuse & Entropy:** Relying on UUID4 alone is probabilistic and omits monotonic ordering guarantees across sweeps or storage inspections; combining a durable SQLite integer (`{seq:06d}`) scoped per `(owner_id, paper_uuid)` with a `uuid4().hex[:16]` random suffix (providing additional collision resistance across concurrent/reset boundaries) guarantees strict per-`(owner_id, paper_uuid)` non-reuse as long as SQLite status and remote stores share the same lifecycle.
6. **Owner Isolation:** `owner_id` stems strictly from `AuthenticatedCaller`; all logical/physical keys hash `owner_id`; runtime APIs use RLS + Python post-filters (zero `SUPABASE_SERVICE_ROLE_KEY`).

---

## 6. Workspace Authorization Design

Workspaces remain strictly a Supabase Postgres authorization boundary (`public.workspaces`, `public.workspace_papers`):
1. `get_authenticated_caller()` validates Bearer JWT -> `AuthenticatedCaller(user_id, access_token)`.
2. Read-only RLS helpers in [`backend/paper_identity.py`](../backend/paper_identity.py): `get_owned_workspace()`, `list_workspace_paper_uuids()`, `resolve_authorized_paper_uuids()`.
3. Empty authorized scope returns empty/`insufficient_context` before touching Chroma/Neo4j; Supabase outages fail closed (`503`); foreign single-paper/workspace access returns `404`.

---

## 7. Chunk and Evidence Provenance

1. **Paper:** Canonical `(owner_id, paper_uuid)` in Supabase + optional genuine `external_id`.
2. **Vector:** Physical `vector_record_id` carrying unique monotonic `generation_id`, `generation_seq`, `content_fingerprint`, `text_fingerprint`, `metadata_fingerprint`, `embedding_model`, `embedding_dimension`, and logical `chunk_id`.
3. **Graph Chunk:** `(:Chunk)` with unique `chunk_node_key`, `generation_id = graph_generation_id`, `generation_seq`, `source_vector_generation_id`, and logical `chunk_id` matching ChromaDB (full text stays in Chroma).
4. **Graph Evidence:** `(:Evidence)` retains validated logical `chunk_id` (`pipeline.py:1087`), `generation_id`, `generation_seq`, `source_vector_generation_id`, `graph_content_fingerprint`, `predicate`, `confidence`, `extraction_version`, `source_kind` (`"chunk"` -> `[:SUPPORTED_BY]->(:Chunk)`; `"metadata"` -> no `SUPPORTED_BY`).

---

## 8. Ingestion Flow & Repeatable Orphan Reconciliation

Preserves Phase 8C.2's JWT-free worker contract `(owner_id, paper_uuid, provider_metadata, job_id)`:

1. **Vector Stage:** Compute `vector_text_fingerprint` + `vector_metadata_fingerprint`. Reuse published `V_cur` if both match & healthy; run Verified Zero-Reembedding CoW Copy (falling back to full embed on any verification failure) if only `vector_metadata_fingerprint` changed; else compute embeddings and validate collection compatibility. For any new vector build, allocate next `vector_generation_seq` + `V_new` (`{"generation_id": V_new, "seq": seq, "job_id": job_id, "allocated_at": ...}`) inside SQLite under `expected_job_id` (never adopting a prior worker's pending generation on takeover), write to Chroma under `V_new`, flip SQLite `vector_generation_id = V_new` (`expected_job_id`-fenced + active `pending` ownership check), queue `old_vgen`s into `reclaimable_vector_generations`, and delete them explicitly.
2. **Graph Stage:** Extract normalized facts -> compute canonical `graph_content_fingerprint` bound to `V_cur` (= `V_new` or reused). Reuse `G_cur` if unchanged & `source_vector_generation_id == V_cur`; else allocate next `graph_generation_seq` + `G_new` (`{"generation_id": G_new, "seq": seq, "job_id": job_id, "allocated_at": ...}`) in SQLite under `expected_job_id` (never adopting a prior worker's pending generation on takeover), write `(:Paper)`, `(:Chunk)`, `(:Entity)`, `(:Evidence)` in Neo4j `execute_write`, flip `graph_generation_id = G_new` + `source_vector_generation_id = V_cur` atomically in SQLite, queue `old_ggen`s, and run two-statement Neo4j cleanup.

### Mandatory Recurring Late-Write Orphan Reconciliation Mechanism (ChromaDB & Neo4j)

Periodic orphan reconciliation is a **required operational mechanism**—scheduled independently of ingestion and runnable out-of-band—independently repeatable per `(owner_id, paper_uuid)` and independently per storage system (`ChromaDB` vs `Neo4j`):

1. **Delayed-Confirm Retention Window:** Retired entries inside `reclaimable_*_generations` remain tracked (`{generation_id, seq, retired_at, verified_empty_passes}`) across initial deletes until `now_utc - retired_at >= LATE_WRITE_RECLAIM_GRACE_SECONDS` (e.g. `120s`) **AND** a post-grace read (`collection.get(limit=1)` / `MATCH (n:Chunk|Evidence {generation_id}) RETURN count(n)`) confirms `0` remote records remain.
2. **Independent Live Store Discovery Sweep (`reconcile_vector_generations`, `reconcile_graph_generations`):** Operates independently for ChromaDB (against `vector_generation_seq` / `vector_generation_id` / `active_pending_vector_generation_id`) and Neo4j (against `graph_generation_seq` / `graph_generation_id` / `active_pending_graph_generation_id`), discovering live remote generations directly even when prior SQLite retirement entries have already been cleared:
   - Scan live remote `(generation_id, generation_seq)` records for `(owner_id, paper_uuid)` via paginated `collection.get(where={"$and": [{"owner_id": owner_id}, {"paper_uuid": paper_uuid}]}, include=["metadatas"])` (ChromaDB) or `MATCH (n) WHERE (n:Chunk OR n:Evidence) AND n.owner_id=$owner_id AND n.paper_uuid=$paper_uuid RETURN DISTINCT n.generation_id AS gid, n.generation_seq AS gseq` (Neo4j).
   - Take an initial SQLite snapshot `S` (`snapshot_seq = S["vector_generation_seq"]` for ChromaDB; `snapshot_seq = S["graph_generation_seq"]` for Neo4j):
     - **`protected_gens` (NEVER delete):**
       1. Currently published generation (`S["vector_generation_id"]` or `S["graph_generation_id"]`).
       2. A pending generation record `P` in `S["pending_*_generations"]` **ONLY IF ALL THREE CONDITIONS HOLD:** (a) `P["generation_id"] == S["active_pending_*_generation_id"]`, (b) `P["job_id"] == S["job_id"]` (allocating worker owns the current status row), AND (c) `_is_row_active(S, now_utc)` confirms a valid, unexpired lease. Superseded/abandoned pending entries from prior jobs are NOT protected.
       3. Any remote generation whose embedded sequence satisfies **`seq > snapshot_seq`**, because it may have been allocated concurrently after snapshot `S` was captured.
     - **Eligible for reclamation (`seq <= snapshot_seq`):** Every remote generation with **`seq <= snapshot_seq`** not in `protected_gens` (covering failed, abandoned `seq == snapshot_seq`, superseded/expired-lease pending, retired, and post-sweep resurrected `A1` generations).
   - **Pre-Delete Re-Verification Guard:** Immediately before sending any remote delete for `target_gen`, re-read current SQLite state inside `BEGIN IMMEDIATE` and re-evaluate `published` + the 3-part active pending ownership guard so `target_gen` has not become protected, then delete strictly targeting `generation_id == target_gen`. Because any candidate passing this guard lacks active lease ownership and cannot be adopted by replacement workers, `target_gen` can never subsequently become published even if an expired worker finishes a delayed write afterward. Repeated sweeps are 100% idempotent and clean up post-sweep resurrected writes automatically.

### Operational Reconciliation Scheduler & Runner (`backend/reconciler.py`, `backend/main.py`)

1. **Independent Execution Paths (`8C.3C`):** Planned [`backend/reconciler.py`](../backend/reconciler.py) (new module in `8C.3C`) provides `ReconciliationRunner`, executing `run_reconciliation_sweep()` on a configurable background interval (`RG_RECONCILE_INTERVAL_SECONDS`, default `60s`, min `5s`) inside [`backend/main.py`](../backend/main.py) FastAPI `lifespan` via a managed background asyncio task dispatching synchronous SQLite/Chroma/Neo4j calls via `anyio.to_thread.run_sync`, **plus** a standalone `python -m backend.reconciler [--once]` CLI entrypoint—decoupled cleanly from `/api/papers/ingest`.
2. **Target Enumeration:** Each sweep enumerates every `(owner_id, paper_id)` from `status.sqlite3` via a read-only SQLite helper (`list_reconciliation_targets()` using `SELECT owner_id, paper_id FROM paper_statuses ORDER BY updated_at ASC`, bounded batch size `RG_RECONCILE_BATCH_SIZE`), optionally merges configured orphaned remote `(owner_id, paper_uuid)` discovery, and runs `reconcile_vector_generations` (`8C.3A`) and `reconcile_graph_generations` (`8C.3B`) per paper with per-paper fault isolation so one failure never starves other papers.
3. **Process Restart Survival:** All sequence counters, `pending_*` ownership records (`generation_id`, `seq`, `job_id`, `allocated_at`), and `reclaimable_*` retirement timestamps reside durably in shared `RESEARCHGRAPH_DATA_DIR/status.sqlite3`; live orphan generations reside in ChromaDB/Neo4j. FastAPI `lifespan` restarts scheduling automatically on process startup (with optional immediate jittered boot sweep) and reconstructs complete reconciliation state directly from SQLite + remote stores with zero reliance on volatile memory queues.
4. **Visible Failure Handling:** Sweep errors never swallow exceptions silently: each per-paper or store error emits structured `ERROR` logs (`event=reconcile_sweep_error`, `store`, `owner_id`, `paper_uuid`, `error`), leaves unverified retirement/pending state intact for the next sweep, and updates `health_status()` in `backend/pipeline.py` (exposed at `GET /api/health` in `backend/main.py`) with `reconciler: {running, last_sweep_at, last_success_at, last_error, consecutive_failures, reclaimed_vectors_total, reclaimed_graphs_total}` (marking `status="degraded"` when `consecutive_failures >= RG_RECONCILE_ALERT_THRESHOLD`).
5. **Overlapping-Sweep Control & Concurrency Safety:** An in-process non-reentrant `threading.Lock` ensures at most one sweep executes per worker process at a time (skipping/coalescing an overlapping tick with structured logging rather than stacking concurrent sweeps). Across multiple worker processes or CLI invocations, an optional non-blocking SQLite advisory runner lease avoids redundant duplicate sweeps, **while** overlapping execution remains inherently safe due to `seq <= snapshot_seq` bounds, `BEGIN IMMEDIATE` pre-delete SQLite re-verification, and idempotent generation-targeted remote deletes.

---

## 9. Retrieval Flow & Cross-Store Consistency Rules

| Path | Enforcement & Causal Consistency Policy |
|---|---|
| **A. Vector Retrieval (`_query_chunks`)** | Filter `(owner_id, paper_uuid, vector_generation_id == V_cur)`; skip empty `V_cur`; late/resurrected `A1` never matches `generation_id == V_cur`. |
| **B. Graph-Only (`_query_graph`, `get_graph_for_paper`, `get_graph`, `get_graph_search`)** | Strict fail-closed policy: serve `G_cur` **only** when `graph_ready == True`, `graph_generation_id is not None`, AND **all three** consistency conditions hold: (1) `vector_generation_id is not None`, (2) `source_vector_generation_id is not None`, AND (3) `source_vector_generation_id == vector_generation_id`. Never serve a graph merely because `vector_generation_id` is `None`; otherwise return an empty or explicitly inconsistent result (`graph_consistent: False`). |
| **C. Hybrid RAG (`query_research`)** | Resolve `V_cur` per authorized paper (`vector_generation_id is not None`); include graph evidence **only** for papers where `source_vector_generation_id is not None AND source_vector_generation_id == V_cur`. Any paper missing or mismatching its graph source pointer degrades cleanly to vector-only without mixing stale/orphaned graph evidence with `V_cur`. |
| **D. Workspace Scoped** | Resolve `list_workspace_paper_uuids` via RLS caller JWT; enforce Paths A–C (including all 3 strict graph-only pointer checks) per paper's generation state. |
| **E. Single Paper (`/chunks`, `/graph/paper`)** | `get_authenticated_caller` + `404` on foreign/unmapped paper; strict `V_cur` / strict 3-condition consistent graph gating (`graph_consistent: False` + empty graph when violated). |
| **F. Comparison (`/api/compare` future)** | Compare chunks + consistent `(Paper)-[:HAS_EVIDENCE]` across >= 2 authorized `paper_uuid`s. |

---

## 10. Failure, Recovery & Concurrency Scenario Evaluation

**Atomicity Statement:** Local SQLite, ChromaDB, and Neo4j do **not** participate in distributed 2PC atomic commits. Safety holds via durable monotonic SQLite sequences, `expected_job_id`-fenced publication, `source_vector_generation_id` causal verification, and repeatable late-write reconciliation.

| Scenario | Exact Execution Trace & Outcome |
|---|---|
| **1. ChromaDB succeeds (`V2`), Neo4j fails** | `V2` published (`vector_ready=True, vector_generation_seq=2`), `source_vector_generation_id` still `V1` (`!= V2`). Hybrid RAG uses `V2` vector-only without stale `G1`; standalone graph endpoints return `graph_consistent=False`. Retry preserves `vector_generation_seq=2`, reuses `V2` without re-embedding, builds & publishes `G2` (`source_vector_generation_id=V2`), and reclaims `G1`. |
| **2. Worker A loses lease (`LeaseLostError`), Terminal Expiration & Takeover Non-Adoption** | Worker A (`job_A`) allocates `seq=1 (A1)` and its lease expires; Worker A cannot renew/heartbeat `job_A` even before Worker B claims the paper (terminal expiration). Worker B claims a fresh `job_B`, **must NOT adopt `A1`**, allocates `seq=2 (B1)` bound to `job_B`, and publishes `B1`. Worker A fails `expected_job_id` publish fence; `A1` lacks active matching `job_id`/lease so reconciliation reclaims `A1` cleanly without any possibility of `A1` becoming published afterward. |
| **3. ABA Race (`A -> B -> A` while delayed delete of `A1` completes)** | `A` (`seq=1`, `vgen_000001_...`) -> `B` (`seq=2`, `vgen_000002_...`) -> delayed delete targets `vgen_000001_...` -> re-ingest `A`: allocates **`seq=3` (`vgen_000003_...` != `A1`)** despite identical `vector_content_fingerprint` -> delayed delete of `A1` leaves `A2` untouched! |
| **4. Late-Write Resurrected Orphan Recovery (Chroma & Neo4j)** | **1.** Worker A starts remote upsert/Bolt write for `A1` (`seq=1`) and stalls. **2.** Worker B publishes `B1` (`seq=2`). **3.** Initial cleanup deletes `A1` and clears retirement tracking after grace checks. **4.** Worker A's delayed HTTP/Bolt write finishes afterward and **recreates `A1` records**. **5.** Retrieval filters `generation_id == B1` so `A1` remains 100% invisible. **6.** Scheduled `ReconciliationRunner` sweep scans `paper_statuses` independently per store, discovers resurrected `A1` (`seq=1 <= snapshot_seq=2`), protects `B1`, valid matching-`job_id` active pending leases, and `seq > snapshot_seq`, rechecks SQLite state right before delete, and removes `A1` idempotently! |
| **5. Text identical, citation metadata changed (`page`/`doi`/`external_id`/`title`)** | `vector_text_fingerprint` matches, `vector_metadata_fingerprint` differs -> increments `vector_generation_seq`, queries `old_vgen` via `$and` filter (`owner_id`, `paper_uuid`, `generation_id`) with `include=["embeddings", "documents", "metadatas"]` & pagination, sorts zipped tuples by `chunk_index`, verifies `sha256(normalize(doc))`, `len(embedding)`, `chunk_id`, `metadata_fingerprint`, & 1-to-1 `vector_record_id`, upserts refreshed `V_new` metadata (**`0` embedding API calls**; aborts & falls back to full re-embedding on any anomaly), publishes `V_new`, retires `V_cur`. |
| **6. Incompatible embedding model/dimension/schema version or legacy populated Chroma collection** | Compatibility guard validates all 4 keys (`hnsw:space`, `rg:embedding_model`, `rg:embedding_dimension`, `rg:schema_version`) and detects any missing or mismatched key (even if model/dim/space match while `rg:schema_version` is missing/outdated) -> raises `PipelineError` cleanly; requires new versioned `CHROMA_COLLECTION` or controlled rebuild. |

---

## 11. Testing Plan (`backend/tests/`)

1. **Monotonic Counter & ABA Tests (`test_pipeline.py`):**
   - Verify `vector_generation_seq` and `graph_generation_seq` allocate monotonically (`1, 2, 3...`), never decrement across `ingest_paper` failure retries, stale lease reclaims, or `_consolidate_owner_status_candidates()`.
   - Run the **7-step ABA Race Test** confirming `A1` (`seq=1`) != `A2` (`seq=3`) despite equal `content_fingerprint`, and delayed delete of `A1` leaves `A2` queryable.
   - Verify reset warning invariant: fresh empty SQLite + pre-populated external ID collision vs clean-slate synchronized reset.
   - **Abandoned `seq == snapshot_seq` Reclamation Test:** Allocate `seq=1` (`vgen_000001_...` and `ggen_000001_...`), write unpublished partial remote records, expire worker lease while published ID remains `None` and `snapshot_seq == 1` -> verify reconciliation sweep reclaims `seq == snapshot_seq` cleanly (does not stall forever waiting for `seq=2`), and verify `seq > snapshot_seq` (allocated after snapshot) stays protected!
   - **Pending-Generation Ownership (`Abandoned A1` vs `Active B1`) Test (`8C.3A` Chroma & `8C.3B` Neo4j):** Worker A (`job_A`) allocates `A1` (`seq=1`) and expires after writing remote records; Worker B (`job_B`) claims lease, allocates `B1` (`seq=2`, `active_pending = B1`, `job_id = job_B`, valid unexpired lease), and writes remote records. Verify reconciliation reclaims abandoned `A1` while protecting Worker B's active `B1` (because `B1 == active_pending`, `B1.job_id == current["job_id"]`, and `_is_row_active()` is `True`).
   - **Permanent Expired-Lease Fencing Test Matrix (`8C.3A`, `test_pipeline.py`):**
     1. Worker A cannot renew or heartbeat (`_renew_lease` / `_save_status_for_job`) after lease expiration, even when no replacement worker has claimed the paper yet (`LeaseLostError`).
     2. Worker A cannot publish its old generation (`A1`) after Worker B takes over (`LeaseLostError`).
     3. Worker B claims a new `job_id`, allocates a new `generation_id` (`B1`) with a strictly higher sequence (without adopting `A1`), and `B1` remains publishable.
     4. A delayed remote write from Worker A (`A1`) remains an unpublished orphan and is eventually reclaimed by reconciliation.
2. **Mandatory Recurring Orphan Reconciliation, Pre-Delete Concurrency & Runner Tests:**
   - **Pre-Delete Re-Verification, Concurrent Lease Takeover & Delayed Write Test (`8C.3A` Chroma in `test_pipeline.py`; equivalent Neo4j Bolt test in `8C.3B`):** Inject hook immediately before remote delete after initial scan: trigger concurrent lease takeover (`job_A` expired -> `job_B` takes over without adopting `A1` and allocates `B1`), verify pre-delete SQLite `BEGIN IMMEDIATE` re-check inspects updated SQLite state, deletes unprotected `A1` while preserving `B1` (or aborts delete if protection changed), allow Worker A's delayed Chroma upsert (`8C.3A`) / delayed Neo4j Bolt write (`8C.3B`) for `A1` to land after takeover/delete, assert Worker A publish raises `LeaseLostError`, `B1` publishes unaffected, and subsequent reconciliation sweep reclaims delayed `A1` cleanly.
   - **Late Chroma Upsert & Late Neo4j Write Post-Cleanup / Post-Sweep Tests (`test_pipeline.py`):** Run exact 6-step late-write scenario per store after retirement entries were cleared -> verify published `B1` ignores `A1`, repeated sweeps are idempotent, and resurrected `A1` is discovered and deleted independently via `vector_generation_seq` (`8C.3A`) and `graph_generation_seq` (`8C.3B`).
   - **Operational Scheduler / Runner Tests (`backend/tests/test_reconciler.py`, planned in `8C.3C`):** Verify periodic sweeps run independently without ingestion requests, enumerate all `paper_statuses` rows, survive simulated process restarts recovering pre-restart orphans/retirement tracking, log errors visibly & surface failures in `health_status()` without starving other papers, and prevent/safely tolerate overlapping concurrent sweeps.
3. **Citation Metadata Fingerprint, Verified Zero-Reembed Copy & Compatibility Tests (`test_pipeline.py`):**
   - **Verified Large-Paper Metadata Copy Test:** Index multi-page paper cleanly, then re-ingest with identical normalized chunk text and modified `page`, `section`, `doi`, `external_id`, `source_url`, or `title` -> verify `$and` filter (`owner_id`, `paper_uuid`, `generation_id`), `include=["embeddings", "documents", "metadatas"]` pagination, out-of-order `chunk_index` sorting of zipped tuples, 1-to-1 `vector_record_id` mapping, and `EmbeddingProvider.embed()` call count `== 0`.
   - **Per-Fault Metadata Copy Abort & Re-Embed Fallback Matrix:** Verify clean abort + full `EmbeddingProvider.embed()` fallback for each injected fault independently: (a) missing chunk (`len < expected`), (b) duplicate/non-int `chunk_index`, (c) altered `document` failing `sha256(normalize(doc)) == content_hash`, (d) mismatched `chunk_id` or `metadata_fingerprint`, (e) actual `len(embedding) != embedding_dimension`, and (f) incompatible `embedding_model`.
   - **Chroma `1.5.9` 4-Key Compatibility Tests (`8C.3A`):** Validate all four keys (`hnsw:space`, `rg:embedding_model`, `rg:embedding_dimension`, `rg:schema_version`) on populated collections: (a) populated collection matching model, dimension, and `"cosine"` space but with a **missing or outdated `rg:schema_version`** raises `PipelineError`; (b) populated legacy collection lacking compatibility keys rejects with `PipelineError` (no `peek(1)` bypass); (c) mismatched model, dimension, or distance metric raises `PipelineError`.
4. **Neo4j Edition DDL & Cross-Store Consistency Tests (`test_pipeline.py`, `test_api.py`, `test_paper_identity.py`):**
   - **Composite Uniqueness Community vs Enterprise Test (`8C.3B`):** Verify `rg_paper_owner_uuid_unique` (`REQUIRE (p.owner_id, p.paper_uuid) IS UNIQUE`) executes on Community Edition without being skipped by `dbms.components()`, while `IS NODE KEY` / `IS NOT NULL` constraints gate strictly on Enterprise/AuraDB.
   - **Strict Graph-Only Consistency Matrix (`8C.3D`, `test_pipeline.py`, `test_api.py`):** Test `_query_graph`, `get_graph_for_paper`, `get_graph`, and `get_graph_search` across all four pointer states: (a) missing `vector_generation_id` (`None`, even with `graph_generation_id` set) -> empty/`graph_consistent=False`; (b) missing `source_vector_generation_id` (`None`) -> empty/`graph_consistent=False`; (c) mismatched `source_vector_generation_id != vector_generation_id` (`V1` vs `V2`) -> empty/`graph_consistent=False`; (d) all three present and matching (`vector_generation_id is not None`, `source_vector_generation_id is not None`, `source_vector_generation_id == vector_generation_id`) -> served cleanly (`graph_consistent=True`).
   - **Vector/Graph Hybrid Mismatch Test:** `V2` published + Neo4j fails leaving `G1` (`source_vector_generation_id=V1`) -> hybrid RAG serves `V2` vector-only with `0` stale `G1` facts, standalone graph endpoints report `graph_consistent=False`, retry heals `G2` (`source_vector_generation_id=V2`).
   - **Empty-Evidence Cleanup & Changed Fact Output Tests:** Two-statement cleanup removes obsolete `:Chunk` nodes even when `Evidence == 0` while preserving `:Paper` and shared `:Entity`; altered LLM output with same `extraction_version` changes `graph_content_fingerprint` and `graph_generation_seq`.
   - **Optional `external_id`, Two-User Same-DOI & Workspace RLS E2E Tests:** `external_id=None`/omitted for private uploads, 2-user isolation, `404`/`503` fail-closed responses, live `eeipjpnxbqjbgmqlxpxp` verification gate.

---

## 12. Exact Source Files and Functions Audited

| File | Verified Symbols & Lines | Target Phase Role |
|---|---|---|
| [`backend/pipeline.py`](../backend/pipeline.py) | `CHUNK_*`/`ALLOWED_*` (`50–56`), `_root` (`138–140`), `_ensure_status_schema` (`149–157`), `_require_owner_id`/`_require_paper_id` (`197–206`), `_is_row_active` (`233–243`), `_save_status_for_job` (`246–288`), `_renew_lease` (`291–303`), `release_failed_claim`–`claim_ingestion_status` (`306–643`), `_consolidate_owner_status_candidates` (`457–550`), `_chunks` (`948–968`), `EmbeddingProvider` (`971–1005`), `_chroma_collection` (`1007–1029`), `_neo4j_driver` (`1032–1044`), `_extract_graph` (`1047–1106`), `_write_graph` (`1114–1202`), `_index_chunks` (`1205–1234`), `ingest_paper` (`1247–1404`), `_query_chunks` (`1418–1462`), `_query_graph` (`1465–1503`), `query_research` (`1506–1545`), `get_paper_chunks` (`1548–1565`), `get_graph_for_paper` (`1568–1603`), `get_graph` (`1606–1635`), `get_graph_search` (`1638–1660`), `health_status` (`1663–1693`) | Monotonic `*_seq` counters, permanent 3-check expired-lease fencing (`_save_status_for_job`, `_renew_lease`, `_is_row_active`), `{generation_id, seq, job_id}` pending ownership & non-adoption fencing (`8C.3A`/`8C.3B`), `vector_metadata_fingerprint` + verified zero-reembed CoW, 4-key Chroma schema compatibility checks, Neo4j 4-node generation schema & two-statement reclaim, `list_reconciliation_targets`, `reconcile_vector_generations` (`8C.3A`), `reconcile_graph_generations` (`8C.3B`), `health_status` reconciler telemetry (`8C.3C`), strict 3-condition graph-only retrieval gating (`8C.3D`) |
| `backend/reconciler.py` *(planned new module in `8C.3C`)* | Planned: `ReconciliationRunner`, `run_reconciliation_sweep`, CLI entrypoint (`python -m backend.reconciler`) | Independent scheduled per-store orphan reconciliation, `paper_statuses` enumeration, single-flight overlap control & visible error reporting (`8C.3C`) |
| [`backend/main.py`](../backend/main.py) | `_prepare_owned_worker_metadata` (`221–247`), `get_authenticated_caller`/`get_current_user` (`287–296`), `ingest` (`532–621`), retrieval routes (`633–738`) | FastAPI `lifespan` `ReconciliationRunner` startup/shutdown (`8C.3C`), upgrade retrieval endpoints to `get_authenticated_caller`, enforce Supabase paper/workspace auth & optional `external_id` (`8C.3C`/`8C.3D`) |
| [`backend/paper_identity.py`](../backend/paper_identity.py) | `get_owned_paper` (`387–461`), `lookup_paper_ids_by_identifiers` (`464–545`), `stored_paper_to_metadata_dict` (`784–832`) | Read-only RLS workspace helpers (`get_owned_workspace`, `list_workspace_paper_uuids`) (`8C.3D`) |
| [`backend/auth.py`](../backend/auth.py), [`backend/identifiers.py`](../backend/identifiers.py), [`supabase/migrations/`](../supabase/migrations/20261125171558_unified_research_data_model.sql) | `AuthenticatedCaller`, normalizers, `workspaces`, `workspace_papers`, `papers`, `paper_identifiers`, RLS | Unchanged authoritative identity & RLS primitives |
| `backend/tests/test_reconciler.py` *(planned new test module in `8C.3C`)* | Planned: scheduler, enumeration, restart, visible-failure & overlap tests | Verify independent `ReconciliationRunner` & CLI behavior (`8C.3C`, `8C.3E`) |

---

## 13. Implementation Subphases (`8C.3A` – `8C.3E`)

| Subphase | Files Expected to Change | Dependencies | Scope & Completion Criteria |
|---|---|---|---|
| **8C.3A — ChromaDB Canonical, Monotonic & Metadata-Safe Storage + Tests** | [`backend/pipeline.py`](../backend/pipeline.py), [`backend/tests/test_pipeline.py`](../backend/tests/test_pipeline.py) | None (`chromadb 1.5.9` validated) | `chunk_id`, `vector_text_fingerprint`, `vector_metadata_fingerprint`, `vector_generation_seq`, `vgen_{seq:06d}_{uuid4_hex16}`, permanent 3-check expired-lease fencing (`_save_status_for_job`/`_renew_lease`), pending `{generation_id, seq, job_id}` ownership & non-adoption fencing, `vector_record_id`, `$and` + `include` paginated metadata copy + per-fault fallback re-embed, 4-key Chroma schema compatibility (`hnsw:space`, `rg:embedding_model`, `rg:embedding_dimension`, `rg:schema_version`) + schema-version mismatch test, optional `external_id`, ABA + permanent expired-lease matrix + abandoned `A1`/active `B1` + pre-delete takeover & delayed Chroma write + reconciliation tests pass. |
| **8C.3B — Neo4j Canonical, Monotonic & Causal Schema + Tests** | [`backend/pipeline.py`](../backend/pipeline.py), [`backend/tests/test_pipeline.py`](../backend/tests/test_pipeline.py) | `8C.3A` | Explicit `canonical_payload` dict `graph_content_fingerprint`, `graph_generation_seq`, `ggen_{seq:06d}_{uuid4_hex16}`, `source_vector_generation_id`, Community+Enterprise composite `IS UNIQUE` (Enterprise probe strictly for `IS NODE KEY`/`IS NOT NULL`), two-statement cleanup (`0`-Evidence tested), Neo4j pending ownership (`A1` vs `B1`), pre-delete takeover & delayed Bolt write reconciliation tests pass. |
| **8C.3C — Ingestion Integration & Mandatory Reconciler** | [`backend/pipeline.py`](../backend/pipeline.py), `backend/reconciler.py` *(new)*, [`backend/main.py`](../backend/main.py), [`backend/tests/test_pipeline.py`](../backend/tests/test_pipeline.py), [`backend/tests/test_api.py`](../backend/tests/test_api.py), `backend/tests/test_reconciler.py` *(new)* | `8C.3A` + `8C.3B` | Full `ingest_paper(owner_id, paper_uuid, ...)` monotonic counter consolidation, fenced publish, grace-confirmed reclaim, vector-ok/graph-fail recovery, optional `external_id`, `ReconciliationRunner` in FastAPI `lifespan` + `python -m backend.reconciler`, `health_status()` reconciler telemetry, restart/visible-error/overlap tests pass. |
| **8C.3D — Owner- & Workspace-Scoped Retrieval** | [`backend/paper_identity.py`](../backend/paper_identity.py), [`backend/main.py`](../backend/main.py), [`backend/pipeline.py`](../backend/pipeline.py), `test_api.py`, `test_paper_identity.py`, `test_pipeline.py` | `8C.3C` | `get_authenticated_caller` on routes `633–728`, RLS `workspaces`/`workspace_papers`, strict 3-condition graph-only gate (`vector_generation_id is not None` AND `source_vector_generation_id is not None` AND `source_vector_generation_id == vector_generation_id` tested across all 4 matrix states), `404`/`503` fail-closed guards. |
| **8C.3E — End-to-End Hybrid RAG Verification** | `backend/tests/test_api.py`, `test_pipeline.py`, `test_paper_identity.py`, `backend/tests/test_reconciler.py` *(new in `8C.3C`)* | `8C.3A`–`8C.3D` | 2-user same-DOI E2E, workspace RAG, ABA + scheduler-driven (non-ingestion) late-write orphan reconciliation, mismatch degradation, live `eeipjpnxbqjbgmqlxpxp` gate, frontend build/lint clean. |

---

## 14. Deployment Assumptions, Risks & Downstream Design Choices

### Deployment & Operational Assumptions
- ChromaDB uses `PersistentClient` locally or `CloudClient` / `HttpClient` remotely (`CHROMA_COLLECTION`, `CHROMA_API_KEY`, `CHROMA_TENANT`, `CHROMA_DATABASE`, `CHROMA_HOST`, `CHROMA_PORT`, `CHROMA_SSL`). Incompatible distance metric, embedding model/dimension, or missing/mismatched `rg:schema_version` on populated collections raises `PipelineError` cleanly and requires a new versioned `CHROMA_COLLECTION` or controlled rebuild.
- Neo4j (`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`) is not assumed installed locally; initialization runs composite `IS UNIQUE` constraints across all Neo4j `5.x+` editions (Community & Enterprise) and probes `dbms.components()` strictly before applying optional Enterprise-only `IS NODE KEY` / `IS NOT NULL` constraints.
- Multi-worker lease & sequence monotonicity requires sharing one persistent `RESEARCHGRAPH_DATA_DIR/status.sqlite3` file across all backend workers and reconciler processes. Clean-slate resets of `status.sqlite3` must always co-occur with clearing corresponding remote Chroma/Neo4j stores so sequence counters never reset beneath live remote generations. Production Supabase (`uhwsbovuzmwvbgrynfiy`) in `.env` must never be targeted by dev/test runs.

### Risk Register & Remaining Downstream Decisions

| Severity | Risk / Pending Choice | Mitigation / Scope |
|---|---|---|
| **Critical** | **Resetting `status.sqlite3` independently of ChromaDB/Neo4j resets monotonic counters while legacy generations remain live.** | Treat SQLite sequence wipe as coupled strictly to synchronized vector/graph wipe; embedding `uuid4().hex[:16]` alongside `seq:06d` and reconciling remote unknown generations guards against accidental cross-reset residues. |
| **Critical** | **Cross-owner or cross-generation leakage on retrieval.** | `get_authenticated_caller`, Supabase RLS resolution, published `generation_id` + causal `source_vector_generation_id == vector_generation_id` filters in DB queries and Python post-filters. |
| **High** | **Late HTTP/Bolt upserts resurrecting `A1` after initial cleanup completed or after retirement tracking cleared.** | Mandatory `ReconciliationRunner` (`backend/reconciler.py`, FastAPI `lifespan` + CLI) per store (`reconcile_vector_generations`, `reconcile_graph_generations`) protecting published, triple-checked matching-`job_id` active pending leases (`{generation_id, seq, job_id}`), and `seq > snapshot_seq` while reclaiming unprotected `seq <= snapshot_seq` after SQLite `BEGIN IMMEDIATE` re-check; visible `health_status()` errors + overlap lock. |
| **High** | **Workspace-wide `get_graph(owner_id)` resolving consistent `(graph_generation_id, source_vector_generation_id)` per paper without explicit `paper_ids`.** | Read owner's SQLite `paper_statuses` generation pointers (`_readonly_status_conn`) to bind consistent per-paper generations in Cypher (`8C.3B`/`8C.3D`). |
| **Medium** | **Paper-as-Subject representation (`(Evidence)-[:SUBJECT]->(:Paper)` vs Paper `:Entity`) & `workspace_id` API surface.** | Downstream choices resolved before `8C.3B` (`SUBJECT` union vs `:Paper:Entity`) and `8C.3D` (`workspace_id` param vs nested routes); neither blocks `8C.3A`. |

---

## 15. Acceptance Criteria & Recommendation

Full Phase 8C.3 completion requires:
- [ ] **Durable Monotonic Sequences, Permanent Expired-Lease Fencing, Takeover Non-Adoption & ABA Immunity:** Per-`(owner_id, paper_uuid)` `vector_generation_seq` and `graph_generation_seq` allocated under `BEGIN IMMEDIATE` + `expected_job_id`, preserved across retries/lease reclaims/consolidation without decrement; every heartbeat/lease-renewal verifies `job_id`, non-expiration, and active ownership in SQLite (expired leases permanently terminal even prior to replacement claim); pending `{generation_id, seq, job_id}` non-adoption enforced on lease takeover; permanent expired-lease matrix and 7-step ABA race tests pass.
- [ ] **Mandatory Operational Orphan Reconciliation, Pre-Delete Guards & Strict Graph Consistency:** `ReconciliationRunner` (`backend/reconciler.py`, FastAPI `lifespan`, CLI) runs independently of ingestion across `paper_statuses` with restart survival, visible `health_status()` error telemetry, and overlap safety; protects published, triple-checked active pending (`active_pending`, `job_id`, `_is_row_active()`), and `seq > snapshot_seq` while reclaiming `seq <= snapshot_seq` abandoned/resurrected generations; pre-delete SQLite takeover & delayed-write tests pass for Chroma (`8C.3A`) and Neo4j (`8C.3B`); strict 3-condition graph-only retrieval gate (`vector_generation_id is not None`, `source_vector_generation_id is not None`, `source_vector_generation_id == vector_generation_id`) enforced & tested across all 4 matrix states.
- [ ] **Citation Metadata Fingerprint, Verified Zero-Reembed Copy & 4-Key Compatibility:** `vector_metadata_fingerprint` detects citation changes and queries `$and` (`owner_id`, `paper_uuid`, `generation_id`) + `include=["embeddings","documents","metadatas"]` paginated chunks sorted by `chunk_index` verifying `sha256(normalize(doc))`, `len(embedding)`, `chunk_id`, `metadata_fingerprint`, & 1-to-1 `vector_record_id` (`0` embed calls) with fallback re-embed on every fault mode; populated Chroma collections validate all 4 keys (`hnsw:space`, `rg:embedding_model`, `rg:embedding_dimension`, `rg:schema_version`) raising `PipelineError` on any missing/mismatched key (schema-version test passes); Neo4j composite `IS UNIQUE` applies on Community & Enterprise alike and two-statement cleanup passes `0`-Evidence test.
- [ ] **Preserved Architecture & Verification Gate:** Unchanged SQLite DDL, optional `external_id`, RLS workspaces, JWT-free workers, Phase 8C.2 identity intact, all targeted + regression + reconciler + E2E tests and live non-production Supabase gate pass cleanly with zero production mutations.

**Recommendation: `READY FOR PHASE 8C.3A`** — All Review Revision 6 safety invariants (monotonic generation counters, permanent terminal expired-lease fencing, pending-generation job ownership & non-adoption fencing, publication impossibility under deletion, operational reconciler scheduling, pre-delete concurrency verification, hardened metadata-only copy checks, 4-key Chroma `1.5.9` schema/model/dimension/metric compatibility, accurate Neo4j edition constraints, and strict 3-condition vector/graph consistency) are complete and verified for immediate **8C.3A** implementation once authorized.
