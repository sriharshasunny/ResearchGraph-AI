# ResearchGraph AI — Staging & Production Deployment Guide

## 1. Architecture Overview

- **Frontend:** React 19 + TypeScript + Vite SPA deployed via `vercel.json` (SPA fallback rewrite to `/index.html`).
- **Backend API:** FastAPI (`backend/main.py`) served via `uvicorn main:app` (`render.yaml`, `rootDir: backend`, Python 3.12).
- **Relational DB, Auth & Private Storage:** Supabase (PostgreSQL + RLS, JWKS ES256/RS256 & Auth HS256 verification, private `research-papers` bucket).
- **Vector Store:** ChromaDB (`CloudClient` for Chroma Cloud, `HttpClient` for dedicated server, or `PersistentClient` locally).
- **Knowledge Graph:** Neo4j Aura or Community Edition with evidence-centric `Paper` / `Chunk` / `Entity` / `Evidence` schema.
- **Ingestion State & Reconciliation:** Local SQLite ingestion ledger (`RESEARCHGRAPH_DATA_DIR`) plus background `ReconciliationRunner` (`backend/reconciler.py`).

## 2. Frontend Configuration (Vercel)

- **Build command:** `npm run build` (`tsc -b && vite build`)
- **Output directory:** `dist`
- **SPA routing:** `vercel.json` rewrites all non-file routes to `/index.html`.
- **Public environment variables (`VITE_*` only):**
  - `VITE_SUPABASE_URL`
  - `VITE_SUPABASE_ANON_KEY` (public anon/publishable key only)
  - `VITE_API_BASE_URL` (e.g., `https://your-api.onrender.com`)
- **Supabase Auth Redirect URLs:** Add your Vercel preview/production URLs and `/auth` callback paths in Supabase Authentication URL Configuration.

## 3. Backend Configuration (Render)

- **Root directory:** `backend`
- **Build command:** `pip install -r requirements.txt`
- **Start command:** `uvicorn main:app --host 0.0.0.0 --port $PORT`
- **Health checks:**
  - **Liveness probe (recommended for Render `healthCheckPath`):** `/api/health/live` (non-blocking, does not fail if Neo4j/Chroma blips temporarily).
  - **Readiness probe:** `/api/health/ready` (validates ChromaDB & required config without leaking secrets; returns `503` when dependencies fail in staging/production).
  - **Compatibility health summary:** `/api/health`.
- **Mandatory Staging/Production Variables (`APP_ENV=staging` or `production`):**
  - `SUPABASE_URL` (HTTPS)
  - `SUPABASE_PUBLISHABLE_KEY`
  - `CORS_ORIGINS` (comma-separated exact origins, e.g. `https://researchgraph-ai.vercel.app`; wildcard `*` fails startup)
  - `LLM_API_KEY`, `EMBEDDING_API_KEY`, `LLM_BASE_URL` (HTTPS)
- **Single-Instance & Durability Note:**
  - Because `SlidingWindowRateLimiter` (`backend/observability.py`) stores sliding-window counters in in-process memory (single-worker only, NOT distributed) and ingestion leases live in SQLite under `RESEARCHGRAPH_DATA_DIR`, run `uvicorn` as a single worker on a persistent disk, **and** attach an upstream API gateway/edge/shared rate limiter before scaling horizontally or increasing `--workers`.
  - **Render Free Plan Warning (`render.yaml`):** `render.yaml` currently specifies `plan: free` with ephemeral `RESEARCHGRAPH_DATA_DIR=/tmp/researchgraph-data`. On ephemeral storage, local `PersistentClient` ChromaDB data and SQLite ingestion state are lost on restart; therefore Chroma Cloud (`CHROMA_API_KEY`, `CHROMA_TENANT`, `CHROMA_DATABASE`) is mandatory for staging/production vector persistence, and upgrading to a persistent disk is recommended for SQLite lease continuity.

## 4. Supabase Migrations & Verification

Apply migrations in strict chronological order to non-production staging first:

1. `20261125171558_unified_research_data_model.sql`
2. `20261125171721_restrict_authenticated_table_privileges.sql`
3. `20261126000001_resolve_or_create_paper_rpc.sql`
4. `20261205000001_workspace_organizer_cloud_persistence.sql`
5. `20261206000001_private_pdf_upload_storage.sql`
6. `20261207000001_research_workflow_deliverables.sql`

Then run all read-only SQL checks under `supabase/verification/` to confirm RLS enablement, owner-scoped policies, grants, and private bucket settings.

## 5. ChromaDB & Neo4j Settings

- **ChromaDB:** Production staging should use **Chroma Cloud** (`CHROMA_API_KEY`, `CHROMA_TENANT`, `CHROMA_DATABASE`) or a persistent remote Chroma HTTP service (`CHROMA_HOST`). Do **not** rely on `/tmp` ephemeral `PersistentClient` storage across redeploys.
- **Neo4j:** Configure `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`. Driver pools use `NEO4J_CONNECTION_TIMEOUT_SECONDS` (default `8.0`) and `NEO4J_QUERY_TIMEOUT_SECONDS` (default `15.0`) via parameterized `neo4j.Query` without APOC dependencies.

## 6. AI Providers & Quotas

- Configure `LLM_MODEL`, `EMBEDDING_MODEL`, and optional `EMBEDDING_DIMENSION`.
- `EmbeddingProvider` retries HTTP `429`/`5xx`/timeouts cleanly with bounded exponential backoff + jitter and honors `Retry-After` capped at `5s`.
- Per-user sliding-window quotas (`RATE_LIMIT_UPLOAD_PER_WINDOW=12`, `RATE_LIMIT_HEAVY_PER_WINDOW=30`, `RATE_LIMIT_QUERY_PER_WINDOW=60` per `RATE_LIMIT_WINDOW_SECONDS=60`) protect expensive endpoints inside a single worker instance. **Mandatory multi-instance requirement:** in-memory rate limits do not synchronize across multiple Uvicorn workers or containers; configure upstream edge/reverse-proxy/Redis rate limiting prior to multi-worker or multi-instance scaling.
