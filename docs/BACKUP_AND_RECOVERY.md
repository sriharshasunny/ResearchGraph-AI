# ResearchGraph AI — Backup & Cross-Store Recovery Runbook

## 1. Recovery Objectives & Source-of-Truth Classification

- **Must Be Backed Up (Authoritative User Data):**
  1. **Supabase PostgreSQL:** Workspaces, folders, `papers`, `workspace_papers`, `paper_identifiers`, `paper_assets`, `workspace_milestones`, chat sessions/messages, `research_workflow_deliverables`, RLS policies, and Auth users.
  2. **Supabase Private Storage (`research-papers` bucket):** User-uploaded private PDFs (`<owner_id>/<paper_id>/<object_uuid>.pdf`).
- **Derived / Reconstructible From Authoritative Sources:**
  - **ChromaDB collections** & **Neo4j Knowledge Graph:** Can be rebuilt for each paper by re-running ingestion (`POST /api/papers/ingest` or `POST /api/workspaces/{ws}/papers/{id}/retry`) against stored open-access URLs or backed-up private PDFs. Backing up Chroma/Neo4j avoids expensive re-embedding and preserves immediate retrieval availability.
  - **SQLite Ingestion Ledger (`RESEARCHGRAPH_DATA_DIR`):** Tracks active leases and monotonically increasing `vector_generation` / `graph_generation` counters.

### Target Operational Assumptions (When Managed Backups Are Enabled)
- **PostgreSQL RPO / RTO:** Depends on Supabase plan Point-in-Time Recovery (PITR) or daily snapshots (e.g., RPO ≤ 24h on daily backups, RTO 30–60 min).
- **Private Storage RPO / RTO:** Object replication / snapshot schedule matching PostgreSQL point-in-time window so `paper_assets.storage_path` stays synchronized.

## 2. Correct Cross-Store Restoration Order

Restore in dependency order to prevent orphaned pointers or inconsistent generations:

1. **Quiesce Workers:** Stop backend API writes (`uvicorn`) and background `ReconciliationRunner`.
2. **Restore Supabase PostgreSQL:** Restore database snapshot / apply all 6 migrations cleanly and run `supabase/verification/*.sql`.
3. **Restore Supabase Private Storage:** Restore `research-papers` objects matching `paper_assets.storage_path` before resuming ingestion.
4. **Restore SQLite Ledger (if backed up) or Prepare Clean Counter State:**
   - If ChromaDB and Neo4j snapshots are restored from the *same* consistency window as SQLite, verify `vector_generation_id` and `graph_generation_id` match remote generations.
   - If SQLite is lost while Postgres/Storage survive, reset stale vector/graph collections or re-ingest affected papers cleanly so generation counters allocate monotonically without resurrecting stale vectors.
5. **Restore ChromaDB & Neo4j (Optional Snapshot Restore):** Ensure Chroma collection metadata matches all 4 compatibility keys (`hnsw:space`, `rg:embedding_model`, `rg:embedding_dimension`, `rg:schema_version`).
6. **Re-run Reconciliation & Readiness Probe:**
   - Run `python -m backend.reconciler --once` to fence and reclaim any interrupted pre-crash generations.
   - Verify `GET /api/health/ready` returns `200 ready`.
7. **Resume API Traffic:** Start `uvicorn main:app` and monitor `X-Request-ID` logs.

## 3. Verified Failure & Recovery Matrix

| Failure Mode | Application State | Retryable? | Partial Result Exposed? | Recovery Path |
|---|---|---|---|---|
| **Supabase unavailable** | Fail closed `503` on auth/workspace/paper ops | Yes | No cross-user leakage | Restore Supabase connectivity; retry request |
| **Storage unavailable** | Upload fails `503`; no `paper_assets` row written | Yes | None | Retry upload safely (SHA-256 idempotency preserved) |
| **DB fails after Storage upload** | Newly uploaded Storage object rolled back | Yes | Pre-existing assets preserved | Retry upload cleanly |
| **ChromaDB unavailable** | Ingestion fails safely; `/api/rag/query` `503`; `/api/health/ready` `503` | Yes | Old published generation stays isolated | Reconnect Chroma; retry paper ingestion |
| **Neo4j unavailable** | Graph returns partial/degraded; vector-only RAG remains functional | Yes | Vector-only RAG without fabricated graph facts | Restore Neo4j; re-run ingestion or reconciliation |
| **Embedding API 429 / timeout** | `EmbeddingProvider` retries w/ backoff; else fails cleanly | Yes | Previous published vectors preserved | Automatic retry up to `RAG_AI_MAX_RETRIES`, then safe job retry |
| **LLM API 429 / timeout** | RAG / Workflow degrades (`partial`) with retrieval evidence or `503` | Yes | Only retrieved/cited passages shown; zero fabricated answers | Retry query/workflow |
| **Malformed / encrypted / bomb PDF** | Rejected `400`/`413`/`422` (`MAX_PDF_BYTES`, `MAX_PDF_PAGES`, `%PDF-`) | No (fix input) | No Storage/DB/vector write | Upload valid selectable-text PDF |
| **Backend crash mid-ingestion** | Stale lease expires; replacement worker allocates higher generation | Yes | Only prior committed generation served | `ReconciliationRunner` sweeps orphan writes |
