# Phase 8C — Internal Paper Identity Integration: Architecture Audit

**Mode:** Architecture Audit Only (Zero Application Code, Schema, or Frontend Changes)
**Repository:** `sriharshasunny/ResearchGraph-AI`
**Branch:** `feature/unified-workspace-rag-kg`
**Audited HEAD:** `3f07825fb4ab5e7d5d39913e365a171bea3e440a`
**Untouched `main`:** `bb82dbf7e6a3f704b7bd7b201236909a646486ff`

---

## 1. Repository Baseline

Verified directly against local Git and repository files:

- **Active branch:** `feature/unified-workspace-rag-kg`
- **Current HEAD commit:** `3f07825fb4ab5e7d5d39913e365a171bea3e440a` (`test(identity): harden live postgres integration test reliability`)
- **Working tree status (`git status --short`):**
  - Clean across all tracked files (zero modified or staged tracked files).
  - Two untracked local Supabase CLI files exist and were preserved untouched: `supabase/.gitignore` and `supabase/config.jsonc` (`project_id: "researchgraph_ai_docs"`, `db.major_version: 17`, referencing `env(OPENAI_API_KEY)` only — zero literal secrets).
- **Phase 8B Supabase migrations present:**
  1. [`supabase/migrations/20261125171558_unified_research_data_model.sql`](../supabase/migrations/20261125171558_unified_research_data_model.sql)
  2. [`supabase/migrations/20261125171721_restrict_authenticated_table_privileges.sql`](../supabase/migrations/20261125171721_restrict_authenticated_table_privileges.sql)
  3. [`supabase/migrations/20261126000001_resolve_or_create_paper_rpc.sql`](../supabase/migrations/20261126000001_resolve_or_create_paper_rpc.sql)
- **Supabase verification scripts present:**
  - [`supabase/verification/verify_unified_research_data_model.sql`](../supabase/verification/verify_unified_research_data_model.sql)
  - [`supabase/verification/verify_resolve_or_create_paper_rpc.sql`](../supabase/verification/verify_resolve_or_create_paper_rpc.sql)
- **Secret/credential scan on all tracked text files:** `0` credential, JWT (`eyJ...`), service-role (`sb_secret_*`), API key (`sk-*`), or database-password leaks found. Runtime Python modules contain no `SUPABASE_SERVICE_ROLE_KEY` reference.

---

## 2. Existing Identity-Resolution Architecture (Stages 8A & 8B)

The Stage 8A/8B foundation is implemented and verified, but **is not yet wired into any runtime API route or pipeline execution path** (`backend/main.py` and `backend/pipeline.py` contain zero imports of `identifiers.py` or `paper_identity.py`).

### 2.1 Identifier Normalization & Parsing ([`backend/identifiers.py`](../backend/identifiers.py))
- **Typed representation:** `NormalizedIdentifier(identifier_type, original_value, normalized_value)` (`lines 55–59`) and `ParsedIdentifier(kind: 'internal_uuid' | 'external', uuid_value, identifier)` (`lines 62–66`).
- **UUID checks:** `is_valid_uuid()` and `normalize_uuid()` enforce strict hyphenated RFC 4122-shape UUIDs (`^[0-9a-fA-F]{8}-...-{12}$`) and normalize to lowercase (`lines 82–100`).
- **Normalizers (`normalize_identifier(identifier_type, raw_value)`):**
  - `doi`: strips `doi:` prefix and `http(s)://(www.|dx.)doi.org/` wrappers, URL-decodes, rejects whitespace/query/fragment/control chars, lowercases ASCII, requires `^10\.\d{4,9}/\S+$`.
  - `openalex`: strips `openalex.org` / `api.openalex.org/works/` URLs, validates `^W(\d+)$`, outputs uppercase `W<digits>` while keeping raw input in `original_value`.
  - `arxiv`: strips `arxiv:` prefix, `arxiv.org/(abs|pdf)/`, trailing `.pdf`, and version suffix `v[1-9]\d*`; outputs versionless ID (`1706.03762`, lowercase legacy `math.ag/9901001`) while keeping versioned string in `original_value`.
  - `pmid`, `pmcid`, `isbn` (normalizes valid ISBN-10 to ISBN-13), and explicit-only `other`.
- **Untyped classification (`parse_external_identifier(raw_value)` at `lines 335–383`):**
  1. Checks `is_valid_uuid()` first -> returns `ParsedIdentifier(kind="internal_uuid", uuid_value=...)`. Never classifies a UUID as external.
  2. Accepts unambiguous prefixes/hosts/regexes (`isbn`, `pmid:`, `pmc:`, `pmcid:`, `doi:`, `10.*`, `arxiv:`, `W\d+`, known resolver URLs, bare modern/legacy arXiv format).
  3. **Rejects ambiguous bare digits** (`InvalidIdentifierError` on `\d+`) and never guesses or falls back to `"other"`.
- **Metadata extractors (`lines 401–473`):** `extract_identifiers_from_openalex()`, `extract_identifiers_from_arxiv()`, and `extract_metadata_identifiers()` extract normalized identifier lists from raw/normalized OpenAlex and arXiv dicts, deduplicated and ordered deterministically by `SUPPORTED_IDENTIFIER_TYPES` priority (`doi` > `openalex` > `arxiv` > `pmid` > `pmcid` > `isbn` > `other`).

### 2.2 Transactional Identity Persistence ([`backend/paper_identity.py`](../backend/paper_identity.py) & [`20261126000001_resolve_or_create_paper_rpc.sql`](../supabase/migrations/20261126000001_resolve_or_create_paper_rpc.sql))
- **`resolve_or_create_paper(*, access_token, identifiers, paper=None) -> PaperResolutionResult`:**
  - Validates caller `access_token` is non-empty string (`lines 215–216`).
  - Reads `SUPABASE_URL` (strict HTTPS origin check, no path/query/userinfo) and `SUPABASE_PUBLISHABLE_KEY` (`_supabase_rpc_config()`, `lines 83–103`).
  - Re-validates every `NormalizedIdentifier` through `normalize_identifier(item.identifier_type, item.original_value)` to prevent forged `normalized_value` payloads, deduplicates, caps at 50 (`_validated_identifiers()`, `lines 106–129`).
  - Never transmits `owner_id` in `p_identifiers` or `p_paper` (`_build_paper_payload()`, `lines 138–172`; verified by `test_payload_never_transmits_owner_id_and_preserves_arxiv_original_version`).
  - Calls `POST ${SUPABASE_URL}/rest/v1/rpc/resolve_or_create_paper` forwarding `Authorization: Bearer <access_token>` and `apikey: <publishable_key>`.
