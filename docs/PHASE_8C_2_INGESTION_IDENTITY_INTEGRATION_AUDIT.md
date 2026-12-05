# Phase 8C.2 — Transactional Identity Integration into Paper Ingestion: Architecture Audit & Revised Implementation Plan

**Mode:** Audit & Revised Implementation Plan Only (Zero Application Code, Migration, SQLite, or Frontend Changes)  
**Repository:** `sriharshasunny/ResearchGraph-AI`  
**Branch:** `feature/unified-workspace-rag-kg`  
**Audited HEAD:** `b0bf8894b56bbfefe2f954597206a8d95027300f` (`feat(identity): integrate authenticated paper identity lookups`)  
**Completed Prerequisites:** Phase 8A, Phase 8B, Subphase 8C.1  

---

## Approved Architectural Decisions (Locked for Phase 8C.2 Implementation)

1. **No `POST /api/papers/resolve` endpoint in Phase 8C.2:** Deferred to a later phase; resolution occurs synchronously within existing ingestion flows.
2. **Allowlisted bibliographic metadata in `PaperMetadataInput.metadata` JSONB:** Store strictly `authors`, `topics`, `doi`, `ids`, and `external_id` (plus `arxiv_versions` managed automatically by `public.resolve_or_create_paper`).
3. **Zero SQLite DDL changes:** Keep `paper_statuses(owner_id, paper_id, data, updated_at)` with `PRIMARY KEY(owner_id, paper_id)` unchanged.
4. **Synchronous identity resolution:** Execute identity validation, lookup, and transactional `resolve_or_create_paper()` synchronously inside `POST /api/papers/ingest`.
5. **In-memory task handoff:** Pass `(owner_id, paper_uuid, pre_fetched_provider_metadata, job_id)` directly into background `ingest_paper()`.
6. **Zero JWTs in background tasks:** Never pass caller JWTs / `access_token` into `BackgroundTasks`, SQLite, or logs.
7. **Unchanged vector & graph stores:** Keep ChromaDB chunk IDs/metadata and Neo4j `:Paper` node keys/relationships on external identifiers (`metadata["id"]`) throughout Phase 8C.2 (reserved for Phase 8C.3).

---

## 1. Actual Files and Functions Inspected

| File | Inspected Symbols / Lines | Verified Role |
|---|---|---|
| [`backend/main.py`](../backend/main.py) | `IngestRequest` (`149–158`), `_authenticate_credentials`, `get_authenticated_caller`, `get_current_user` (`98–138`), `paper_details_by_id` (`195–206`), `paper_status_by_id` (`209–218`), `ingest` (`233–248`), `paper_status` (`250–259`), `paper_details` (`334–345`) | FastAPI entrypoints, JWT dependency adapter, `BackgroundTasks` submission |
| [`backend/auth.py`](../backend/auth.py) | `AuthenticatedCaller`, `verify_access_token` | Verified user UUID + redacted Bearer token container |
| [`backend/paper_identity.py`](../backend/paper_identity.py) | `PaperMetadataInput`, `PaperResolutionResult`, `StoredPaperRecord`, `PaperLookupResult`, `_supabase_rpc_config`, `resolve_or_create_paper` (`318–381`), `get_owned_paper` (`384–458`), `lookup_paper_ids_by_identifiers` (`461–542`) | Stage 8B RPC writer + Stage 8C.1 read-only PostgREST lookups |
| [`backend/identifiers.py`](../backend/identifiers.py) | `parse_external_identifier`, `normalize_identifier`, `normalize_uuid`, `extract_identifiers_from_openalex`, `extract_identifiers_from_arxiv`, `extract_metadata_identifiers`, `serialize_identifier_records` | Pure canonical normalization, UUID detection, alias serialization |
| [`backend/pipeline.py`](../backend/pipeline.py) | `_status_db`, `_status_conn`, `_save_status`, `get_ingestion_status` (`68–129`), `_normalize_openalex` (`192–214`), `_arxiv_metadata` (`232–263`), `get_paper_metadata` (`266–277`), `_chunks` (`383–403`), `_extract_graph`, `_write_graph` (`580–618`), `_index_chunks` (`621–643`), `ingest_paper` (`646–726`), `start_ingestion` (`729–743`) | External metadata retrieval, SQLite persistence, PDF/vector/graph ingestion |
| [`supabase/migrations/20261125171558_unified_research_data_model.sql`](../supabase/migrations/20261125171558_unified_research_data_model.sql) | `public.papers`, `public.paper_identifiers`, `public.paper_ingestion_status`, RLS policies (`189–274`) | PostgreSQL ownership schema and RLS policies |
| [`supabase/migrations/20261126000001_resolve_or_create_paper_rpc.sql`](../supabase/migrations/20261126000001_resolve_or_create_paper_rpc.sql) | `public.resolve_or_create_paper(p_identifiers jsonb, p_paper jsonb)` (`1–394`) | `SECURITY INVOKER` transactional RPC (`auth.uid()`, advisory locks, `23505` recovery, `P0409` conflict, `arxiv_versions` merge) |
| [`backend/tests/test_api.py`](../backend/tests/test_api.py) | `PRIVATE_ENDPOINTS`, `signed_in_user` fixture (`30–35`), `test_authenticated_access_reaches_all_private_handlers_and_placeholders` (`96–125`), `test_background_ingestion_uses_verified_user_id_and_ignores_spoofing` (`183–206`) | API authentication & ingestion mock contracts |
| [`src/services/api.ts`](../src/services/api.ts) | `IngestionStatus` (`35–46`), `ingestPaper` (`106–108`), `getPaperIngestionStatus` (`110`), `getPaperDetails` (`112–129`) | Frontend API request & DTO contract |
| [`src/features/search/SearchPage.tsx`](../src/features/search/SearchPage.tsx) | `startIngestion` (`51–62`), polling `useEffect` (`64–79`) | Live polling (`current.canonical_paper_id \|\| id`) |

