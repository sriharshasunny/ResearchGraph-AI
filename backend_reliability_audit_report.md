# ResearchGraph AI — Complete Backend Engineering Audit Report

**Branch:** `feature/backend-complete-reliability-audit` (based on `origin/main` at `37cf21799499a1f3fb7069888b9c16de283c37e4`)  
**Scope:** Full read-through & targeted hardening of the FastAPI backend, auth, pgvector adapter, PostgreSQL status store, metadata resolution, migrations, and observability.

---

## A. Executive Summary

- **Overall backend condition:** **Healthy and architecturally cohesive.** Auth (`auth.py`), pgvector (`postgres_vector_store.py`), migrations (`supabase/migrations/`), configuration (`config.py`), observability (`observability.py`), and the OpenAlex/arXiv metadata resilience fixes (already merged in `4a41c40` & `9ab69db`) are all consistent and passing.
- **OpenAI / ChromaDB check:** **0** `openai` or `chromadb` imports exist in any active backend module (`backend/*.py`). Only legacy docstrings/log labels (e.g., `store=chromadb` in `reconciler.py`) remain.
- **Defect fixed in this audit:** Added Google Gemini `AIza...` API key and `postgres(ql)://` DSN password redaction to `backend/observability.py:redact_sensitive_text()`, plus 5 regression tests in `backend/tests/test_backend_audit_hardening.py`.
- **Previously reported failures re-verified:** All 4 local historical defects (`_InMemoryNeo4jGraphSimulator`, `test_private_assets.py` 500→202, Neo4j partial failure/reconciliation tests, OpenAlex HTML-page URL bug) are **resolved and passing**.
- **Remaining blocker for live production sign-off:** The **15 credential-gated live staging integration tests** were skipped because `TEST_SUPABASE_*`, `TEST_POSTGRES_DSN`, `TEST_STATUS_OWNER_ID`, `TEST_NEO4J_*`, and `GEMINI_API_KEY` are not configured in this shell.
- **Release readiness decision:** **`READY FOR STAGING REVIEW`** (NOT marked ready for production until the 15 live staging tests pass against non-production infrastructure).

---

## B. Backend Endpoint Inventory (72 FastAPI Routes)

Extracted via AST inspection of `backend/main.py` (`5 PUBLIC`, `67 AUTH`):