- **Database RPC (`public.resolve_or_create_paper`):**
  - Strictly `SECURITY INVOKER` with `set search_path = public`; `EXECUTE` revoked from `PUBLIC` and `anon`, granted only to `authenticated`.
  - Derives ownership strictly via `v_owner_id uuid := auth.uid()` (`SQLSTATE '28000' RG_UNAUTHENTICATED` when null).
  - Deduplicates and sorts identifiers by `(identifier_type, normalized_value)`, acquiring `pg_advisory_xact_lock(hashtextextended(v_owner_id || '|' || type || '|' || norm, 0))` in deterministic sorted order to prevent deadlocks and cross-user contention.
  - Detects multi-paper alias collisions (`v_matched_papers` length > 1 -> `SQLSTATE 'P0409' RG_ALIAS_CONFLICT`).
  - Wraps initial `papers` + `paper_identifiers` creation inside a PL/pgSQL subtransaction catching `unique_violation` (`23505`) to roll back uncommitted `papers` rows cleanly (zero orphans) and re-select the winning `paper_id`.
  - Appends observed arXiv version strings (`original_value`) into `papers.metadata->'arxiv_versions'`.
- **Error mapping (`_map_rpc_error()` in `paper_identity.py:190–205`):**
  - `P0409` / HTTP `409` -> `AliasConflictError(..., conflicting_paper_ids=...)`
  - `28000` / HTTP `401`/`403` -> `IdentityAuthenticationError`
  - `22023` -> `IdentityValidationError`
  - Network/DNS/timeout or HTTP `429`/`5xx` -> `IdentityServiceUnavailable`
  - Malformed JSON/UUID -> `PaperIdentityError`

### 2.3 Authentication & Owner Derivation ([`backend/auth.py`](../backend/auth.py) & [`backend/main.py`](../backend/main.py))
- `verify_access_token(token)` validates `ES256`/`RS256` tokens locally against Supabase JWKS (`aud="authenticated"`, `iss="${SUPABASE_URL}/auth/v1"`, `leeway=0`, non-anonymous `role="authenticated"`) and delegates legacy `HS256` tokens to `GET ${SUPABASE_URL}/auth/v1/user`.
- `get_current_user()` in `backend/main.py:86–107` enforces `HTTPBearer` and returns `str(uuid)` (`user_id`), ignoring all client-supplied `owner_id`/`user_id` fields.
- **Integration gap identified:** `get_current_user()` currently discards the validated raw `credentials.credentials` Bearer JWT. Calling `resolve_or_create_paper(access_token=...)` or reading Supabase RLS tables via PostgREST requires forwarding the verified Bearer JWT alongside `user_id`.
- **Duplicate/legacy identifier logic:** `backend/pipeline.py` still retains ad-hoc `ARXIV_RE` (`line 32`), `_openalex_id()` (`lines 137–146`), and `_arxiv_metadata()` (`lines 169–192`), none of which call `backend/identifiers.py`.

---

## 3. Complete Paper Lifecycle Trace

Tracing the current runtime flow end-to-end exposes exactly where external IDs enter and propagate:

1. **External Search:**
   - **Frontend (`src/services/api.ts:190–217`):** `searchPapers()` queries `https://api.openalex.org/works` **directly from the browser** (bypassing `/api/search`) and sets `Paper.id = work.id` (`https://openalex.org/W...`) and strips `https://doi.org/` for `Paper.doi`.
   - **Backend (`GET /api/search` -> `pipeline.py:209–215`):** Queries OpenAlex and calls `_normalize_openalex(work)`, setting dict `"id": work.get("id")` (`https://openalex.org/W...`).
   - *Note:* Neither search path creates a Supabase `papers` record; search results are ephemeral external records.
2. **Provider Metadata Retrieval (`get_paper_metadata(paper_id)` in `pipeline.py:195–206`):**
   - Calls `_arxiv_metadata(paper_id)` first; if non-matching, calls `_openalex_id(paper_id)` and fetches OpenAlex JSON.
   - **Blocker:** Internal UUIDs fail `_arxiv_metadata()` and `_openalex_id()` check -> immediate `PaperNotFound` (`404`).
   - **Metadata gap:** `_normalize_openalex()` (`lines 149–166`) drops `work["ids"]` (`openalex`, `doi`, `pmid`, `pmcid`) and any cross-referenced `arxiv` location/ID. Only `id` (`https://openalex.org/W...`) and `doi` survive into downstream `metadata`.
3. **Paper Resolution (Currently Missing):**
   - `POST /api/papers/ingest` calls `start_ingestion(user_id, request.paper_id)` -> `get_paper_metadata(request.paper_id)` -> sets `canonical = metadata["id"]` (an OpenAlex URL or `arxiv:<id>`). No call to `resolve_or_create_paper()` occurs; no rows are written to `public.papers` or `public.paper_identifiers`.
4. **PDF Retrieval (`_download_pdf()` in `pipeline.py:234–284`):**
   - Downloads ephemeral temp file (`tempfile.mkstemp`) from SSRF-validated HTTPS `metadata["pdf_url"]` (`_validate_download_url()`), unlinked in `finally`. Not persisted to storage or keyed by ID.
5. **Document Extraction (`_extract_pdf()` in `pipeline.py:287–309`):**
   - Extracts `{page, section, text}` dicts from PDF. No paper ID involved.
6. **Chunking (`_chunks()` at `pipeline.py:312–332`, plus abstract fallback at `594–606`):**
   - Full-text chunk ID: `sha256(f"{owner_id}|{metadata['id']}|{page}|{start}|{body}")`.
   - Abstract-only chunk ID: `sha256(f"{owner_id}|{canonical}|abstract|{abstract}")`.
   - Chunk metadata sets `"paper_id": metadata["id"]` / `canonical` (external ID string!), `"owner_id": owner_id`, `"doi": metadata.get("doi") or ""`, `"source_url"`, `"title"`, `"page"`, `"section"`.
7. **Embedding Generation (`EmbeddingProvider.embed()` at `pipeline.py:353–358`):**
   - Embeds raw chunk text only; ID-agnostic.
8. **ChromaDB Storage (`_index_chunks()` at `pipeline.py:550–572`):**
   - Upserts vectors under `owner_id` and `paper_id = raw_meta["paper_id"]` (external ID string!).
9. **Neo4j Graph Ingestion (`_extract_graph()` at `411–470` & `_write_graph()` at `478–547`):**
   - `_extract_graph()` uses `metadata["id"]` as `source_key`/`target_key` for `Paper` entities and hashes unknown author IDs using `f"Author|{metadata['id']}|{name.casefold()}"` (`line 416`).
   - `_write_graph()` computes `paper_key = _scoped_graph_key(owner_id, "Paper", paper_id)` where `paper_id = metadata["id"]` (external string!), writes `(:ResearchEntity:Paper {key, name, paper_id, source_url, doi, owner_id})`, and writes relationship `r.paper_id = paper_id`, hashing `evidence_id = sha256(f"{owner_id}|{paper_id}|{source_key}|{target_key}|{relation_type}|{evidence}")`.
