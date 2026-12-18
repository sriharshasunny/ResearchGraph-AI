# ResearchGraph AI — Staging Operations & Verification Runbook

> **Safety Rule:** Never run this runbook against production credentials or shared production databases. All live staging tests require an explicit allowlisted non-production Supabase project (`RG_STAGING_PROJECT_ALLOWLIST`) and tagged workspace names (`Stage-10B-*`).

## 1. Staging Environment Preflight & Mandatory Allowlist Lock

```bash
export APP_ENV=staging
export RG_STAGING_CONFIRMED=1
export RG_REQUIRE_STAGING_ALLOWLIST=1
export RG_STAGING_PROJECT_ALLOWLIST=<your-staging-supabase-project-ref>
python -m backend.staging_preflight --require-live
```

Verify:
- `environment_classification` is `staging` (never `production`).
- `staging_target_identity.verified_non_production` is `true`:
  - `RG_STAGING_PROJECT_ALLOWLIST` is non-empty and matches `TEST_SUPABASE_URL` project ref.
  - Known production project refs (`_DEFAULT_PRODUCTION_SUPABASE_REFS` / `RG_DISALLOWED_PRODUCTION_REFS`) are automatically rejected even if listed in the allowlist.
  - `TEST_POSTGRES_DSN` host/user matches the `TEST_SUPABASE_URL` staging project ref.
- All required service configuration blocks report `READY` with zero exposed secrets and zero blockers (command exits non-zero if any blocker remains).

## 2. Supabase Migration Order & Read-Only SQL Verification

Apply all 6 migrations strictly in chronological order against the staging database:
1. `20261125171558_unified_research_data_model.sql`
2. `20261125171721_restrict_authenticated_table_privileges.sql`
3. `20261126000001_resolve_or_create_paper_rpc.sql`
4. `20261205000001_workspace_organizer_cloud_persistence.sql`
5. `20261206000001_private_pdf_upload_storage.sql`
6. `20261207000001_research_workflow_deliverables.sql`

Then run the read-only verification script `supabase/verification/verify_full_staging_schema.sql` (plus companion per-phase scripts under `supabase/verification/`):
- **CHECK 1 (`CHECK_1_TABLES_AND_RLS`):** All 11 tables (including `paper_ingestion_status`) exist and have `rls_enabled = true` (`PASS`).
- **CHECK 2 (`CHECK_2_NO_ANON_PRIVS`) & CHECK 2B (`CHECK_2B_AUTHENTICATED_PRIVS`):** Anonymous role `anon` has 0 privileges across all 11 tables, and `authenticated` holds exact expected least-privilege grants (no `TRUNCATE`; immutable `workspace_chat_messages` grants `SELECT, INSERT, DELETE` without `UPDATE` so messages cannot be edited in-place while owner/session cascade deletes remain supported) (`PASS`).
- **CHECK 3 (`CHECK_3_RESOLVE_OR_CREATE_PAPER_RPC`):** `public.resolve_or_create_paper(jsonb, jsonb)` exists as `SECURITY INVOKER` (`prosecdef = false`), `authenticated` has `EXECUTE`, `anon` does not (`PASS`).
- **CHECK 4 (`CHECK_4_PAPER_ASSETS_COLUMNS`):** All 16 expected columns on `public.paper_assets` exist (`PASS`).
- **CHECK 5 (`CHECK_5_PRIVATE_BUCKET`):** `research-papers` bucket exists (`FAIL` if missing), `public = false`, `file_size_limit = 41943040`, `allowed_mime_types = {application/pdf}` (`PASS`).
- **CHECK 6 (`CHECK_6_STORAGE_POLICIES`):** `research_papers_select_own`, `research_papers_insert_own`, `research_papers_delete_own` exist on `storage.objects`, target `authenticated` only (excluding `anon`/`public`), and enforce `auth.uid()` owner-scoped `USING` / `WITH CHECK` conditions (`FAIL` if missing/insecure, `WARNING` if traversal/extension sub-guards differ).
- **CHECK 7 (`CHECK_7_TABLE_RLS_POLICIES`):** Owner-scoped RLS policies exist across all user-owned public tables (`PASS`).

## 3. Liveness vs. Readiness Verification

```bash
curl -i https://<staging-api-host>/api/health/live
curl -i https://<staging-api-host>/api/health/ready
```

