# ResearchGraph AI — Staging & Production Deployment Guide

## 1. Architecture Overview

- **Frontend:** React 19 + TypeScript + Vite SPA deployed via `vercel.json` (SPA fallback rewrite to `/index.html`).
- **Backend API:** FastAPI (`backend/main.py`) served via `uvicorn main:app` (`render.yaml`, `rootDir: backend`, Python 3.12).
- **Relational DB, Auth & Private Storage:** Supabase (PostgreSQL + RLS, JWKS ES256/RS256 & Auth HS256 verification, private `research-papers` bucket).
- **Vector Store:** ChromaDB (`CloudClient` for Chroma Cloud, `HttpClient` for dedicated server, or `PersistentClient` locally).
- **Knowledge Graph:** Neo4j Aura or Community Edition with evidence-centric `Paper` / `Chunk` / `Entity` / `Evidence` schema.
- **Ingestion State & Reconciliation:** SQLite ingestion/lease ledger (`RESEARCHGRAPH_DATA_DIR`) plus background `ReconciliationRunner` (`backend/reconciler.py`).

## 2. Environment Variables & Dependency Configuration

See [`.env.example`](../.env.example) for the complete placeholder template. **Never commit secrets or place backend credentials in `VITE_*` variables.**

### Frontend Variables (Vercel / Public Browser Bundle)
- `VITE_SUPABASE_URL` *(required in all environments)* — Supabase project HTTPS URL.
- `VITE_SUPABASE_ANON_KEY` *(required in all environments)* — Public Supabase anon/publishable key only.
- `VITE_API_BASE_URL` *(required in all environments)* — FastAPI origin (e.g., `https://your-api.onrender.com` in staging/production).
- **Supabase Auth Redirect URLs:** Add your Vercel preview/production URLs and `/auth` callback paths in Supabase Authentication URL Configuration.

### Backend Variables (FastAPI / Render)
- **Runtime & Security (`APP_ENV=staging` or `production` fails closed when invalid):**
  - `APP_ENV`: `development` | `test` | `staging` | `production`
  - `SUPABASE_URL` *(required HTTPS)*, `SUPABASE_PUBLISHABLE_KEY` *(required)*, `SUPABASE_PRIVATE_BUCKET` *(default `research-papers`)*
  - `CORS_ORIGINS` *(required exact comma-separated HTTPS origins, e.g. `https://your-app.vercel.app`; wildcard `*` fails startup)*
- **AI Provider (Google Gemini via `google-genai`):**
  - `GEMINI_API_KEY` *(required for Gemini LLM & embeddings)*, `GEMINI_LLM_MODEL` *(default `gemini-3.1-flash-lite`)*, `GEMINI_EMBEDDING_MODEL` *(default `gemini-embedding-001`)*, `GEMINI_EMBEDDING_DIMENSION` *(default `768`)*
  - **Privacy & Tier Restriction (Important):** Under Google's Gemini API free-tier terms, prompts and uploaded text submitted on an unpaid tier may be reviewed/used for product improvement by Google. Note that a consumer Google AI Pro subscription does not grant free unlimited API quota or paid API data-privacy protections. Enable billing (paid Gemini API tier) or use local inference before indexing confidential private user-uploaded PDFs.
- **Vector & Graph Stores:**
  - ChromaDB: `CHROMA_API_KEY`, `CHROMA_TENANT`, `CHROMA_DATABASE` (Chroma Cloud) or `CHROMA_HOST`/`CHROMA_PORT`/`CHROMA_SSL`, plus `CHROMA_COLLECTION`
  - Neo4j: `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`, `NEO4J_REQUIRED` *(defaults to `true` in `staging`/`production`, `false` in `development`/`test`)*, `NEO4J_CONNECTION_TIMEOUT_SECONDS` (default `8.0`), `NEO4J_QUERY_TIMEOUT_SECONDS` (default `15.0`)
