# ResearchGraph AI — Staging Operations Runbook

> **Safety Rule:** Never run this runbook against production credentials or shared production databases. All staging test records must use a dedicated non-production project and tagged workspace names (`Stage-10B-*`).

## 1. Staging Environment Preflight & Non-Production Target Lock
```bash
export APP_ENV=staging
export RG_STAGING_CONFIRMED=1
export RG_STAGING_PROJECT_ALLOWLIST=<your-staging-supabase-project-ref>
python -m backend.staging_preflight
```
Verify:
- `environment_classification` is `staging` (never `production`).
- `staging_target_identity.verified_non_production` is `true` (known production Supabase ref `uhwsbovuzmwvbgrynfiy` is automatically blocked, and `TEST_POSTGRES_DSN` must match `TEST_SUPABASE_URL` project ref).
- All required service config blocks report `READY` with zero exposed secrets.

## 2. Supabase Migration Verification
Apply all 6 migrations chronologically on the staging project, then run read-only verification SQL:
- `supabase/verification/verify_full_staging_schema.sql`
Confirm all 10 tables have `rls_enabled = true`, `anon` has 0 grants, and bucket `research-papers` has `public = false`, `41943040` bytes limit, and `application/pdf` restriction.

## 3. Service Readiness Check
```bash
curl -i https://<staging-api-host>/api/health/live
curl -i https://<staging-api-host>/api/health/ready
```
Verify `/api/health/live` returns `200` and `/api/health/ready` returns `200 ready` with `chromadb.available = true` and `supabase.configured = true`.

## 4. Two-User Provisioning & Automated Integration Suite
Export staging environment variables (`TEST_SUPABASE_URL`, `TEST_SUPABASE_PUBLISHABLE_KEY`, `TEST_SUPABASE_USER_A_JWT`, `TEST_SUPABASE_USER_B_JWT`, `TEST_POSTGRES_DSN`, `TEST_NEO4J_URI`, `TEST_NEO4J_USER`, `TEST_NEO4J_PASSWORD`, `EMBEDDING_API_KEY`, `LLM_API_KEY`), then run:
```bash
python -m pytest backend/tests/integration/ -q -rs
```

## 5. PDF Upload, Full Ingestion, RAG & Graph Verification
1. Sign in as Staging User A and create workspace `Stage-10B-<run_tag>`.
2. Upload an open-access academic PDF (e.g., `arXiv:2005.11401`) into a folder.
3. Poll `GET /api/workspaces/{ws}/papers/{paper}/asset` until `processing_status == "indexed"` and `published_generation_id` is populated.
4. Run a grounded query via `POST /api/rag/query`, inspect chunk citations and Neo4j evidence edges, generate a Literature Review and Research Gap Analysis, and persist via `POST /api/workflows/deliverables`.

## 6. Two-User Isolation Verification
Authenticate as User B and confirm `404` / empty access on User A's workspace, paper, signed PDF stream, vector retrieval, Neo4j graph nodes, chat sessions, and saved deliverables.

## 7. Failure & Recovery Verification
1. Temporarily point `TEST_NEO4J_URI` to an unreachable address in an isolated worker check; verify vector-only RAG continues working with `graph_partial = true`.
2. Restore connectivity and trigger `python -m backend.reconciler --once` to reclaim stale partial generations.

## 8. Real Academic Paper Evaluation
Stage open-access PDFs declared in `backend/evaluation/corpus_manifest.json` locally and execute:
```bash
python -m backend.evaluation.run_real_eval
```

## 9. Tagged Staging Cleanup
Delete only the `Stage-10B-*` workspace, its uploaded `paper_assets`, and test Neo4j/Chroma entries matching that `run_tag`. Never purge pre-existing staging/production records.

## 10. Formal Go/No-Go Evaluation
```bash
python -m backend.staging_gate --execute
```
Use `--execute` so the gate measures actual `pytest`, `npm run lint`, `npm run build`, isolation test, real-eval, and `pip check` outcomes alongside live staging integration statuses.