- `/api/health/live` confirms only that the FastAPI process is alive (`200 ok`) with zero external network calls.
- `/api/health/ready` validates runtime configuration plus separated live checks for `supabase_auth` (JWKS), `supabase_postgrest` (`/rest/v1/`), `chromadb` (`heartbeat` / metadata check), `neo4j` (`verify_connectivity()`), and honest `private_uploads` (`supabase_schema` + `private_storage`). When `anon` keys encounter `42501` RLS or private-bucket `404` boundaries, `private_uploads.available` remains `false` with `partially_available=true`; definite schema/public-bucket defects or `PRIVATE_UPLOADS_REQUIRED=true` return `503 not_ready`.
- **Reminder:** `200 ready` does **not** spend LLM/embedding quota and does **not** prove end-to-end authentication, ingestion, or upload behavior. Complete Sections 4–7 below before declaring staging ready.

## 4. Explicit Embedding, LLM, ChromaDB & Neo4j Smoke Tests

Run live AI provider verification explicitly (never inside readiness probes):
```bash
python -m backend.staging_preflight --smoke-ai
```
Or via operator-authorized API when `RG_DIAGNOSTICS_ENABLED=true` and operator UUID is in `RG_OPERATOR_USER_IDS`:
```bash
curl -X POST https://<staging-api-host>/api/diagnostics/smoke-ai \
  -H "Authorization: Bearer $TEST_SUPABASE_USER_A_JWT"
```
Confirm (`GEMINI_LLM_MODEL=gemini-3.1-flash-lite`, `GEMINI_EMBEDDING_MODEL=gemini-embedding-001`, `GEMINI_EMBEDDING_DIMENSION=768`, `max_retries=0`; never send confidential private PDFs through an unpaid Gemini API tier):
- `embeddings.available == true` with valid `document_dimension == 768` and `query_dimension == 768` and bounded latency.
- `llm.available == true` (`model == "gemini-3.1-flash-lite"`) with non-empty completion.
- `/api/health/ready` reports `services.chromadb.available == true` (in `cloud` or `http` mode, not ephemeral local storage) and `services.neo4j.available == true`.

## 5. Private PDF Upload, Ingestion, RAG & Graph Smoke Test

1. Sign in as Staging User A and create workspace `Stage-10B-<run_tag>`.
2. Upload a valid `<40 MB` academic PDF via `POST /api/workspaces/{ws}/papers/upload` into a folder.
3. Poll `GET /api/workspaces/{ws}/papers/{paper}/asset` until `processing_status == "indexed"` and `published_generation_id` is populated.
4. Stream the private PDF via `GET /api/workspaces/{ws}/papers/{paper}/pdf` and confirm valid `%PDF-` bytes.
5. Run a grounded RAG query via `POST /api/rag/query`, inspect chunk `[S#]` citations and Neo4j evidence edges via `GET /api/graph/paper?paper_id={paper}`, generate a Literature Review and Research Gap Analysis, and persist via `POST /api/workflows/deliverables`.

## 6. Two-User Isolation & Automated Integration Suite

Export staging environment variables (`TEST_SUPABASE_URL`, `TEST_SUPABASE_PUBLISHABLE_KEY`, `TEST_SUPABASE_USER_A_JWT`, `TEST_SUPABASE_USER_B_JWT`, `TEST_POSTGRES_DSN`, `TEST_NEO4J_URI`, `TEST_NEO4J_USER`, `TEST_NEO4J_PASSWORD`, `GEMINI_API_KEY`, `CHROMA_*`, `RG_STAGING_PROJECT_ALLOWLIST`), then execute the full suite:

```bash
RG_STAGING_CONFIRMED=1 RG_REQUIRE_STAGING_ALLOWLIST=1 RG_STRICT_LIVE_TESTS=1 REQUIRE_LIVE_IDENTITY_TESTS=1 \
  python -m pytest backend/tests/integration/ backend/tests/test_paper_identity.py backend/tests/test_private_assets.py backend/tests/test_graph_phase9b.py -q -rs
```

Confirm as User B that User A's workspace, paper, signed PDF stream, vector retrieval, Neo4j graph nodes, chat sessions, and saved deliverables all fail closed (`404`) without leaking titles, passages, or Storage paths.

## 7. Failure Recovery & Real-Paper Evaluation

1. Temporarily point `TEST_NEO4J_URI` to an unreachable address in an isolated worker check; verify `/api/health/ready` reports Neo4j failure accurately (`503` when `NEO4J_REQUIRED=true`) while vector-only RAG degradation paths work cleanly when Neo4j is optional.
2. Restore connectivity and run `python -m backend.reconciler --once` to reclaim stale partial generations.
3. Stage open-access PDFs declared in `backend/evaluation/corpus_manifest.json` locally and execute `python -m backend.evaluation.run_real_eval`.

## 8. Tagged Staging Cleanup & Formal Go/No-Go Gate

Delete only the `Stage-10B-*` workspace, its uploaded `paper_assets`, and test Neo4j/Chroma entries matching that `run_tag`. Never purge pre-existing staging/production records. Then evaluate the formal gate:
```bash
python -m backend.staging_gate --execute
```