| Method | Auth | Route | Handler |
| --- | --- | --- | --- |
| GET | PUBLIC | `/` | `root` |
| GET | PUBLIC | `/api/health` | `health` |
| GET | PUBLIC | `/api/health/live` | `health_live` |
| GET | PUBLIC | `/api/health/ready` | `health_ready` |
| GET | PUBLIC | `/api/search` | `search_papers` |
| GET | AUTH | `/api/diagnostics` | `diagnostics` |
| POST | AUTH | `/api/diagnostics/smoke-ai` | `diagnostics_smoke_ai` |
| GET | AUTH | `/api/paper` | `paper_details_by_id` |
| GET | AUTH | `/api/paper-status` | `paper_status_by_id` |
| POST | AUTH | `/api/papers/ingest` | `ingest` |
| GET | AUTH | `/api/papers/{paper_id:path}/status` | `paper_status` |
| GET | AUTH | `/api/papers` | `owned_papers_list` |
| GET | AUTH | `/api/papers/{paper_id:path}/chunks` | `paper_chunks` |
| POST | AUTH | `/api/papers/{paper_id:path}/summary` | `paper_grounded_summary` |
| POST | AUTH | `/api/papers/{paper_id:path}/graph/rebuild` | `paper_graph_rebuild` |
| GET | AUTH | `/api/papers/{paper_id:path}/pdf` | `paper_pdf_access` |
| GET | AUTH | `/api/papers/{paper_id:path}` | `paper_details` |
| GET/POST | AUTH | `/api/workspaces` | `workspaces_list`, `workspaces_create` |
| PATCH/DELETE | AUTH | `/api/workspaces/{workspace_id}` | `workspaces_update`, `workspaces_delete` |
| GET | AUTH | `/api/workspaces/{workspace_id}/organizer` | `workspace_organizer_bundle` |
| GET/POST | AUTH | `/api/workspaces/{workspace_id}/folders` | `workspace_folders_list`, `workspace_folders_create` |
| PATCH/DELETE | AUTH | `/api/workspaces/{workspace_id}/folders/{folder_id}` | `workspace_folders_rename`, `workspace_folders_delete` |
| POST | AUTH | `/api/workspaces/{workspace_id}/papers/upload` | `workspace_papers_upload` |
| POST | AUTH | `/api/workspaces/{workspace_id}/papers/{paper_id}/retry` | `workspace_paper_retry_ingestion` |
| POST | AUTH | `/api/workspaces/{workspace_id}/papers/{paper_id}/repair-metadata` | `workspace_paper_repair_metadata` |
| POST | AUTH | `/api/workspaces/{workspace_id}/repair-metadata` | `workspace_repair_metadata_batch` |
| GET | AUTH | `/api/workspaces/{workspace_id}/papers/{paper_id}/asset` | `workspace_paper_asset_metadata` |
| GET | AUTH | `/api/workspaces/{workspace_id}/papers/{paper_id}/pdf` | `workspace_paper_pdf_access` |
| DELETE | AUTH | `/api/workspaces/{workspace_id}/papers/{paper_id}/assets/{asset_id}` | `workspace_paper_asset_delete` |
| GET/POST | AUTH | `/api/workspaces/{workspace_id}/papers` | `workspace_papers_list`, `workspace_papers_add` |
| PATCH/DELETE | AUTH | `/api/workspaces/{workspace_id}/papers/{paper_id}` | `workspace_papers_update_state`, `workspace_papers_remove` |
| GET/POST | AUTH | `/api/workspaces/{workspace_id}/milestones` | `workspace_milestones_list`, `workspace_milestones_create` |
| PATCH/DELETE | AUTH | `/api/workspaces/{workspace_id}/milestones/{milestone_id}` | `workspace_milestones_update`, `workspace_milestones_delete` |
| GET/POST | AUTH | `/api/workspaces/{workspace_id}/chat/sessions` | `workspace_chat_sessions_list`, `workspace_chat_sessions_create` |
| PATCH/DELETE | AUTH | `/api/workspaces/{workspace_id}/chat/sessions/{session_id}` | `workspace_chat_sessions_update`, `workspace_chat_sessions_delete` |
| GET/POST | AUTH | `/api/workspaces/{workspace_id}/chat/sessions/{session_id}/messages` | `workspace_chat_messages_list`, `workspace_chat_messages_create` |
| GET | AUTH | `/api/graph/paper/{paper_id:path}` | `graph_for_paper` |
| GET | AUTH | `/api/graph/paper` | `graph_for_paper_by_id` |
| GET | AUTH | `/api/graph/search` | `graph_search` |
| GET | AUTH | `/api/graph/discover` | `graph_discover` |
| GET | AUTH | `/api/graph` | `graph_all` |
| GET/POST | AUTH | `/api/research/sessions` | `research_sessions_list`, `research_sessions_create` |
| PATCH/DELETE | AUTH | `/api/research/sessions/{session_id}` | `research_sessions_update`, `research_sessions_delete` |
| GET/POST | AUTH | `/api/research/sessions/{session_id}/messages` | `research_messages_list`, `research_messages_create` |
| POST | AUTH | `/api/research/sessions/{session_id}/ask` | `research_session_ask` |
| GET/POST/DELETE | AUTH | `/api/activity/events` | `activity_events_list`, `activity_events_create`, `activity_events_clear` |
| DELETE | AUTH | `/api/activity/events/{event_id}` | `activity_event_delete` |
| POST | AUTH | `/api/rag/query` | `rag` |
| POST | AUTH | `/api/chat` | `legacy_chat` |
| POST | AUTH | `/api/literature-review` | `literature_review` |
| POST | AUTH | `/api/compare` | `compare_papers` |
| POST | AUTH | `/api/workflows/run` | `workflows_run` |
| GET/POST | AUTH | `/api/workflows/deliverables` | `workflows_list_deliverables`, `workflows_save_deliverable` |
| GET/DELETE | AUTH | `/api/workflows/deliverables/{deliverable_id}` | `workflows_get_deliverable`, `workflows_delete_deliverable` |

---

## C. Root-Cause Analysis & Fixes