---

## 2. Existing Ingestion Architecture (Verified Behavior)

Currently, **neither `backend/main.py` nor `backend/pipeline.py` calls `resolve_or_create_paper()`, `get_owned_paper()`, or `lookup_paper_ids_by_identifiers()`**. All ingestion status rows, ChromaDB chunks, and Neo4j `:Paper` nodes key on external provider strings (`https://openalex.org/W...` or `arxiv:...`).

### Current Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant UI as SearchPage.tsx
    participant API as FastAPI main.py
    participant Auth as auth.py (get_current_user)
    participant Pipe as pipeline.py
    participant Ext as OpenAlex / arXiv API
    participant SQLite as status.sqlite3 (paper_statuses)
    participant Stores as ChromaDB & Neo4j

    UI->>API: POST /api/papers/ingest {paper_id: external_id} + Bearer JWT
    API->>Auth: Depends(get_current_user) -> user_id (JWT discarded)
    API->>Pipe: start_ingestion(user_id, request.paper_id)
    Pipe->>Ext: get_paper_metadata(request.paper_id)
    Ext-->>Pipe: normalized external metadata (id = external URL/arxiv)
    Pipe->>SQLite: get_ingestion_status(user_id, canonical_external_id)
    Pipe->>SQLite: _save_status(user_id, canonical_external_id, status="metadata_available", stage="queued")
    SQLite-->>API: status JSON (paper_id = canonical_external_id)
    alt record.get("stage") == "queued"
        API->>Pipe: BackgroundTasks.add_task(ingest_paper, user_id, request.paper_id)
    end
    API-->>UI: 202 Accepted {paper_id: canonical_external_id, stage: "queued"}

    loop Every 3s while active
        UI->>API: GET /api/paper-status?paper_id={canonical_paper_id || id}
        API->>SQLite: get_ingestion_status(user_id, cleaned_paper_id)
        SQLite-->>UI: status JSON or "discovered"
    end

    Note over Pipe: Background worker starts
    Pipe->>SQLite: _save_status(user_id, request.paper_id, "metadata_available")
    Pipe->>Ext: get_paper_metadata(request.paper_id) (re-fetches provider!)
    Pipe->>SQLite: _save_status(user_id, canonical_external_id, downloading -> extracting -> indexing -> ready/failed)
    Pipe->>Stores: Write vectors & graph keyed by metadata["id"] = canonical_external_id