- **Storage, Quotas & Diagnostics:**
  - `RESEARCHGRAPH_DATA_DIR` *(local/persistent disk directory for SQLite ingestion & lease ledger)*
  - `MAX_PDF_BYTES` (`41943040`), `MAX_PDF_PAGES` (`250`), `MAX_PDF_EXTRACTED_CHARS` (`1500000`)
  - `RATE_LIMIT_ENABLED`, `RATE_LIMIT_WINDOW_SECONDS`, `RATE_LIMIT_UPLOAD_PER_WINDOW`, `RATE_LIMIT_HEAVY_PER_WINDOW`, `RATE_LIMIT_QUERY_PER_WINDOW`
  - `RG_DIAGNOSTICS_ENABLED` *(keep `false` unless running diagnostics)*, `RG_OPERATOR_USER_IDS` *(required comma-separated operator UUIDs for `POST /api/diagnostics/smoke-ai` — fails closed `403` when empty)*, `RG_SMOKE_AI_MAX_TOKENS` *(default `16`, max `32`)*, `RG_SMOKE_AI_GLOBAL_LIMIT` *(default `10`, process-local single-worker aggregate cap — requires Redis/gateway for multi-instance enforcement)*, `RG_CHROMA_READINESS_TIMEOUT_SECONDS` *(default `5.0`)*
  - `PRIVATE_UPLOADS_REQUIRED` *(default `false` so strict RLS/404 anon boundaries do not falsely block `/api/health/ready`; set `true` when readiness probes can verify schema + private bucket directly)*

## 3. Liveness vs. Readiness (and Readiness Limits)

- **Liveness (`GET /api/health/live`):** Lightweight process heartbeat returning `{"status": "ok", "service": "researchgraph-api"}` (`200`). It **never** queries external services or spends AI tokens. Use `/api/health/live` for Render's container `healthCheckPath` so transient upstream blips do not trigger restart loops.
- **Readiness (`GET /api/health/ready`):** Validates runtime configuration invariants (`validate_runtime_configuration`) and verifies live reachability for required dependencies **without** relying solely on environment-variable presence and **without** spending LLM/embedding tokens:
  - **Supabase Auth JWKS (`supabase_auth`):** Probes `/auth/v1/.well-known/jwks.json` (`timeout=(2, 4)`). Proves Auth key serving only, **not** Postgres availability.
  - **Supabase PostgREST / DB (`supabase_postgrest`):** Probes `/rest/v1/` (`timeout=(2, 4)`) independently of Auth JWKS to confirm PostgREST gateway & database connectivity.
  - **ChromaDB (`chromadb`):** In remote HTTP/Cloud mode, executes native socket-timed HTTP `/api/v2/heartbeat` (with `/api/v1/heartbeat` fallback on 404/410) and read-only collection metadata validation without scanning or creating collections. In local `PersistentClient` mode, inspects directory permissions and runs lightweight `client.heartbeat()` (when `chroma.sqlite3` exists) inside a single-flight bounded daemon worker (`<= 1` concurrent worker thread, `RG_CHROMA_READINESS_TIMEOUT_SECONDS`); permanently wedged OS/filesystem calls are not cancellable via `Future.cancel()` and require process restart/recovery.
  - **Neo4j (`neo4j`):** Executes `verify_connectivity()` with configured connection timeouts when configured or required (`NEO4J_REQUIRED=true`, default in `staging`/`production`). Partial credentials fail immediately.
  - **Private Uploads (`supabase_schema`, `private_storage`, `private_uploads`):** Probes `paper_assets` schema and private `research-papers` Storage bucket (`public = false`) **without** hard-coding `true` and **without** weakening RLS. When callerless `anon` keys encounter RLS/privilege denials (`42501`) or hidden-bucket Storage `404`s, `available` stays honestly `false` with `partially_available=true` and an explicit reason; definite schema defects (`PGRST205`/`PGRST204`/`400`/`404` on `paper_assets`), insecure public buckets (`public=true`), or setting `PRIVATE_UPLOADS_REQUIRED=true` force `503 not_ready`.
  - Returns `200 ready` only when all required checks succeed; otherwise returns `503 not_ready` with `failing_dependencies`, `partially_available`, and per-service failure reasons.
- **Important Caveat — Readiness Does Not Prove Full End-to-End Application Readiness:**
  - `/api/health/ready` intentionally avoids burning embedding/LLM quota or creating test records in Postgres, Storage, ChromaDB, or Neo4j. A `200 ready` response **does not** replace applying and verifying Supabase SQL migrations, checking user JWT authentication, testing private PDF upload/download, or running explicit AI/RAG/Graph smoke tests.

## 4. Render Persistent-Storage & Scaling Requirements