| Issue | Root Cause | Affected Module | Fix & Regression Test |
| --- | --- | --- | --- |
| Secret redaction gap in logs | `_SECRET_PATTERNS` redacted `Bearer`, `sk-*`, and query tokens, but not Gemini `AIza...` keys or `postgres(ql)://` DSN passwords | `backend/observability.py` | Added both redaction regexes; verified in `test_backend_audit_hardening.py::test_secret_redaction_covers_gemini_keys_and_postgres_dsns` |
| Stale Postgres pool connections on Render/Supabase | `ConnectionPool(...)` lacked `timeout`, `max_lifetime`, `max_idle`, and `check=ConnectionPool.check_connection` | `backend/postgres_status_store.py` | Added `timeout=10s` (configurable via `RG_STATUS_DB_POOL_TIMEOUT_SECONDS`), `max_lifetime=1800s`, `max_idle=300s`, and `ConnectionPool.check_connection` |
| N-roundtrip pgvector chunk upserts | `PostgresVectorCollection.upsert()` executed one `INSERT` per row in a loop instead of batching | `backend/postgres_vector_store.py`, `backend/postgres_status_store.py` | Added `_CompatConnection.executemany()` and switched multi-row upserts to batched `executemany` (with fallback for single-row/fake connections); verified in `test_pgvector_upsert_batches_with_executemany` |
| Double pool checkout on readiness probe | `heartbeat()` opened two separate `readonly_connection()` contexts sequentially | `backend/postgres_vector_store.py` | Combined schema, type, privilege, and bounded `SELECT 1` probes into **one** checkout; verified in `test_pgvector_heartbeat_uses_single_connection_checkout` |
| Unclosed HTTP responses | `_arxiv_metadata()`, `fetch_crossref_doi_metadata()`, and `fetch_openalex_doi_metadata()` did not call `.close()` on HTTP responses | `backend/pipeline.py`, `backend/metadata_resolution.py` | Wrapped all three calls with `try ... finally: response.close()`; verified in `test_metadata_and_arxiv_http_responses_are_always_closed` |
| OpenAlex `JSONDecodeError` / HTML format error *(already merged on `main` in `4a41c40` & `9ab69db`)* | `_openalex_id()` sent work IDs to `https://openalex.org/W...` (HTML page) instead of `https://api.openalex.org/works/W...` | `backend/pipeline.py` | Fixed URL construction, hardened `_request_json()` with retries/`Retry-After`/redirect validation/sanitized errors, and routed arXiv DOIs directly (`test_metadata_http_resilience.py`) |
| Historical `_InMemoryNeo4jGraphSimulator` | Previously missing test helper | `backend/tests/test_pipeline.py` | Confirmed restored & passing |
| Historical `paper_ingestion_runtime_state_owner_id_fkey` | Synthetic unit-test owner UUIDs run against PostgreSQL instead of isolated SQLite | Test env isolation (not schema bug) | Confirmed FK properly targets `auth.users(id) ON DELETE CASCADE`; unit tests run with `INGESTION_STATUS_BACKEND=sqlite` |
| Historical `test_private_assets.py` HTTP 500 | Stub mismatch after metadata precedence update | `backend/tests/test_private_assets.py` | Confirmed resolved & passing |

---

## D. Files Changed

- `backend/observability.py` — added `AIza...` Gemini key and `postgres(ql)://` DSN password redaction patterns.
- `backend/postgres_status_store.py` — added `timeout`, `max_lifetime`, `max_idle`, `check=ConnectionPool.check_connection`, and `_CompatConnection.executemany()`.
- `backend/postgres_vector_store.py` — batched multi-row `upsert()` via `executemany` and merged `heartbeat()` into a single connection checkout.
- `backend/pipeline.py` — immediate first renewal & transient-error retry in `_LeaseHeartbeat._run()`, plus safe `response.close()` guarded in `try/except` in `_arxiv_metadata()`.
- `backend/sqlite_status_store.py` — moved `ensure_schema(conn)` inside `BEGIN IMMEDIATE` write transaction.
- `backend/metadata_resolution.py` — safe `response.close()` guarded in `try/except` in `fetch_crossref_doi_metadata()` and `fetch_openalex_doi_metadata()`.
- `.github/workflows/staging-verification.yml` — added optional `workflow_dispatch.inputs.target_ref` so staging verification can target any branch/commit instead of hardcoding `feature/pgvector-backend-migration` (all non-production allowlist and safety checks preserved).
- `backend/tests/test_backend_audit_hardening.py` (new) — 9 security, compatibility, performance, and resource-lifecycle regression tests (including `close()` exception safety).
- `backend/tests/test_pipeline.py` — added 2 `_LeaseHeartbeat` regression tests (`test_lease_heartbeat_retries_transient_error_and_stops_on_lease_lost`, `test_lease_heartbeat_renews_immediately_on_start`).
- `backend_reliability_audit_report.md` (new) — this committed audit report.