```

---

## 3. Current SQLite Schema and Status Lifecycle

Inspected [`backend/pipeline.py`](../backend/pipeline.py#L68-L129):

- **Database file:** `<RESEARCHGRAPH_DATA_DIR>/status.sqlite3` (default `./data/researchgraph/status.sqlite3`).
- **Active table (`_status_conn()`):**
  ```sql
  CREATE TABLE IF NOT EXISTS paper_statuses (
      owner_id TEXT NOT NULL,
      paper_id TEXT NOT NULL,
      data TEXT NOT NULL,
      updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY(owner_id, paper_id)
  )
  ```
- **Legacy ownerless table isolation:** An older `papers(paper_id TEXT PRIMARY KEY, data TEXT)` table may exist on disk from pre-Phase-5 runs. `paper_statuses` never reads, promotes, adopts, or deletes rows from that table (`test_status_record_is_scoped_by_owner_and_ignores_legacy_table`).
- **Current JSON payload inside `paper_statuses.data`:** `paper_id`, `status`, `stage`, `paper`, `chunk_count`, `entity_count`, `relationship_count`, `vector_ready`, `graph_ready`, `error`, `retryable`, `message`, `canonical_paper_id`, `updated_at`.
- **Current state transitions:** `discovered` (absent) -> `metadata_available` (`queued`) -> `downloading` (`download`) -> `extracting` (`extract`) -> `indexing` (`embeddings` -> `knowledge_graph` with `vector_ready=True`) -> `ready` | `abstract_only` | `failed`.

---

## 4. Identified Identity and Ownership Gaps

1. **No Supabase identity binding:** Ingestion, status lookup, and metadata lookup never invoke `resolve_or_create_paper()`, `get_owned_paper()`, or `lookup_paper_ids_by_identifiers()`. Aliases for the same paper (`W2626778328`, DOI, arXiv) stay unlinked.
2. **Caller token dropped at route layer:** Ingestion, status, and detail endpoints use `Depends(get_current_user)` returning only `str` rather than `Depends(get_authenticated_caller)`.
3. **UUID inputs return `404`:** Sending an internal UUID to `POST /api/papers/ingest`, `GET /api/paper`, or `GET /api/papers/{id}` hits `get_paper_metadata()`, fails external validation, and raises `PaperNotFound`.
4. **Unsafe duplicate-job check & unlocked read-then-write:** `start_ingestion()` checks and writes across separate SQLite transactions without `BEGIN IMMEDIATE`, has no durable worker lease (`job_id`/`attempt`/`heartbeat_at`/`lease_expires_at`), and `main.py:241` triggers `add_task` on `record.get("stage") == "queued"`, queueing duplicate background jobs if a second request arrives before background processing advances `stage`.
5. **Split SQLite rows & redundant fetch:** `ingest_paper()` re-fetches provider metadata asynchronously using raw `request.paper_id` and writes status updates under both raw input ID and `canonical` metadata ID.
6. **RPC payload mismatch risk:** `_normalize_openalex()`/`_arxiv_metadata()` emit `"OpenAlex"`/`"arXiv"` and nullable years, whereas `public.resolve_or_create_paper` enforces lowercase `source_provider` (`'openalex' | 'arxiv' | 'crossref' | 'manual_upload' | 'other'`), `publication_year` `1000..3000`, and stores `authors`/`topics`/`doi`/`ids` in JSONB `metadata` rather than SQL columns.
7. **Test fixture compatibility:** `signed_in_user` in `test_api.py:31–34` currently overrides only `main.get_current_user` (without `get_authenticated_caller`) and omits Bearer headers.

---

## 5. Proposed Revised Phase 8C.2 Architecture

### 5.1 Four External/Internal Identifier Resolution Branches

Every authenticated ingestion (`POST /api/papers/ingest`) or detail/status request classifies `cleaned_id` first via `parse_external_identifier(cleaned_id)`:

| Branch | Condition | Ingestion (`POST /api/papers/ingest`) Behavior |
|---|---|---|
| **A. Known PMID / PMCID / other alias already registered to caller** | `parse_external_identifier()` -> `kind == "external"` with `identifier_type in {"pmid", "pmcid", "other"}` (and `lookup_paper_ids_by_identifiers(caller, [ident])` hits!) | Resolve `paper_uuid` via `lookup_paper_ids_by_identifiers(caller, [ident])`; load `stored = get_owned_paper(caller, paper_uuid)` and `aliases = get_identifiers_for_paper(caller, paper_uuid)`. Only if provider metadata refresh is genuinely needed (e.g., no cached/stored metadata or retry missing URL), select a supported stored alias (`openalex` > `arxiv` > `doi`) to refresh via `get_paper_metadata(alias)` — otherwise use `stored` directly. Proceed to claim SQLite lease on `(caller.user_id, str(paper_uuid))`. |
| **B. New (or supported) DOI / OpenAlex / arXiv identifier** | `parse_external_identifier()` -> `kind == "external"` with `identifier_type in {"doi", "openalex", "arxiv"}` | 1. Fetch provider metadata via `get_paper_metadata(cleaned_external_id)` (never UUID).<br>2. Extract & validate all aliases (`extract_paper_identifiers(metadata)`) and map normalized provider fields + allowlisted bibliographic JSONB (`authors`, `topics`, `doi`, `ids`, `external_id`) into `PaperMetadataInput`.<br>3. Execute `resolve_or_create_paper(access_token=caller.access_token, identifiers=..., paper=...)` synchronously.<br>4. Atomically claim durable SQLite lease (with deterministic legacy promotion) on `(caller.user_id, str(paper_uuid))`. |
| **C. Unknown or unsupported external identifier** | Invalid/ambiguous syntax (`InvalidIdentifierError`) OR unregistered `pmid`/`pmcid`/`other` OR OpenAlex/arXiv returns not found | Reject safely (`422 Unprocessable Entity` on invalid/ambiguous identifier format, or `404 Not Found` for unknown/unregistered paper). **Create zero Postgres `papers`/`paper_identifiers` rows and zero SQLite `paper_statuses` rows.** |
| **D. Internal UUID** | `parse_external_identifier()` -> `kind == "internal_uuid"` | Call `get_owned_paper(caller, uuid_value)` (+ `get_identifiers_for_paper(caller, uuid_value)`). **Never send an internal UUID to OpenAlex or arXiv.** If absent or owned by another user -> return `404` (`PaperNotFound`). If owned -> reconstruct or refresh metadata using stored external aliases if needed, atomically claim durable SQLite lease on `(caller.user_id, str(uuid_value))`, and schedule `ingest_paper` if `should_enqueue` is True. |

*(Security boundary check: For Branch B where `cleaned_id` might be an unsupported URL or synthetic test fixture, `parse_external_identifier()` ensures malformed values fail fast without unsafe outbound calls, and valid external IDs always stay separated from internal UUIDs.)*

### 5.2 Revised Target Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant UI as Client / SearchPage.tsx
    participant API as FastAPI main.py
    participant Auth as get_authenticated_caller
    participant ID as identifiers.py (parse_external_identifier)
    participant Supa as Supabase RPC / PostgREST (RLS)
    participant Ext as OpenAlex / arXiv API
    participant SQLite as status.sqlite3 (BEGIN IMMEDIATE Lease)
    participant BG as BackgroundTask ingest_paper
    participant Stores as ChromaDB & Neo4j (8C.2 External ID)

    UI->>API: POST /api/papers/ingest {paper_id} + Bearer JWT
    API->>Auth: Validate JWT -> AuthenticatedCaller(user_id, access_token)
    API->>ID: parse_external_identifier(request.paper_id)

    alt Branch D: Internal UUID
        API->>Supa: get_owned_paper(caller, uuid) + get_identifiers_for_paper(caller, uuid)
        alt Absent or foreign owner
            Supa-->>API: None -> 404 Not Found
        end
        opt Refresh needed
            API->>Ext: Fetch via stored OpenAlex/arXiv/DOI alias (NEVER UUID)
        end
    else Branch A: Known PMID / PMCID / other alias
        API->>Supa: lookup_paper_ids_by_identifiers(caller, [ident])
        alt Found for caller
            API->>Supa: get_owned_paper & get_identifiers_for_paper
            opt Refresh needed via supported alias
                API->>Ext: Fetch via stored OpenAlex/arXiv/DOI alias
            end
        else Not registered to caller (Branch C)
            Supa-->>API: None -> 404 Not Found (0 DB writes)
        end
    else Branch B: DOI / OpenAlex / arXiv (or Branch C if invalid/not found)
        API->>Ext: get_paper_metadata(cleaned_external_id)
        Ext-->>API: metadata + preserved ids/identifiers (or 404/422 -> 0 DB writes)
        API->>Supa: resolve_or_create_paper(access_token, aliases, allowlisted PaperMetadataInput)
        Supa-->>API: PaperResolutionResult(paper_id=paper_uuid)
    end

    Note over API,SQLite: BEGIN IMMEDIATE: Legacy promotion + Durable Lease Claim
    API->>SQLite: claim_ingestion(owner_id, paper_uuid, metadata, alias_keys, job_id, lease_ttl)
    SQLite-->>API: (status_record, should_enqueue)
    opt should_enqueue == True
        API->>BG: try add_task(ingest_paper, owner_id, paper_uuid, metadata, job_id)
        Note over API,SQLite: If add_task fails -> guarded release_claim(owner_id, paper_uuid, job_id)
    end
    API-->>UI: 202 {paper_id: paper_uuid, canonical_paper_id: paper_uuid, job_id?, ...}

    Note over BG: Zero JWT / Supabase calls inside BackgroundTask
    loop Stage transitions & embedding batches
        BG->>SQLite: BEGIN IMMEDIATE: assert data.job_id == job_id -> renew heartbeat_at & lease_expires_at
        BG->>Stores: Index chunks & graph using metadata["id"] (external_id until 8C.3)
    end
```