10. **Ingestion Status Tracking (`_save_status()` & `get_ingestion_status()` at `pipeline.py:54–108`):**
    - Writes to SQLite table `paper_statuses(owner_id, paper_id, data, updated_at)`.
    - **Subtle split-key quirk (`pipeline.py:576–642`):** Initial line `576` writes `"metadata_available"` under raw input `paper_id` (e.g., DOI `10.48550/...` or `W123`). Once `get_paper_metadata()` returns `canonical = metadata["id"]` (`https://openalex.org/...`), lines `582–583` store `canonical_paper_id=canonical` on the input key row, while lines `587–629` write all remaining status updates under `canonical`. Furthermore, `except PaperNotFound` (`line 631`) writes `failed` to input `paper_id`, whereas `except PipelineError` writes to `metadata.get("id", paper_id)`.
11. **Retrieval (`_query_chunks()`, `_query_graph()`, `get_paper_chunks()`, `get_graph_for_paper()`, `get_graph()`, `get_graph_search()`):**
    - All filter ChromaDB/Neo4j by exact string equality `owner_id == owner_id` AND `paper_id in allowed_paper_ids` / `paper_id == paper_id`. Zero alias expansion exists: querying with DOI or internal UUID misses records stored under `https://openalex.org/W...`.
12. **Chat & Graph Responses (`query_research()` at `763–802`, `get_graph*()` at `825–917`):**
    - `citations[]` return `"paper_id": meta.get("paper_id", "")` (currently external ID), `"doi"`, `"url"`.
    - `graph_evidence[]` return `"paper_id": p.paper_id`.
    - Graph nodes return `"paperId": item.get("paper_id")`.

---

## 4. Backend Paper-ID Usage Inventory

| Module & Line(s) | Symbol | Current Value Type Stored/Expected | Usage |
|---|---|---|---|
| `backend/main.py:119–128` | `IngestRequest.paper_id` | Arbitrary `1..500` non-blank string | Accepted by `POST /api/papers/ingest`; assumes OpenAlex/DOI/arXiv |
| `backend/main.py:131–152` | `RagRequest.paper_ids` | List of up to `50` strings (`1..500` chars) | Passed directly to `query_research()` |
| `backend/main.py:165–189` | `/api/paper`, `/api/paper-status` | Query params `id` / `paper_id` | Metadata lookup / SQLite status lookup |
| `backend/main.py:220–333` | `/api/papers/{paper_id:path}/*`, `/api/graph/paper*`, `/api/chat` | Path/query external IDs | Uses `:path` converter because `https://openalex.org/W...` contains `/`! |
| `backend/pipeline.py:32, 137–206` | `ARXIV_RE`, `_openalex_id`, `_arxiv_metadata`, `get_paper_metadata` | External string (`W...`, `https://openalex.org/...`, DOI, `arxiv:...`) | Provider lookup & `"id"` assignment |
| `backend/pipeline.py:59–108` | `paper_statuses`, `_save_status`, `get_ingestion_status` | SQLite PK `(owner_id, paper_id)` using external ID | Ingestion snapshot JSON persistence |
| `backend/pipeline.py:327–328, 562–572, 595–605` | `_chunks`, `_index_chunks`, `ingest_paper` | External canonical ID in chunk ID SHA-256 & `metadata["paper_id"]` | ChromaDB vector key & filtering metadata |
| `backend/pipeline.py:416–469, 480–543` | `_extract_graph`, `_write_graph` | External canonical ID as `p.paper_id`, `r.paper_id`, `_scoped_graph_key(..., "Paper", paper_id)`, evidence hash, fallback author hash | Neo4j graph node identity & provenance |
| `backend/pipeline.py:675–917` | `_query_chunks`, `_query_graph`, `query_research`, `get_paper_chunks`, `get_graph*` | Exact external string match on `paper_id` | Retrieval filters & API citation/`paperId` responses |

---

## 5. API Endpoint Integration Map