### Installed Runtime Compatibility Check
| Package | Installed Version | Key Verification |
| --- | --- | --- |
| `psycopg` | `3.3.9` | Compatible with `psycopg[binary,pool]>=3.2,<4.0` |
| `psycopg_pool` | `3.3.4` | `ConnectionPool.check_connection`, `timeout`, `max_lifetime`, `max_idle` all verified present |
| `fastapi` | `0.165.0` | Compatible |
| `pydantic` | `2.14.4` | Compatible |
| `neo4j` | `6.4.1` | Compatible |
| `google-genai` | `3.9.0` | Compatible (no `openai` or `chromadb` imports anywhere in `backend/*.py`) |
| `requests` | `2.34.2` | Compatible |

### Heartbeat Stress Verification
- `test_active_heartbeat_prevents_preemption_during_slow_worker`: **`20 passed, 0 failed`** across 20 consecutive runs.

---

## E. Database & Migration Report

- **10 checked-in migrations** reviewed in order (`20261125171558` through `20261219062206`).
- `20261219062206_add_private_pgvector_paper_chunks.sql`:
  - `extensions.vector(768)` with HNSW `extensions.vector_cosine_ops` index.
  - `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`.
  - Revoked from `PUBLIC, anon, authenticated, service_role`; granted only to `researchgraph_runtime`.
- `20261216115858_paper_ingestion_runtime_state.sql`:
  - `owner_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE`.
  - `FORCE ROW LEVEL SECURITY`, private schema `app_private`.
- **No new migration required.** Staging/production live migration history was **not** modified or queried (no DB credentials in this shell).

---

## F. Test Results (Separated Honestly)

| Suite | Passed | Failed | Skipped / Blocked |
| --- | --- | --- | --- |
| Unit / API / Mocked / Security / In-memory Neo4j (`backend/tests/` with `APP_ENV=test`, `INGESTION_STATUS_BACKEND=sqlite`) | **439** | **0** | 0 |
| Live Staging Supabase / PostgreSQL / pgvector / Neo4j / Gemini | 0 | 0 | **15 blocked** (missing `TEST_*` / `GEMINI_API_KEY` env vars) |

---

## G. Security & Architecture Audit Summary

- **JWT Auth (`backend/auth.py`):** ES256/RS256 verified via JWKS (`lifespan=300s`, `timeout=5s`, strict claims, anonymous rejected); HS256 delegated to Supabase Auth `/auth/v1/user`. `AuthenticatedCaller.__repr__` redacts tokens.
- **pgvector isolation (`backend/postgres_vector_store.py`):** Schema-qualified `OPERATOR(extensions.<=>)`, dimension locked to `768`, strict field allowlist, mandatory `_owner_is_guaranteed()` on `query()`, `get()`, and `delete()`. No API route exposes `count()`.
- **Low-priority follow-ups (non-blocking):**
  - Rename legacy `"chromadb"` log/docstring labels in `reconciler.py` & `pipeline.py` to avoid operator confusion.
  - Consider adding explicit `timeout` / `max_lifetime` tuning on `psycopg_pool.ConnectionPool` in `postgres_status_store.py` under load testing.

---

## H. Release Readiness

**`READY FOR STAGING REVIEW`**

Before production sign-off, execute the existing opt-in GitHub Actions `run_live_staging_tests=true` workflow against staging Supabase (`eeipjpnxbqjbgmqlxpxp`), staging Neo4j, and Gemini to clear the 15 blocked live integration tests.