### 5.3 Durable Ingestion Lease & Concurrency Model (SQLite JSON)

Instead of relying on an in-memory set, durable coordination metadata lives inside `paper_statuses.data` JSON for `(owner_id, str(paper_uuid))` (zero DDL changes):

- **Lease fields in `data` JSON:**
  - `job_id: str` — fresh UUID generated for each newly queued attempt.
  - `attempt: int` — monotonic generation counter (`1, 2, 3...`), incremented every time a claim succeeds (initial enqueue, retry after `failed`, or recovery of an expired lease).
  - `heartbeat_at: str` — ISO-8601 UTC timestamp updated when claimed, at each stage transition (`downloading`, `extracting`, `indexing`), and periodically inside slow stages.
  - `lease_expires_at: str` — ISO-8601 UTC timestamp (`now + INGESTION_LEASE_SECONDS`, e.g., `180s`).
- **Claim rules inside a single `BEGIN IMMEDIATE` SQLite transaction:**
  1. Promote any matching owner-scoped pre-8C.2 legacy rows (Section 7).
  2. Inspect consolidated row for `(owner_id, str(paper_uuid))`:
     - If `status in {"ready", "abstract_only"}`: return `(row, should_enqueue=False)`.
     - If `status in {"metadata_available", "downloading", "extracting", "indexing"}` **and** `lease_expires_at` is present and `lease_expires_at > now_utc`: an active worker still holds a valid lease -> return `(row, should_enqueue=False)` (**prevents duplicate active jobs even when `stage == "queued"`!**).
     - Otherwise (no row exists, `status == "failed"`, or `status` is active with an **expired or missing `lease_expires_at`**): increment `attempt = previous_attempt + 1`, assign fresh `job_id`, set `heartbeat_at = now_utc`, set `lease_expires_at = now_utc + INGESTION_LEASE_SECONDS`, set `status="metadata_available"`, `stage="queued"`, `error=None`, preserve existing `vector_ready`/`graph_ready` booleans, persist row, and commit `BEGIN IMMEDIATE` returning `(row, should_enqueue=True)`.
- **Lease-guarded worker writes (`_save_status_for_job`):**
  - Every SQLite write inside `ingest_paper()` executes under `BEGIN IMMEDIATE` and asserts `current.get("job_id") == expected_job_id`!
  - **Stale/replaced worker protection:** If `current.get("job_id") != expected_job_id` (because another worker recovered an expired lease and bumped `attempt`), raise `LeaseLostError` / abort cleanly **without overwriting the newer worker's status or terminal outcome**.
  - **Heartbeats:** Renew `heartbeat_at` and extend `lease_expires_at = now_utc + INGESTION_LEASE_SECONDS` at every stage update and during slow loops (e.g. `_index_chunks` batch callback every 64 chunks, before/after `_download_pdf`, `_extract_graph`, `_write_graph`) so legitimate long-running work is never marked stale.
- **Scheduling failure after claim:**
  - Wrap `background_tasks.add_task(...)` in `try ... except Exception:`: if scheduling fails after the claim transaction committed, execute a guarded `BEGIN IMMEDIATE` cleanup matching `expected_job_id` transitioning the claim to `status="failed", stage="queued", retryable=True` cleanly so the caller doesn't hit a blocked lease until TTL expiry.