- **Render Free Plan Warning (`render.yaml`):** `render.yaml` specifies `plan: free` with ephemeral `RESEARCHGRAPH_DATA_DIR=/tmp/researchgraph-data`. On ephemeral `/tmp` storage:
  - Any local `PersistentClient` ChromaDB data is wiped on every deploy/restart — therefore **Chroma Cloud** (`CHROMA_API_KEY`, `CHROMA_TENANT`, `CHROMA_DATABASE`) or an external persistent Chroma server is mandatory in staging/production.
  - The SQLite ingestion ledger & lease/generation state under `RESEARCHGRAPH_DATA_DIR` are also lost on container restart if `/tmp` is used, which can reset active lease state and generation counters. **Attach a Render Persistent Disk (e.g. mounted at `/var/data/researchgraph`) before production reliance.**
- **Single-Worker & Rate Limiting:** `SlidingWindowRateLimiter` (`backend/observability.py`) stores sliding-window counters (including `smoke_ai_user` and `smoke_ai_process_aggregate`) strictly in **in-process memory** (process-local, single worker only) and SQLite coordinates leases on local disk. It does **not** enforce cross-instance limits across multiple workers or replicas. Run `uvicorn main:app --host 0.0.0.0 --port $PORT` as a single worker, and add an upstream API gateway or shared Redis rate limiter before scaling horizontally or increasing `--workers`.

## 5. Correct Supabase Migration Order (Staging & Production)

First inspect applied migration history (`supabase_migrations.schema_migrations`) to ensure you do not re-apply conflicting DDL, then apply pending migrations to a dedicated non-production **staging** project first, verify cleanly, and promote to production in strict chronological order:

1. `20261125171558_unified_research_data_model.sql`
2. `20261125171721_restrict_authenticated_table_privileges.sql`
3. `20261126000001_resolve_or_create_paper_rpc.sql`
4. `20261205000001_workspace_organizer_cloud_persistence.sql`
5. `20261206000001_private_pdf_upload_storage.sql`
6. `20261207000001_research_workflow_deliverables.sql`

After applying migrations, execute the read-only suite under `supabase/verification/` (starting with `supabase/verification/verify_full_staging_schema.sql`) and confirm every check reports `PASS` with zero `FAIL` rows.

## 6. Post-Deploy Smoke Tests (AI, RAG, Neo4j, ChromaDB, Private PDF Upload)

Run these explicit smoke checks after readiness passes:

1. **Embedding & LLM Smoke Test (explicit, never on `/api/health/ready`):**
   - CLI: `python -m backend.staging_preflight --smoke-ai`
   - Or operator API (only when `RG_DIAGNOSTICS_ENABLED=true` AND caller UUID is listed in `RG_OPERATOR_USER_IDS`; ordinary authenticated users and empty allowlists fail closed with `403`): `POST /api/diagnostics/smoke-ai` (bounded `max_tokens<=16`, `max_retries=0`, process-local per-user and single-worker aggregate rate caps — single-instance unless backed by gateway/Redis). Verify both `embeddings.available=true` and `llm.available=true` with non-zero embedding dimension.
2. **Private PDF Upload & Signed Access Smoke Test:**
   - Upload a small `<40 MB` selectable-text PDF via `POST /api/workspaces/{workspace_id}/papers/upload`.
   - Poll `GET /api/workspaces/{workspace_id}/papers/{paper_id}/asset` until `processing_status == "indexed"` and `published_generation_id` is populated.
   - Verify authenticated PDF streaming (`GET /api/workspaces/{workspace_id}/papers/{paper_id}/pdf`) succeeds for the owner and returns `404` for a second user.
3. **ChromaDB, Neo4j & RAG End-to-End Smoke Test:**
   - Query `POST /api/rag/query` scoped to the uploaded paper/workspace and verify grounded `[S#]` chunk citations and graph triples.
   - Query `GET /api/graph/paper?paper_id=...` (and `GET /api/graph`) to confirm Neo4j `Paper`/`Chunk`/`Entity`/`Evidence` nodes were published cleanly.

## 7. Isolated Staging Environment (`render.staging.yaml` & Vercel Preview Guard)