| Endpoint | Current `paper_id` format | Required internal UUID behavior | Integration risk |
|---|---|---|---|
| `GET /` & `GET /api/health` | None | Unchanged (public health & capabilities). | Low |
| `GET /api/search` (Public) | External OpenAlex URL (`https://openalex.org/W...`) in results | Remains public OpenAlex search; return explicit external metadata (`external_id`, `doi`, etc.) with no fabricated internal UUID. | Low |
| `POST /api/papers/resolve` *(Proposed new private endpoint)* | Does not exist | Accepts `{external_id, identifier_type?}` or `{identifiers[], paper?}` + Bearer auth; validates & calls `resolve_or_create_paper()`; returns canonical `{paper_id: "<uuid>", created, identifiers[]}`; returns `409 Conflict` on alias collision. | Medium (new contract; client/JWT forwarding required) |
| `POST /api/papers/ingest` (Private) | External ID (`W...`, DOI, `arxiv:...`) in `IngestRequest.paper_id` | Disambiguate UUID vs external ID. If external: fetch provider metadata (extracting DOI/OpenAlex/arXiv/PMID/PMCID aliases) & resolve/create canonical `paper_uuid` via `resolve_or_create_paper()` **before** queueing `ingest_paper`; if UUID: verify caller owns `papers.id` & load aliases from `paper_identifiers` before provider refresh; return `{paper_id: "<uuid>", canonical_paper_id: "<uuid>", external_id, ...}`. | **High** (background JWT expiration if resolution happened asynchronously; must resolve synchronously before queuing; `409` conflict handling) |
| `GET /api/paper-status` & `GET /api/papers/{paper_id:path}/status` (Private) | External ID (`https://openalex.org/...` or `arxiv:...`) | Accept UUID or external ID via `parse_external_identifier()`. Never call OpenAlex/arXiv for status checks. Resolve external ID read-only via `(owner_id, paper_identifiers)` -> if unknown, check transitional owner-scoped SQLite external key fallback (optional read-only) or return `"status": "discovered"` without creating a `papers` row. | Medium (polling transition compatibility when UI still passes external ID) |
| `GET /api/paper` & `GET /api/papers/{paper_id:path}` (Private) | External ID only (`get_paper_metadata()` returns `404` on UUID) | If UUID: load owned `papers` + `paper_identifiers` from Supabase (`404` if missing/not owned; optionally refresh from provider using stored external alias), return Paper DTO with `id: "<uuid>"` plus external metadata (`doi`, `external_id`, `source_url`, `identifiers`). If external ID: fetch provider metadata (or owned DB metadata) without breaking Search/Details callers, optionally attaching resolved `paper_id` if already owned. | **High** (frontend `PaperDetailsPage` & `ChatPage` source links depend on `id` consistency) |
| `GET /api/papers/{paper_id:path}/chunks` (Private) | External ID exact match on Chroma `paper_id` | Accept UUID or external ID; resolve external ID read-only to `paper_uuid` (plus owner's known aliases during transition); enforce `owner_id` + `paper_id` Chroma filter and post-filter. | Medium (pre-migration chunks keyed by external ID) |
| `POST /api/rag/query` & `POST /api/chat` (Private) | List of external IDs (`paper_ids` `0..50`) | Accept mixed internal UUIDs and external IDs; enforce `<=50` limit **before** any alias lookup; resolve each entry strictly within caller's `papers`/`paper_identifiers` (empty resolved scope + non-empty legacy alias check or `insufficient_context` if unknown); return `citations[].paper_id` as canonical internal UUID when indexed with UUID (and `doi`/`url`/`external_id`). | **High** (`ComparePage` & `ChatPage` join ID matching; 50-item cap before transition alias expansion; empty scope must still make 0 Chroma/Neo4j calls) |
| `GET /api/graph` & `GET /api/graph/search` (Private) | Returns `:Paper.paper_id` as `paperId` | Return canonical UUID in `paperId` for UUID-ingested `:Paper` nodes (and existing owner-scoped `paper_id` for legacy pre-backfill nodes) alongside `sourceUrl`. Zero ownerless leakage. | Medium (`KnowledgeGraphPage` `"Open Paper"` passes `paperId` -> `/api/paper` & `/api/graph/paper`) |
| `GET /api/graph/paper` & `GET /api/graph/paper/{paper_id:path}` (Private) | External ID exact match on Neo4j `p.paper_id` | Accept UUID or external ID; resolve via owner's `paper_identifiers` to match UUID-keyed `:Paper` nodes (with owner-scoped alias match during transition). | Medium (path converter needed while external URLs still supported) |
| `POST /api/literature-review` & `POST /api/compare` | `501 Not Implemented` placeholders | Enforce UUID/alias scoping contract when later implemented. | Low |

---

## 6. Frontend Identity Handling Audit

Inspected [`src/types/index.ts`](../src/types/index.ts), [`src/services/api.ts`](../src/services/api.ts), [`src/context/AppContext.tsx`](../src/context/AppContext.tsx), [`src/context/workspaceIsolation.ts`](../src/context/workspaceIsolation.ts), [`src/lib/userStorage.ts`](../src/lib/userStorage.ts), and all `src/features/*` & `src/components/*` files:

1. **Representation of external search results (`src/services/api.ts:163–217`, `src/types/index.ts:1–19`):**
   - `searchPapers()` fetches OpenAlex directly from the browser (`api.openalex.org/works`) and constructs `Paper` with `id = work.id` (`https://openalex.org/W...`), `doi` (URL prefix stripped), `url`, `pdfUrl`, `source = 'OpenAlex'`.
   - `Paper` has only a single `id: string` field; no `internalPaperId`, `externalId`, or `identifiers` metadata fields exist yet.
2. **When a paper enters workspace/library state:**
   - Ephemeral search results are merged into `AppContext.allPapers` immediately upon search (`SearchPage.tsx:110` -> `addSearchResults(results)`).
   - Saving (`toggleSavedPaper(paper.id)`) persists selected `Paper` objects to `researchgraph:<user_id>:saved_papers` inside `localStorage`. Indexing (`startIngestion(paper)` in `SearchPage.tsx:51–62`) calls `ingestPaper(paper.id)` **without** updating `paper.id` in `AppContext`.
   - Therefore, saved papers, reading statuses (`paperReadingStatus[id]`), notes (`paperNotes[id]`), comparison IDs (`comparisonPaperIds`), recently viewed IDs (`recentlyViewed`), and literature review draft `selectedPaperIds` all key strictly by external ID (`https://openalex.org/W...`).
3. **Polling & compatibility bridge already present in `SearchPage.tsx:73`:**
   - `SearchPage.tsx` checks `getPaperIngestionStatus(current.canonical_paper_id || id)` while indexing! Thus, having `POST /api/papers/ingest` return `canonical_paper_id: "<paper_uuid>"` allows unmodified `SearchPage.tsx` polling to transition cleanly to polling by UUID.
4. **`localStorage` legacy compatibility (`userStorage.ts`, `workspaceIsolation.ts`):**
   - Pre-Phase-2 unscoped keys (`researchgraph_saved_papers`, `researchgraph_scratchpad`, `rg_lit_review_draft`) are ignored intentionally (`ownerless`).
   - Post-Phase-2 per-user keys (`researchgraph:<user_id>:saved_papers`, `reading_status`, `paper_notes`, `literature_review_draft`) already store real users' saved OpenAlex URLs and notes keyed by those external URLs. Phase 8C must **not** break lookup for users whose browser still submits external IDs, and future Phase 8E UI migration must reconcile lazily without deleting offline/unresolved saved items.
5. **Cross-component ID coupling & mock-ID defects discovered during audit:**
   - **`ChatPage.tsx:103, 168–171, 720–728`:** Sets `citation.id = response.citations[].paper_id`, then `Open` sets `selectedPaperId(src.id)` -> calls `getPaperDetails(selectedPaperId)` (`GET /api/paper?id=...`) and `getPaperGraph(selectedPaperId)` (`GET /api/graph/paper?paper_id=...`), while `+ Compare` adds `src.id` to `comparisonPaperIds`. If backend returns an internal UUID while `allPapers` still holds external OpenAlex URLs, `ComparePage.tsx:20` (`allPapers.filter(p => comparisonPaperIds.includes(p.id))`) will fail to match the cited paper until Phase 8E (or backend/UI canonicalization aligns them).
   - **`KnowledgeGraphPage.tsx:78–80, 144, 421–429`:** Renders `data.paperId` from `GET /api/graph` and navigates via `setSelectedPaperId(selectedNodeData.paperId)` -> `PaperDetailsPage` triggers `getPaperDetails` and `getPaperGraph`.
   - **Hardcoded mock IDs (`p1`–`p8`) in UI:** `ResearchGapsPage.tsx:50–95` (`paperId: 'p1'..'p8'`), `HistoryPage.tsx:45,83` (`paperId: 'p1','p3'`), and `ComparePage.tsx:21,38–74` (`allPapers.slice(2,5)`, `paperMetadataMap` for `p1..p5`) pass synthetic `'p1'..'p8'` strings directly to `setSelectedPaperId()` if clicked, which trigger 404s on `/api/paper` and `/api/graph/paper`. Note: Phase 8E (not 8C) owns frontend component cleanup.
   - **Components needing internal UUID support in future Phase 8E:** `src/types/index.ts`, `src/services/api.ts`, `src/context/AppContext.tsx`, `src/context/workspaceIsolation.ts`, `SearchPage.tsx`, `SavedPage.tsx`, `ChatPage.tsx`, `ComparePage.tsx`, `PaperDetailsPage.tsx`, `KnowledgeGraphPage.tsx`, `LiteratureReviewPage.tsx`, `Dashboard.tsx`, `PaperCard.tsx`. Landing/Auth/Launch UI requires **zero** changes.

---

## 7. Canonical Internal-vs-External Identity Contract

### Internal Identity (`paper_id` / `paper_uuid`)
- **Format & Source:** Canonical lowercase hyphenated UUID (`str(uuid.UUID)`), generated exclusively by PostgreSQL (`public.papers.id`) via `public.resolve_or_create_paper` for the authenticated `auth.uid()` owner.
- **Authority:** Permanent, owner-scoped primary identity for a user's paper in Supabase (`papers`, `paper_identifiers`, `workspace_papers`, `paper_assets`, `paper_ingestion_status`), transitional SQLite status (`paper_statuses`), ChromaDB chunk metadata (`paper_id`) and deterministic chunk ID hashes, and Neo4j `:Paper` nodes (`p.paper_id`, `_scoped_graph_key(owner_id, "Paper", str(paper_uuid))`), evidence relationship properties (`r.paper_id`), and evidence ID hashes.
- **Invariant:** A valid UUID (`is_valid_uuid(val)`) is **never** sent to `_openalex_id()`, `_arxiv_metadata()`, or any external academic API. If an authenticated user submits an internal UUID they do not own, return `404` (`PaperNotFound` — indistinguishable from non-existent to avoid probing cross-user UUIDs).

### External Identity (Provider Aliases)
- **Format & Source:** Normalized `(identifier_type, normalized_value)` pairs (`doi`, `openalex`, `arxiv`, `pmid`, `pmcid`, `isbn`, `other`) stored in `public.paper_identifiers` with `original_value` preserved (`arxiv` version history merged into `papers.metadata.arxiv_versions`).
- **Scope:** Uniqueness is `(owner_id, identifier_type, normalized_value)`. Two owners (`user_a != user_b`) ingesting the same DOI receive **two distinct** internal UUIDs.
- **Usage:** Used strictly for external provider metadata lookup (`OpenAlex` / `arXiv`), user-facing search cards, citation outbound links (`doi`, `url`), and resolving/looking up an owner's canonical `paper_uuid`.

### Translation Boundary Rules
1. **Untyped API boundary classification:** Every incoming string passes through `parse_external_identifier(value)` (from `backend/identifiers.py`):
   - `kind == "internal_uuid"` -> Treat exclusively as an internal UUID; look up strictly within caller's owned `public.papers` row + `public.paper_identifiers` aliases.
   - `kind == "external"` -> Treat exclusively as an external identifier; for **write/ingest/resolve paths** (`POST /api/papers/resolve`, `POST /api/papers/ingest`), fetch provider metadata, extract all known normalized aliases, and invoke `resolve_or_create_paper()`. For **read paths** (`GET /api/paper-status`, `/api/papers/{id}/chunks`, `/api/rag/query`, `/api/graph/paper`), perform read-only alias lookup in `paper_identifiers` for the caller — **never create new `papers` rows on GET/query routes**.
2. **Never auto-merge or silently adopt:**
   - Multiple aliases mapping to >=2 different `paper_id`s for the same owner must abort cleanly with HTTP `409 Conflict` (`AliasConflictError`).
   - Ownerless legacy records (`owner_id` absent/null in SQLite old table, ChromaDB, or Neo4j) must **never** be read, adopted, returned, or deleted.

---

## 8. ChromaDB, Neo4j, and SQLite Compatibility Findings

1. **SQLite (`status.sqlite3` -> `paper_statuses(owner_id, paper_id, data, updated_at)`):**
   - Currently keyed by `(owner_id, external_canonical_id)` and stores full `paper` metadata inside `data` JSON. Also leaves any legacy ownerless `papers` SQLite table isolated and untouched (`pipeline.py:57–64`).
   - When switching to `(owner_id, str(paper_uuid))`, pre-Phase-8C owner-scoped rows keyed by external ID will not match a UUID lookup unless a read-only external fallback lookup or controlled backfill migrates them.
   - Note vs Supabase `public.paper_ingestion_status`: PostgreSQL table uses `error_message` (no `message` or full embedded `paper` JSON column) and RLS requires an authenticated JWT (`auth.uid()`). Because `BackgroundTasks` (`ingest_paper`) can outlive an access token TTL during long PDF downloads/LLM extraction, keeping SQLite `paper_statuses` keyed by `(owner_id, str(paper_uuid))` in Phase 8C avoids prematurely introducing `SUPABASE_SERVICE_ROLE_KEY` into background workers while cutting over status identity cleanly.
2. **ChromaDB (`_index_chunks`, `_query_chunks`, `get_paper_chunks`):**
   - Chunk IDs hash `f"{owner_id}|{metadata['id']}|..."` and metadata sets `"paper_id": external_id` (plus `"owner_id"`, `"doi"`, `"source_url"`, `"title"`, `"page"`, `"section"`, `"access_type"`).
   - **Transition risk:** Writing `paper_id = str(paper_uuid)` changes both metadata filter values and SHA-256 chunk IDs. Existing pre-8C owner-scoped vectors remain stored under `paper_id = external_id` and duplicate chunks would appear if old external-ID vectors and new UUID vectors coexist and both are queried without deduplication/backfill.
   - **Critical safety guard:** Query expansion during transition (`allowed_paper_ids` -> `{uuid, *known_owner_aliases}`) MUST be strictly bounded by caller ownership (`paper_identifiers` rows for `owner_id`) and enforce the `<=50` request cap on user-supplied `paper_ids` **before** expanding aliases.
3. **Neo4j (`_extract_graph`, `_write_graph`, `_query_graph`, `get_graph*`):**
   - Currently sets `paper_key = _scoped_graph_key(owner_id, "Paper", external_id)` and `p.paper_id = external_id`, `r.paper_id = external_id`. Also hashes unknown author keys using `metadata["id"]` (`line 416`) and `evidence_id` using `paper_id` (`line 529`).
   - Switching to `paper_uuid` creates new `:Paper` nodes (`key = _scoped_graph_key(owner_id, "Paper", str(paper_uuid))`).
   - If a user previously indexed a paper under `https://openalex.org/W123`, `get_graph()` will show any unbackfilled legacy `:Paper {paper_id: "https://openalex.org/W123"}` alongside newly indexed `:Paper {paper_id: "<uuid>"}` until backfilled or re-indexed. Dual-read matching in `_query_graph` / `get_graph_for_paper` prevents empty graph responses during transition, provided every matched node/edge still enforces `p.owner_id == owner_id AND n.owner_id == owner_id AND r.owner_id == owner_id`.
4. **Metadata extraction loss in `_normalize_openalex()` (`backend/pipeline.py:149–166`):**
   - `_normalize_openalex()` strips `work.get("ids")` and extra location URLs. Extracting identifiers via `extract_metadata_identifiers(work)` on the raw OpenAlex response (and preserving extracted identifiers / `ids` on normalized metadata) ensures `openalex`, `doi`, `pmid`, `pmcid`, and any cross-linked `arxiv` alias are captured together on initial resolution!

---

## 9. Risks and Unresolved Questions

| # | Risk / Open Question | Impact | Mitigation / Decision Needed |
|---|---|---|---|
| 1 | **Background ingestion auth lifetime vs Supabase status writes** | `ingest_paper()` runs inside FastAPI `BackgroundTasks`; user JWTs can expire before PDF download + LLM graph extraction finish. | Resolve/create `paper_uuid` and attach aliases **synchronously** inside `POST /api/papers/ingest` before queuing `BackgroundTasks`. Keep transitional ingestion status in SQLite keyed by `(owner_id, str(paper_uuid))` in Phase 8C (no `SUPABASE_SERVICE_ROLE_KEY` required in runtime). |
| 2 | **Atomic ingestion + Chroma/Neo4j seam mismatch** | If ingestion switches to `paper_uuid` while Chroma/Neo4j queries still expect external IDs (or vice versa), RAG & Graph silently return empty results. | Keep Chroma/Neo4j write key and read key aligned in every independently deployable subphase (`8C.2` keeps store key consistent until `8C.3` switches write+read atomically). |
| 3 | **Untyped bare strings submitted to `POST /api/papers/ingest` or `/api/paper`** | What if a client passes `W2626778328`, `10.48550/arXiv.1706.03762`, `https://openalex.org/W...`, `arxiv:1706.03762`, or an invalid string? | `parse_external_identifier()` handles all unambiguous forms and rejects ambiguous bare digits/junk cleanly with HTTP `400`/`422`. Note: `GET /api/paper?id=p3` (mock UI IDs) will return `404`/`422`. |
| 4 | **Frontend `ComparePage` & `PaperDetailsPage` ID mismatch before Phase 8E** | If `POST /api/rag/query` switches `citations[].paper_id` to `<uuid>` before Phase 8E updates `AppContext`, `+ Compare` adds `<uuid>` while `allPapers` holds `<openalex_url>`. | Either include `external_id` / `url` / `doi` on citation objects and accept both UUID + external IDs cleanly on `/api/paper` & `/api/graph/paper`, AND/OR document whether `citations[].paper_id` switches in `8C.3` while keeping `ComparePage` reconciliation in `8E` (note `PaperDetailsPage` `Open` works immediately once `GET /api/paper?id=<uuid>` works!). |
| 5 | **Owner-scoped PostgREST read queries need verified JWT** | `papers` & `paper_identifiers` RLS (`auth.uid() = owner_id`) requires a Bearer JWT even on read/lookup endpoints (`GET /api/paper`, `/api/rag/query`, `/api/graph/paper`, `/api/paper-status`). | Update `backend/main.py` auth dependency to return `(user_id, access_token)` from the already-verified `HTTPAuthorizationCredentials` and pass both explicitly through service boundaries. Never log `access_token`. |
| 6 | **Duplicate storage risk during transition if Chroma/Neo4j hold both external-ID and UUID copies** | Re-ingesting a paper indexed pre-8C creates new UUID-keyed chunks alongside old external-ID chunks unless cleaned/backfilled. | Deduplicate or prefer UUID-keyed chunks during dual-read (`paper_uuid` hits take precedence over legacy `external_id` hits when both exist) and schedule controlled Category-1 backfill. |
| 7 | **Unresolved question for approval before coding:** Should `8C.2` create `papers` rows solely on explicit resolution/ingestion (`POST /api/papers/resolve`, `POST /api/papers/ingest`), keeping `GET /api/paper?id=<external_id>` read-only (returning provider metadata annotated with `paper_id: null | <existing_uuid>` without auto-creating a `papers` row on browse)? | Auto-creating DB rows on passive `GET /api/paper` views would pollute a user's library before Save/Ingest. | **Recommended:** Keep `GET /api/paper` read-only (`lookup` existing owned alias if present, otherwise fetch provider metadata without writing to Postgres); persist only in `POST /api/papers/resolve` and `POST /api/papers/ingest`. |

---

## 10. Staged Phase 8C Implementation Plan

Scoped strictly to internal paper identity integration (**no workspace CRUD, no workspace authorization, no multi-hop RAG, no unrelated frontend rewrites**). Each subphase is independently testable and leaves every test green.

### Subphase 8C.1 — Auth Token Forwarding, Identifier Extraction Unification & Supabase Read Helper
- **Current behavior:** `get_current_user()` returns `str(user_id)` only (`main.py:86–107`). `paper_identity.py` has only `resolve_or_create_paper()` (no read-only lookup helper for `papers`/`paper_identifiers`). `pipeline.py` uses duplicate regex `_openalex_id`/`ARXIV_RE` and `_normalize_openalex()` discards `work["ids"]`.
- **Intended behavior:** Introduce an immutable verified caller context (`AuthenticatedCaller(user_id, access_token)`); add read-only owner-scoped PostgREST lookup helpers in `paper_identity.py` (`lookup_paper_by_uuid`, `lookup_papers_by_identifiers` using caller JWT + RLS, never returning another user's records); unify `pipeline.py` provider resolution & identifier extraction with `backend/identifiers.py` (`extract_identifiers_from_openalex`, `extract_identifiers_from_arxiv`, `parse_external_identifier`) while preserving `ids` on provider metadata.
- **Proposed changes:**
  - `backend/main.py`: Add `AuthenticatedCaller` dataclass + `get_authenticated_caller()` dependency; keep `get_current_user()` backwards-compatible if tests mock `get_current_user`! *(Note: `test_api.py` overrides or mocks auth/JWKS — verify `app.dependency_overrides` compatibility carefully so overriding `get_current_user` still works or update cleanly).*
  - `backend/paper_identity.py`: Add `StoredPaperRecord` dataclass, `get_owned_paper(access_token, paper_uuid) -> StoredPaperRecord | None`, and `lookup_paper_ids_by_identifiers(access_token, identifiers) -> dict[tuple[str, str], uuid.UUID]` (pure `GET` against `/rest/v1/papers` and `/rest/v1/paper_identifiers` with caller JWT + `select=...`, mapping `401/403`, `429/5xx`, network errors uniformly).
  - `backend/pipeline.py`: Preserve raw provider identifiers (`identifiers` / `ids`) inside `_normalize_openalex()` and `_arxiv_metadata()`, and replace ad-hoc parsing inside `get_paper_metadata()` to consult `parse_external_identifier()` cleanly without breaking existing `PaperNotFound` messages.
- **API contract changes:** None yet (pure internal helpers).
- **Test cases:**
  - Fake PostgREST unit tests for `get_owned_paper()` and `lookup_paper_ids_by_identifiers()` (found, not-found -> `None`, cross-user RLS invisibility, invalid UUID rejection, 401/503 error mapping).
  - `_normalize_openalex()` preserves `doi`, `openalex`, `pmid`, `pmcid` identifiers when present in `work["ids"]`.
  - Zero live-DB dependency in unit tests; fake transport matches existing `test_paper_identity.py` harness style.
- **Backward compatibility & rollback:** Additive helpers only; zero runtime route behavior changes; trivial revert.

### Subphase 8C.2 — Identity Resolution Endpoint (`POST /api/papers/resolve`) & UUID-Keyed Ingestion, Metadata, and Status Routes
- **Current behavior:** `POST /api/papers/ingest`, `/api/paper-status`, `/api/papers/{id}/status`, and `/api/paper` (`/api/papers/{id}`) fail with `404` if passed a UUID, write/read SQLite under external strings, split SQLite keys on redirect (`paper_id` vs `canonical_paper_id`), and never create rows in Postgres `public.papers`/`public.paper_identifiers`.
- **Intended behavior:**
  1. Add `POST /api/papers/resolve` (authenticated) accepting external identifier(s) + optional metadata hints, resolving/creating the owner's `paper_uuid` idempotently (`409` on `AliasConflictError`).
  2. Update `POST /api/papers/ingest` to accept either internal UUID or external ID:
     - If UUID: verify ownership via `get_owned_paper()`, use stored alias metadata (`paper_identifiers` / `papers`) for provider lookup (`404` if not owned).
     - If external ID: validate via `parse_external_identifier()`, fetch provider metadata, extract all aliases (`extract_metadata_identifiers`), call `resolve_or_create_paper(access_token=...)` **synchronously** before queuing `ingest_paper()`.
     - Queue `ingest_paper(owner_id, str(paper_uuid), provider_metadata=..., storage_paper_id=...)` and key SQLite `paper_statuses` strictly under `(owner_id, str(paper_uuid))`.
     - Return `paper_id = str(paper_uuid)` and `canonical_paper_id = str(paper_uuid)` (plus `external_id` and `identifiers[]`).
  3. Update `GET /api/paper-status` & `GET /api/papers/{id}/status` to accept UUID or external ID (`parse_external_identifier()` -> read-only lookup via `lookup_paper_ids_by_identifiers()`, fallback to transitional `(owner_id, external_id)` SQLite check if unmigrated; return `status="discovered"` if unseen, **never creating `papers` rows**).
  4. Update `GET /api/paper` & `GET /api/papers/{id}`: if UUID, return owner's paper DTO (`id = str(paper_uuid)`, `404` if missing/foreign); if external ID, stay read-only against provider metadata and annotate optional `paper_id` UUID if already owned in `paper_identifiers`.
  - *Store safety seam between 8C.2 and 8C.3:* Until Subphase 8C.3 lands, `ingest_paper()` passes `storage_paper_id = canonical_external_id` explicitly to `_chunks()`, `_index_chunks()`, and `_write_graph()`, while writing `paper_statuses` cleanly under `str(paper_uuid)`. That guarantees Chroma & Neo4j writes and reads stay 100% consistent if deployed or tested right after 8C.2.
- **API contract changes:**
  - New private endpoint: `POST /api/papers/resolve`.
  - Additive fields & UUID support on `/api/papers/ingest` (`paper_id` & `canonical_paper_id` return UUID; `external_id` & `identifiers` added), `/api/paper-status`, `/api/papers/{id}/status`, `/api/paper`, `/api/papers/{id}`. HTTP `409` returned on `AliasConflictError`.
- **Test cases:**
  - `POST /api/papers/resolve`: DOI/OpenAlex/arXiv resolution, multi-alias convergence, idempotency, User A vs User B distinct UUIDs, `409` on alias conflict, `401` unauthenticated, `422` invalid/ambiguous numeric ID.
  - `POST /api/papers/ingest`: ingests by DOI, OpenAlex URL, `W...`, `arxiv:...`, or previously resolved internal UUID; SQLite status keyed by `(user_id, paper_uuid)`; provider still called with external ID (never UUID!); returns `canonical_paper_id == paper_uuid`.
  - `GET /api/paper?id=<uuid>` succeeds for owner, returns `404` for User B; `GET /api/paper-status` works for both UUID and external alias.
- **Backward compatibility & rollback:** `SearchPage.tsx` continues polling `canonical_paper_id || id` automatically (`paper_uuid`). Reverting router changes restores external-ID status writes; existing SQLite rows remain untouched.

### Subphase 8C.3 — Internal-UUID Vector (ChromaDB) & Graph (Neo4j) Writes and Alias-Aware Retrieval
- **Current behavior:** `_chunks()`, `abstract_only` chunking, `_index_chunks()`, `_extract_graph()`, `_write_graph()`, `_query_chunks()`, `_query_graph()`, `get_paper_chunks()`, and `get_graph_for_paper()` read/write `paper_id` using external provider strings.
- **Intended behavior:**
  - Remove the transitional `storage_paper_id` external override: all new Chroma chunks store `metadata["paper_id"] = str(paper_uuid)` (alongside external `"doi"` and `"source_url"`) and hash chunk IDs with `str(paper_uuid)`.
  - All new Neo4j `:Paper` nodes use `key = _scoped_graph_key(owner_id, "Paper", str(paper_uuid))`, `p.paper_id = str(paper_uuid)`, and `r.paper_id = str(paper_uuid)` (with external `doi` & `source_url` preserved on `:Paper`), and `_extract_graph()` fallback author keys + `evidence_id` hash use `str(paper_uuid)`.
  - Read/query paths (`POST /api/rag/query`, `POST /api/chat`, `GET /api/papers/{id}/chunks`, `GET /api/graph/paper`, `GET /api/graph/paper/{id}`) accept mixed internal UUIDs and external IDs in `paper_id` / `paper_ids`:
    1. Enforce max-50 limit on incoming `paper_ids` **before** internal expansion.
    2. Validate each ID via `parse_external_identifier()`.
    3. Resolve owned external IDs -> `paper_uuid` via `lookup_paper_ids_by_identifiers()`, and optionally gather that owner's known legacy external aliases (`external_aliases_by_uuid`) solely for dual-read compatibility during transition (deduplicating hits with UUID records preferred over legacy external hits, and strictly filtering `owner_id == owner_id`).
    4. Empty resolved/allowed scope **still executes zero embedding/Chroma/Neo4j calls**.
  - RAG citations and Graph `:Paper` nodes return `paper_id` / `paperId = str(paper_uuid)` (for UUID-indexed records) plus `doi` and `sourceUrl`.
- **API contract changes:** `/api/rag/query`, `/api/chat`, `/api/papers/{id}/chunks`, `/api/graph/paper*` seamlessly accept both internal UUIDs and external IDs; citations and newly created `:Paper` nodes emit canonical UUIDs in `paper_id` / `paperId`.
- **Test cases:**
  - Chroma write/query unit tests proving `metadata["paper_id"] == str(paper_uuid)`, external `doi`/`source_url` preserved, User A vs User B isolation on identical external DOI, empty scope makes zero Chroma/embedding calls.
  - Neo4j write/query unit tests proving `p.paper_id == str(paper_uuid)`, `r.paper_id == str(paper_uuid)`, `_scoped_graph_key(owner_id, "Paper", str(paper_uuid))`, external metadata preserved, zero ownerless leakage, empty scope makes zero driver calls.
  - Mixed `paper_ids` (UUID + DOI + OpenAlex + unknown external ID) in `/api/rag/query` & `/api/chat`, `>50` cap enforcement before alias expansion, invalid/foreign UUID isolation.
- **Backward compatibility & rollback:** Dual-read compatibility ensures pre-8C owner-scoped vectors/nodes remain queryable without re-ingestion. Rolling back read expansion restores prior behavior without deleting store records.

### Subphase 8C.4 — Owner-Scoped Backfill Tooling, Cross-Store Verification & Pre-8E Alignment
- **Current behavior:** Pre-8C owner-scoped records in `status.sqlite3`, ChromaDB, and Neo4j are keyed by external ID; pre-Phase-5 ownerless records exist without `owner_id` and must stay untouched.
- **Intended behavior:**
  - Add a non-destructive, `--dry-run` default CLI/script (e.g., `backend/backfill_paper_uuids.py`) that inspects Category-1 owner-scoped SQLite `paper_statuses` (where `owner_id` is a valid UUID and `paper_id` is an external ID), resolves canonical `paper_uuid` (using an explicit admin/migration session or per-owner verified token / dedicated offline DB credential — never runtime hardcoded), copies status/Chroma metadata/Neo4j `:Paper` nodes idempotently without modifying Category-2 ownerless rows.
  - Run comprehensive mock + contract verification across all API, SQLite, Chroma, Neo4j, and frontend payload fixtures (`frontend build` + `node --test` + `pytest`).
- **API contract changes:** None.
- **Test cases:** Dry-run vs apply tests proving Category-1 owner-scoped records migrate idempotently without duplicate papers while Category-2 ownerless rows remain completely ignored and untouched.

---

## 11. Exact Proposed Files to Modify in Each Subphase

| Subphase | Exact Files Proposed for Modification / Creation | Scope Summary |
|---|---|---|
| **8C.1** | `backend/main.py`, `backend/paper_identity.py`, `backend/pipeline.py`, `backend/tests/test_paper_identity.py`, `backend/tests/test_pipeline.py` *(read/helper unit tests)* | Add `AuthenticatedCaller`, PostgREST read-only `get_owned_paper` / `lookup_paper_ids_by_identifiers`, preserve full external IDs in `_normalize_openalex` & unify with `identifiers.py` |
| **8C.2** | `backend/main.py`, `backend/pipeline.py`, `backend/tests/test_api.py`, `backend/tests/test_pipeline.py` | Add `POST /api/papers/resolve`, synchronous UUID resolution in `POST /api/papers/ingest`, UUID-keyed SQLite status, dual UUID/external handling on `/api/paper` and status routes |
| **8C.3** | `backend/pipeline.py`, `backend/main.py`, `backend/tests/test_pipeline.py`, `backend/tests/test_api.py` | Switch ChromaDB & Neo4j writes to `paper_uuid`, alias-aware owner-scoped read/retrieval across RAG, chunks, and graph routes, 50-ID cap pre-expansion |
| **8C.4** | `backend/backfill_paper_uuids.py` *(new)*, `backend/tests/test_backfill_paper_uuids.py` *(new)*, `docs/PHASE_8C_INTERNAL_PAPER_IDENTITY_INTEGRATION_AUDIT.md` *(reference update only if needed)* | Non-destructive dry-run Category-1 backfill & strict Category-2 ownerless exclusion tests |

*(Out of scope for Phase 8C: `supabase/migrations/*`, React components/UI files reserved for Phase 8E, workspace CRUD tables `workspaces` / `workspace_papers` reserved for Phase 9+.)*

---

## 12. Testing and Acceptance Criteria

### Required Test Coverage
1. **Normalization & Multi-Alias Resolution:** DOI, OpenAlex (`W...` / URL), arXiv (versioned/unversioned), PMID/PMCID/ISBN normalized once via `backend/identifiers.py` and resolved to one internal UUID.
2. **Idempotent Ingestion:** Re-ingesting via OpenAlex URL, then DOI, then internal UUID hits the same `paper_uuid` without creating duplicate `papers` rows, duplicate SQLite rows, or duplicate `:Paper` nodes.
3. **Owner Isolation:** User A and User B ingesting identical DOI/OpenAlex IDs produce distinct `uuid_a != uuid_b`; User A cannot inspect User B's `/api/paper?id=<uuid_b>`, status, chunks, RAG citations, or graph nodes.
4. **Provider Boundary Enforcement:** Mock OpenAlex/arXiv network layers assert external APIs **only** receive external identifiers (`W...`, `10.*`, `arxiv:...`) and **never** receive internal UUIDs; internal UUIDs are rejected with `404` if not owned.
5. **ChromaDB & Neo4j Internal UUID Preservation:** Fake/in-memory stores verify chunk `metadata["paper_id"] == str(paper_uuid)`, `:Paper.paper_id == str(paper_uuid)`, `:Paper.key == _scoped_graph_key(owner_id, "Paper", str(paper_uuid))`, `r.paper_id == str(paper_uuid)`, and external `doi`/`source_url` remain intact.
6. **Conflict & Error Handling:** Multi-paper alias conflicts return HTTP `409 Conflict`; invalid/ambiguous identifiers return `400`/`422`; unauthenticated requests return `401`.
7. **Frontend Compatibility Verification:** Backend payloads still satisfy `src/services/api.ts` contracts (`canonical_paper_id`, `citations[].doi/url`, `PaperDetails` schema, graph `paperId`) and existing `npm run build` + `node --test` suites pass with zero regressions.
8. **Category-2 Exclusion:** Legacy ownerless SQLite/Chroma/Neo4j fixtures remain untouched and unreturned by every endpoint and backfill run.

### Phase 8C Completion Acceptance Gate
Phase 8C is complete only when:
- All backend tests (`pytest`, including existing unit tests + new Phase 8C API/pipeline/identity tests) pass with zero failures or weakened assertions.
- Live PostgreSQL integration suite (`REQUIRE_LIVE_IDENTITY_TESTS=1 pytest -v backend/tests/test_paper_identity.py`) continues passing `16 passed, 0 skipped`.
- `npm run build`, `npm run lint` (`0` errors), and `node --test` isolation checks pass.
- Git diff confirms no unintended schema mutations, no service-role secret leaks, and no workspace/multi-hop/UI scope creep.