- **In-memory set role:** Any in-process `_ACTIVE_INGESTIONS` tracking is strictly optional (optimization/observability only); correctness relies solely on the durable SQLite lease.
- **Deployment assumption (explicit):** Multiple FastAPI worker processes / threads MUST share the same `status.sqlite3` file on a single persistent filesystem volume (`RESEARCHGRAPH_DATA_DIR`) for SQLite `BEGIN IMMEDIATE` leases to serialize globally. Independent local SQLite files across separate container replicas cannot prevent cross-replica duplicate jobs (which will be resolved when ingestion status moves to PostgreSQL `public.paper_ingestion_status` in a subsequent phase).

### 5.4 Allowlisted `PaperMetadataInput.metadata` Contract

When `POST /api/papers/ingest` constructs `PaperMetadataInput` for `resolve_or_create_paper()`:
- **`source_provider`:** lowercase `"openalex"` or `"arxiv"` (or `"crossref"`/`"other"` constrained to `ALLOWED_SOURCE_PROVIDERS`).
- **`access_type`:** `"open_access_pdf"` if `pdf_url`, else `"abstract_only"` if `abstract`, else `"metadata_only"`.
- **`publication_year`:** `int` in `1000..3000` else `None`.
- **`metadata` JSONB (strictly allowlisted keys only):**
  - `authors`: normalized list `[{"name": ..., "id": ...}, ...]`
  - `topics`: normalized topic strings
  - `doi`: raw/normalized DOI string if present
  - `ids`: preserved external ID map (`openalex`, `doi`, `arxiv`, `pmid`, `pmcid`)
  - `external_id`: canonical provider string (`metadata["id"]`)
  *(RPC also preserves `arxiv_versions` automatically; never store `access_token` or unvalidated provider blobs).*

---

## 6. Exact Files Expected to Change During Implementation

| File | Planned Phase 8C.2 Changes |
|---|---|
| [`backend/paper_identity.py`](../backend/paper_identity.py) | Add read-only `get_identifiers_for_paper(caller, paper_id) -> tuple[NormalizedIdentifier, ...]` querying `/rest/v1/paper_identifiers?owner_id=eq.{caller}&paper_id=eq.{uuid}` with full type validation and owner post-checks. Keep `resolve_or_create_paper`, `get_owned_paper`, `lookup_paper_ids_by_identifiers` intact. |
| [`backend/pipeline.py`](../backend/pipeline.py) | Implement atomic `BEGIN IMMEDIATE` durable lease claim (`claim_ingestion_status` / upgraded `start_ingestion`), `_save_status_for_job` / heartbeat renewal with `job_id` fencing, deterministic owner-scoped legacy SQLite promotion helper, scheduling-failure rollback helper, and update `ingest_paper()` to key SQLite on `(owner_id, str(paper_uuid))` while passing pre-fetched `metadata` (keeping `metadata["id"]` as external ID for ChromaDB/Neo4j untouched). |
| [`backend/main.py`](../backend/main.py) | Use `Depends(get_authenticated_caller)` on `POST /api/papers/ingest`, `GET /api/paper-status`, `GET /api/papers/{id}/status`, `GET /api/paper`, `GET /api/papers/{id}`; implement Branches A–D synchronously before queueing; inspect `should_enqueue` (removing `stage == "queued"` bug) + `add_task` failure guard; enforce consistent read-only `GET` status/detail semantics (`404` on foreign/missing UUID; `409` on `AliasConflictError`; `422` on invalid identifier). No `POST /api/papers/resolve`. |
| [`backend/tests/test_api.py`](../backend/tests/test_api.py) | Update `signed_in_user` fixture cleanly for `get_authenticated_caller` + `get_current_user`; add full API tests for Branches A–D, `409` conflicts, `404` cross-user UUID isolation, read-only status/detail behavior, duplicate-job suppression, and secret hygiene. |
| [`backend/tests/test_pipeline.py`](../backend/tests/test_pipeline.py) | Add all 7 durable-lease concurrency/heartbeat/replacement tests, deterministic legacy promotion tests (multi-alias precedence + Category-2 exclusion), and verification that ChromaDB/Neo4j payloads still use external IDs unchanged. |
| [`backend/tests/test_paper_identity.py`](../backend/tests/test_paper_identity.py) | Add unit tests for `get_identifiers_for_paper()` (owned aliases, absent/foreign `()`, malformed row rejection, read-only `GET`). |

**Strictly untouched files:** `backend/auth.py`, `backend/identifiers.py`, ChromaDB chunking/indexing/querying IDs, Neo4j `:Paper` node/relationship keys, frontend `src/*`, `supabase/migrations/*`.

---

## 7. SQLite Migration and Backward-Compatibility Strategy

### Schema Strategy
Keep existing DDL verbatim:
```sql
paper_statuses(owner_id TEXT NOT NULL, paper_id TEXT NOT NULL, data TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(owner_id, paper_id))
```
Canonical UUID strings (`36` chars) store directly in `paper_id TEXT`. **Zero `ALTER TABLE` or migration script is needed.**

### Deterministic Legacy Row Promotion Algorithm
When resolving `(owner_id, paper_uuid)` inside SQLite `BEGIN IMMEDIATE` (both during `POST /api/papers/ingest` claim AND optionally as a read-only merge view without mutation on `GET /api/paper-status` if the UUID row does not exist yet):