- **Standalone Render staging blueprint ([`render.staging.yaml`](../render.staging.yaml)):**
  - Provisions a separate Web Service (`researchgraph-ai-staging`) bound to an isolated environment group (`researchgraph-ai-staging-env`), leaving production `render.yaml` completely untouched.
  - Uses `APP_ENV=staging`, `INGESTION_STATUS_BACKEND=postgres`, `GEMINI_EMBEDDING_DIMENSION=768` (matching `extensions.vector(768)` in `app_private.paper_chunks`), `NEO4J_REQUIRED=true`, `autoDeploy: false` (manual deploy of reviewed commits only), and `healthCheckPath: /api/health/live`.
  - All credentials and environment-specific origins use `sync: false` unset placeholders:
    - Auth, PostgREST & private uploads: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_PRIVATE_BUCKET`
    - Trusted activity writes (`research_activity_events` `INSERT` is granted to `service_role` only): `SUPABASE_SECRET_KEY` (modern `sb_secret_...` key; `SUPABASE_SERVICE_ROLE_KEY` is legacy fallback only)
    - Postgres status store & pgvector: `SUPABASE_DB_URL` (restricted runtime role only)
    - Knowledge Graph: `NEO4J_URI` (TLS), `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`
    - AI Provider: `GEMINI_API_KEY` (Gap Analysis ranking stays local by default unless explicitly consented per run)
    - CORS: `CORS_ORIGINS` (exact stable Vercel Preview origin; `*` and `localhost` origins are forbidden in both `staging` and `production`)
    - Private uploads readiness: `PRIVATE_UPLOADS_REQUIRED` stays `"false"` because `/api/health/ready` executes callerless anon probes that legitimately receive `42501`/`404` under strict RLS and private bucket visibility (setting `"true"` would return `503` on healthy isolated projects; definite schema defects like `PGRST205`/`42P01`/`PGRST204` and `public=true` buckets already force `503`).
  - **Stable Preview CORS origin guidance:** Do **not** put temporary/ephemeral per-deployment Vercel URLs (e.g. `<project>-<hash>-<team>.vercel.app`, which change on every push/rebuild) into `CORS_ORIGINS`. Configure a **stable branch-specific Vercel Preview alias** or an **approved custom staging domain** mapped to the staging branch, and list that exact HTTPS origin in `CORS_ORIGINS` (never `*` or broad wildcard regexes).
  - Legacy `CHROMA_*` variables are not required; the active vector store in `backend/requirements.txt` and `backend/config.py` is `supabase_pgvector`.
- **Fail-closed Vercel Preview guard ([`src/config/previewIsolation.ts`](../src/config/previewIsolation.ts), [`vite.config.ts`](../vite.config.ts)):**
  - When `VERCEL_ENV=preview` (or `VITE_VERCEL_ENV=preview`), builds and runtime startup require explicit, valid bare HTTPS origins (no paths other than `/`, no query strings, no fragments, no embedded credentials, no HTTP, no localhost) for:
    - `VITE_API_BASE_URL`
    - `VITE_SUPABASE_URL` (`*.supabase.co`)
    - `VITE_SUPABASE_ANON_KEY` (public anon/publishable key only — rejects `sb_secret_...`, legacy `service_role` JWTs, and unreadable three-segment JWT payloads without echoing key values)
    - `VITE_PREVIEW_ALLOWED_API_ORIGINS` (comma-separated explicit allowlist of approved staging API origins; missing/empty fails closed and production origins are rejected)
    - `VITE_PREVIEW_ALLOWED_SUPABASE_URLS` (comma-separated explicit allowlist of approved staging Supabase project origins; missing/empty fails closed and production refs are rejected)
  - Any target absent from its corresponding allowlist, any known production backend hostname, and any known production Supabase project ref are rejected.
  - Preview builds never fall back to the production backend URL. Local development (`DEV` proxy `/backend`) and Production behavior remain unchanged.
- **Missing prerequisites & cost notes before live staging rollout:**
  - Provision/confirm a dedicated non-production Neo4j instance with TLS and restricted credentials.
  - Create the `researchgraph-ai-staging-env` group and `researchgraph-ai-staging` service manually in Render, and set branch-scoped Preview vars in Vercel (production Render/Vercel settings stay untouched).
  - Provision/verify synthetic User A and User B accounts on the non-production Supabase project; preserve existing data (no resets or blanket cleanup).
  - Cost implications depend on your account plans: a second Render Web Service (`plan: free` sleeps when idle), a dedicated Neo4j staging instance, Gemini embedding/LLM quota consumption for synthetic test PDFs, and existing Supabase/Vercel Preview usage limits.