1. Gather candidate rows from `paper_statuses` ONLY where `owner_id = caller_uuid` (`paper_id IN {str(paper_uuid), *normalized_legacy_external_keys}`):
   - **Invariant:** **Never** read, promote, adopt, or delete rows from the ownerless legacy `papers` SQLite table.
2. **If zero candidate rows exist:** proceed normally (`None` / `"discovered"` on read, fresh lease claim on write).
3. **If one or more candidate rows exist:** compute the deterministic consolidated state inside the same `BEGIN IMMEDIATE` transaction:
   - **Precedence Tier Ranking (`max` wins):**
     1. **Tier 4 (Highest):** `status == "ready"`
     2. **Tier 3:** `status == "abstract_only"` (further break ties: `vector_ready` / `graph_ready` true > false, then `chunk_count > 0`)
     3. **Tier 2 (Active non-expired lease):** `status in {"metadata_available", "downloading", "extracting", "indexing"}` **and** lease is active (`lease_expires_at > now_utc`, OR legacy active row without `lease_expires_at` whose `updated_at + LEGACY_ACTIVE_GRACE_SECONDS > now_utc`). Tie-break within Tier 2 by furthest stage (`knowledge_graph` > `embeddings` > `extract` > `download` > `queued`).
     4. **Tier 1 (Lowest):** `status == "failed"` or expired/stale active row.
   - **Tie-breaker within any equal tier:**
     1. Exact `(owner_id, str(paper_uuid))` key row over legacy alias key (ensures promoted UUID row stays authoritative!),
     2. Latest UTC `updated_at` timestamp,
     3. Deterministic lexicographical `paper_id` key order.
   - **Monotonic capability & safe metadata handling:**
     - `vector_ready = any(bool(r.get("vector_ready")) for r in candidates)`
     - `graph_ready = any(bool(r.get("graph_ready")) for r in candidates)`
     - Counts (`chunk_count`, `entity_count`, `relationship_count`), `status`, `stage`, `error`, `message`, and lease fields (`job_id`, `attempt`, `heartbeat_at`, `lease_expires_at`) are taken cohesively from the **single winning row** (never mixing chunk counts from a failed row with a ready row).
     - **Conflicting `paper` metadata:** Prefer the fresh allowlisted `provider_metadata` from the current request if provided; otherwise prefer the winning row's `paper` dict. If a legacy row lacks valid structured `paper`, fill safely without throwing JSON/key errors.
     - Always normalize promoted output fields: `paper_id = str(paper_uuid)`, `canonical_paper_id = str(paper_uuid)`, `external_id = canonical_external_id`.
   - **Avoid duplicate re-indexing & persist cleanly:**
     - On `POST /api/papers/ingest`: if Tier 4 (`ready`) or Tier 3 (`abstract_only`) or Tier 2 (unexpired active lease) wins across legacy rows, atomically upsert the promoted consolidated JSON record under `(owner_id, str(paper_uuid))` inside the `BEGIN IMMEDIATE` transaction and return `(promoted_record, should_enqueue=False)` — **skipping redundant PDF/embedding/graph work**!
     - If Tier 1 (`failed` / expired stale active) wins, promote `vector_ready`/`graph_ready` baseline into the newly claimed `(owner_id, str(paper_uuid))` lease (`attempt += 1`, new `job_id`, `should_enqueue=True`).
     - *(Read-only note: Legacy alias rows need not be deleted immediately during 8C.2, leaving instant rollback safety intact; checking `(owner_id, str(paper_uuid))` first ensures the UUID row is authoritative once promoted.)*

---

## 8. API Contract Compatibility Strategy

| Endpoint | Request | 8C.2 Read/Write Semantics & Response Contract |
|---|---|---|
| `POST /api/papers/ingest` | `{"paper_id": "<uuid \| external_id>"}` | Authenticated via `get_authenticated_caller`. Executes Branches A–D synchronously + durable lease claim. Returns `202` `IngestionStatus`: **`"paper_id": "<uuid>"`**, **`"canonical_paper_id": "<uuid>"`**, `"external_id"`, `"identifiers"`, `"attempt"`, `"status"`, `"stage"`, `"vector_ready"`, `"graph_ready"`, `"message"`. Existing [`SearchPage.tsx:73`](../src/features/search/SearchPage.tsx#L73) (`current.canonical_paper_id \|\| id`) polls the UUID automatically. |
| `GET /api/paper-status?paper_id=...` & `GET /api/papers/{paper_id:path}/status` | Internal UUID **OR** external ID | **Strictly read-only (zero Supabase writes).**<br>- **Unknown external ID** (valid external ID absent from caller's `paper_identifiers` & owner SQLite): returns synthetic `200` `{"paper_id": cleaned_paper_id, "status": "discovered", "message": "This paper has not been added to the research index."}`.<br>- **Known external ID resolving via `lookup_paper_ids_by_identifiers`:** looks up SQLite `(owner_id, str(paper_uuid))` (with read-only legacy SQLite inspection if UUID row not yet promoted); if absent, returns `{"paper_id": str(paper_uuid), "canonical_paper_id": str(paper_uuid), "status": "discovered", ...}`.<br>- **Owned UUID without SQLite status:** verifies `get_owned_paper(caller, uuid)` -> returns `200` `{"paper_id": str(uuid), "canonical_paper_id": str(uuid), "status": "discovered", ...}`.<br>- **Foreign or nonexistent UUID:** `get_owned_paper(caller, uuid)` returns `None` -> returns **`404 Not Found`** (never reveals foreign existence!).<br>- **Owned UUID with SQLite status:** returns actual SQLite status JSON (`200`). |
| `GET /api/paper?id=...` & `GET /api/papers/{paper_id:path}` | Internal UUID **OR** external ID | **Strictly read-only (zero Supabase writes).**<br>- **UUID:** calls `get_owned_paper(caller, uuid)` + `get_identifiers_for_paper(caller, uuid)`. Foreign/nonexistent UUID -> **`404 Not Found`**. Owned UUID -> `200` Paper DTO (`id = str(uuid)`, `title`, `authors`, `abstract`, `year`, `doi`, `venue`, `source`, `source_url`, `pdf_url`, `open_access`, `ids`, `identifiers`).<br>- **External ID:** fetches read-only `get_paper_metadata()`, checks `lookup_paper_ids_by_identifiers()` read-only, preserves `"id": canonical_external_id` for existing UI compatibility while annotating `"internal_paper_id": "<uuid> \| null"`. |

*(Notice: `POST /api/papers/resolve` is omitted completely in 8C.2 per Approved Decision #1.)*

---

## 9. Error Handling and Retry Strategy

| Error / Condition | HTTP Code | Behavior |
|---|---|---|
| `InvalidAccessToken` / missing Bearer | `401` | `WWW-Authenticate: Bearer`; no token logged/returned |
| `PaperNotFound` (unknown provider work, unregistered PMID/PMCID, or foreign/nonexistent UUID) | `404` | Identical response whether UUID is absent or foreign-owned; zero DB/SQLite rows written |
| `AliasConflictError` (multiple aliases map to distinct owned papers) | `409` | Abort without merging; return safe conflict detail + caller's conflicting paper UUIDs |
| `InvalidIdentifierError` / `IdentityValidationError` (malformed/forged/ambiguous numeric ID on write/UUID checks) | `422` | Reject before touching providers or DBs |
| Upstream academic metadata provider error (`PipelineError`) | `502` (`GET /api/paper`) / `503` (`POST /api/papers/ingest`) | Zero Postgres/SQLite rows written; safe retryable message |
| `AuthConfigurationError` / `AuthVerificationUnavailable` / `IdentityConfigurationError` / `IdentityServiceUnavailable` | `503` | Zero DB fallback or silent skips |
| Mid-worker failure in `ingest_paper()` | N/A (background) | Lease-guarded write updates `status="failed"`, preserves stage/`vector_ready`/`graph_ready` under `(owner_id, str(paper_uuid))`; retryable safely without duplicate papers |
| Lease superseded (`job_id != current.job_id`) | N/A (background) | Old worker stops cleanly (`LeaseLostError` handled internally) without clobbering newer attempt |

---

## 10. Detailed Testing Plan

### A. Durable Lease & Concurrency Tests (`backend/tests/test_pipeline.py`)
1. **Concurrent claims across separate SQLite connections:** 8 threads each opening independent `sqlite3.connect` against the same `status.sqlite3` file invoke `claim_ingestion_status` simultaneously for `(USER_A, uuid_a)` -> `BEGIN IMMEDIATE` serializes cleanly so **exactly 1** thread receives `should_enqueue=True` and **7** receive `should_enqueue=False` (even when status remains `"metadata_available"`, `stage="queued"`).
2. **Stale lease recovery:** Pre-populate `(USER_A, uuid_a)` with `status="downloading"`, past `lease_expires_at` (`attempt=1`, `job_id="old-job"`) -> new claim succeeds (`should_enqueue=True`), sets `attempt=2`, generates new `job_id != "old-job"`, refreshes `lease_expires_at`.
3. **Active lease heartbeat:** Worker updates stage / triggers heartbeat callback -> verifies `heartbeat_at` and `lease_expires_at` advance while `attempt` stays unchanged, preventing a concurrent `claim_ingestion_status` call from preempting an active long job.
4. **Expired lease replacement:** After `lease_expires_at` expires, a second worker claims the paper cleanly (`attempt=2`, fresh `job_id`), clearing prior transient `error` while preserving `vector_ready=True` / `graph_ready`.
5. **Fenced old `job_id` rejection:** Call `_save_status_for_job(USER_A, uuid_a, expected_job_id="old-job", status="failed", ...)` after `"new-job"` replaced the lease -> raises `LeaseLostError` / refuses write, leaving `"new-job"`'s `"ready"` state untouched.
6. **Scheduling failure after claim (`backend/tests/test_api.py` & `test_pipeline.py`):** Simulate exception during `background_tasks.add_task` after claim commit -> verify guarded release sets `status="failed", retryable=True` cleanly (not stuck active!).
7. **No duplicate active jobs:** Repeated `POST /api/papers/ingest` requests (via DOI, OpenAlex ID, and returned UUID) while `stage == "queued"` or `"downloading"` enqueue `ingest_paper` only once.

### B. Legacy Promotion & Isolation Tests (`backend/tests/test_pipeline.py`)
1. Multi-alias promotion conflict resolution inside one `BEGIN IMMEDIATE` transaction:
   - `[ready_row, failed_row]` -> promotes `ready_row`, preserves `vector_ready=True`/`graph_ready=True`, returns `should_enqueue=False` (no duplicate indexing).
   - `[abstract_only_row, ready_row]` -> promotes `ready_row`.
   - `[failed_with_vectors(vector_ready=True), failed_older(vector_ready=False)]` -> selects freshest `failed`, preserves `vector_ready=True`, increments claim for retry.
   - `[active_unexpired_legacy_row, failed_row]` -> preserves active lease (`should_enqueue=False`).
   - Conflicting `paper` metadata across legacy rows picks cohesive winner cleanly without crash.
2. Ownerless legacy `papers` SQLite table remains untouched, un-promoted, and invisible.

### C. Identifier Branching & Read-Only Status/API Tests (`backend/tests/test_api.py` & `test_paper_identity.py`)
1. **Branch A:** Registered `pmid:31452104` / `PMC6712345` resolves caller's existing `paper_uuid` via `lookup_paper_ids_by_identifiers()`, uses stored `openalex`/`arxiv` alias when provider refresh is needed, never queries provider with `pmid:` directly when owned metadata suffices.
2. **Branch B:** New DOI / OpenAlex / arXiv resolves synchronously via `resolve_or_create_paper()` with allowlisted JSONB `metadata` (`authors`, `topics`, `doi`, `ids`, `external_id`), claims SQLite UUID status, queues background worker with pre-fetched `metadata` and zero `access_token`.
3. **Branch C:** Invalid/ambiguous ID (`422`) and unknown/unregistered external ID (`404`) write **zero** Postgres and SQLite rows.
4. **Branch D:** Owned UUID uses `get_owned_paper()` + `get_identifiers_for_paper()`, never calls OpenAlex/arXiv with UUID; foreign or nonexistent UUID returns **`404`**.
5. **Status lookup matrix (`GET /api/paper-status`, `GET /api/papers/{id}/status`):**
   - Unknown external ID -> `200` synthetic `status="discovered"`, zero DB writes.
   - Owned UUID without SQLite status -> `200` `status="discovered"` (with `paper_id = str(uuid)`), zero DB writes.
   - Foreign or nonexistent UUID -> **`404`**.
   - Owned UUID with SQLite status -> `200` actual status record.
6. **Auth, Conflicts, Isolation, Chroma/Neo4j Boundary:**
   - User A & User B ingest identical DOI -> distinct `uuid_a != uuid_b`, isolated leases/statuses.
   - `AliasConflictError` -> `409`; JWT absent from `status.sqlite3`, response JSON, and logs (`caplog`).
   - ChromaDB metadata `paper_id` and Neo4j `:Paper.paper_id` remain equal to `metadata["id"]` (`external_id`) throughout 8C.2.
   - Live test gate (`REQUIRE_LIVE_IDENTITY_TESTS=1 pytest -v backend/tests/test_paper_identity.py`) passes with `0 skipped`.

---

## 11. Acceptance Criteria

Phase 8C.2 is complete only when:
- [ ] Approved Decisions #1–#7 are all satisfied (no `POST /api/papers/resolve`, allowlisted `metadata`, unchanged SQLite DDL, synchronous RPC, pre-fetched metadata handoff, JWT-free background task, ChromaDB/Neo4j untouched).
- [ ] All 4 resolution branches (`A`/`B`/`C`/`D`) behave deterministically and never send internal UUIDs to external providers.
- [ ] Durable SQLite lease (`job_id`, `attempt`, `heartbeat_at`, `lease_expires_at`) enforces `BEGIN IMMEDIATE` claim/heartbeat/fenced writes and handles scheduling failures cleanly.
- [ ] Deterministic legacy `paper_statuses` promotion preserves `ready`/`abstract_only`, `vector_ready`/`graph_ready`, and ignores legacy ownerless `papers`.
- [ ] Status lookups implement the 4 exact read-only rules (`unknown external -> discovered`, `owned UUID no status -> discovered`, `foreign/missing UUID -> 404`, `owned UUID with status -> actual status`).
- [ ] Targeted API/pipeline/identity tests (including all 7 lease tests and live integration tests with `0 skipped`), full backend suite, `npm run build`, `npm run lint`, and `git diff --check` all pass.

---

## 12. Risks, Dependencies, and Unresolved Decisions

| # | Risk / Item | Impact & Mitigation |
|---|---|---|
| 1 | **Single shared SQLite volume requirement** | Multi-worker deployments MUST share one `RESEARCHGRAPH_DATA_DIR/status.sqlite3` file on local disk. Multi-replica cloud nodes with ephemeral disks cannot share SQLite locks; cutover to Postgres `public.paper_ingestion_status` remains scoped to a later phase. |
| 2 | **Legacy active pre-8C.2 rows lacking `lease_expires_at`** | Pre-8C.2 in-flight SQLite rows lack `lease_expires_at`. Treat missing `lease_expires_at` using `updated_at + LEGACY_ACTIVE_GRACE_SECONDS` so active pre-8C.2 rows aren't prematurely preempted while crashed ones recover cleanly. |
| 3 | **Minimal rows lacking `authors`/`topics` on UUID refresh (`Branch A/D`)** | Stored papers resolved via 8C.2 carry allowlisted `authors`/`topics`/`doi`/`ids`. If an un-enriched row exists (e.g., direct DB insert in tests), refresh read-only from OpenAlex/arXiv using a stored alias if available, otherwise return graceful defaults (`authors: []`, `topics: []`). |
| 4 | **`test_api.py` compatibility (`signed_in_user` + `fixture:synthetic`)** | Update `signed_in_user` fixture cleanly to override both `main.get_current_user` and `main.get_authenticated_caller`, and ensure unit tests needing fake resolution pass clean helper hooks or valid OpenAlex/DOI/arXiv fixtures. |
