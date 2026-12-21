# ResearchGraph AI

ResearchGraph AI combines OpenAlex scholarly discovery with a Supabase-authenticated FastAPI backend for open-access paper ingestion, owner-scoped semantic retrieval (ChromaDB), evidence-backed knowledge graphs (Neo4j), and grounded answers.

## Run locally

1. Use Python 3.10+ (tested on 3.12) and Node.js 20.19+ or 22.12+ for the frontend build and dev server (direct execution of the `.ts` unit tests requires Node.js 22.12+; see Checks below).
2. Copy `.env.example` to `.env` (`.env` is gitignored — never commit it) and fill in:
   - Frontend: `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY`. Vite proxies local API calls to the hosted ResearchGraph backend by default; set `VITE_API_BASE_URL=http://localhost:8000` when running FastAPI locally, or set it to another backend origin to override the default.
   - Backend: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173`. `SUPABASE_SERVICE_ROLE_KEY` is used only by the backend for trusted activity-event writes; never put its value in browser configuration or `.env.example`.
   - Services: `GEMINI_API_KEY` (`gemini-3.1-flash-lite` for generation, `gemini-embedding-001` 768-dim for embeddings), `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, and Chroma Cloud (`CHROMA_API_KEY`, `CHROMA_TENANT`, `CHROMA_DATABASE`) or `CHROMA_HOST` (falls back to local storage under `RESEARCHGRAPH_DATA_DIR` if unset).
3. Create a virtual environment and install dependencies (`pip install -r backend/requirements.txt`, or `pip install -r requirements-dev.txt` for tests), then start FastAPI:
   ```sh
   python -m uvicorn backend.main:app --reload --port 8000 --env-file .env
   ```
4. Install frontend packages and start Vite:
   ```sh
   npm install
   npm run dev
   ```
   To proxy to a different hosted API during development, set `API_PROXY_TARGET` in `.env.local` (for example, `https://your-api.onrender.com`).
5. Open `/api/health` to verify service configuration flags. A `configured: true` flag does not prove live reachability; ingestion and retrieval report service connection errors explicitly.

## Authentication and security model

- **Frontend Auth**: Managed via Supabase (`src/context/AuthContext.tsx`). Protected routes (`/launch`, `/app/*`) require an active authenticated session, and browser workspace state (`saved_papers`, `scratchpad`, `reading_status`, `paper_notes`, `literature_review_draft`) is isolated per authenticated user UUID.
- **API Authorization**: `src/services/api.ts` attaches the current Supabase session access token as `Authorization: Bearer <access_token>` on all private backend calls.
- **Backend Verification**: `backend/auth.py` verifies `ES256`/`RS256` tokens locally against Supabase JWKS (`leeway=0`, strict issuer/audience/role/UUID-subject checks) and validates legacy `HS256` tokens remotely via Supabase Auth (`/auth/v1/user`) using `SUPABASE_PUBLISHABLE_KEY`. A backend-only `SUPABASE_SERVICE_ROLE_KEY` is used for trusted activity-event inserts after the caller's identity is verified; it is not an authentication secret for browser requests.
- **Identity Handling**: Authenticated routes derive `user_id` exclusively from `get_current_user()` in `backend/main.py` and never trust client-supplied `user_id`, `owner_id`, or identity headers.

## API surface

### Public endpoints (no authentication required)
- `GET /` — API root metadata.
- `GET /api/health` — Public service & configuration health check (used by Render health checks).
- `GET /api/search?q=...&limit=...` — Public OpenAlex scholarly metadata search.

### Authenticated endpoints (`Authorization: Bearer <access_token>` required)
Missing, malformed, or expired tokens return HTTP `401`; missing auth config or unreachable Supabase verification returns HTTP `503`.
- `GET /api/paper?id=...` and `GET /api/papers/{paper_id}` — Paper metadata lookup.
- `POST /api/papers/ingest` — Accepts `{"paper_id": "..."}` and queues background PDF/abstract ingestion under the verified user ID.
- `GET /api/paper-status?paper_id=...` and `GET /api/papers/{paper_id}/status` — Owner-scoped ingestion status.
- `GET /api/papers/{paper_id}/chunks` — Owner-scoped indexed passages for a paper.
- `GET /api/graph`, `GET /api/graph/paper`, `GET /api/graph/paper/{paper_id}`, and `GET /api/graph/search?q=...` — Owner-scoped Neo4j graph nodes, evidence relationships, and entity search.
- `GET`, `POST`, `PATCH`, and `DELETE /api/workspaces...` — Owner-scoped workspaces, folders, paper memberships and states, milestones, and legacy workspace chat sessions/messages.
- `POST /api/workspaces/{workspace_id}/papers/upload` and related asset/PDF routes — Private PDF upload, metadata, authorized preview/download, deletion, and ingestion retry.
- `POST /api/rag/query` and `POST /api/chat` — Authenticated RAG queries with workspace, folder, library, selected-paper, or general scope where supported. Workspace authorization is resolved on the server against owner-visible workspace and paper records.
- `/api/research/sessions...` — Persistent research chat sessions and messages, including saved answer citations and evidence.
- `/api/activity/events` — Owner-scoped research activity history, filters, pagination, and deletion. Trusted event writes require the backend service-role setting.
- `POST /api/literature-review` and `POST /api/compare` — Authenticated multi-paper literature-review generation and comparison over authorized papers.

## Workspace and research features

- Create, rename, pin, switch, and delete owner-scoped workspaces. Organize papers in workspace folders, assign reading states and notes, track milestones, and inspect indexing/graph progress.
- Upload PDFs into private Supabase Storage. The backend validates uploads, records paper assets, queues ingestion, and serves files only after authenticating the caller and checking workspace/paper access.
- Ask questions over workspace, folder, selected-paper, or library scope. The backend authorizes the scope before retrieval. ChromaDB supplies indexed passages; Gemini provides answer generation and embeddings when configured; Neo4j contributes graph evidence when available. Answers distinguish verified metadata, abstracts, text passages, and graph evidence, with citation validation in the RAG path.
- Research chat sessions and messages are persisted in Supabase and remain owner-scoped. The workspace chat also supports its existing workspace session flow.
- Paper comparison and literature review use the currently authorized paper set. Question routing answers supported metadata requests from authorized records and routes evidence questions through retrieval.
- Research activity is recorded in Supabase and shown in the History view. The interface uses shared notifications and confirmation dialogs for important actions.
- Frontend auth gates protected app routes. Backend endpoints derive the caller from verified Supabase tokens; database RLS and owner checks constrain paper, workspace, chat, activity, and private-asset access.

## Ingestion behavior and current limitations

- Search results come from OpenAlex (`searchPapers` in `src/services/api.ts` calls OpenAlex directly without backend secrets). Nothing is downloaded until the user triggers ingestion.
- OpenAlex IDs, DOIs, and arXiv identifiers are supported. Selectable PDFs are downloaded only from advertised open-access HTTPS URLs with SSRF/redirect/content-type/size checks. If no open-access PDF is available, verified abstracts are indexed as `abstract_only`.
- **Owner isolation & current boundaries**:
  - Supabase stores canonical owner-scoped paper records and workspace relationships. OpenAlex IDs, DOIs, and arXiv IDs are normalized and resolved to canonical paper records; requests validate workspace membership and owner-visible records before retrieval.
  - ChromaDB passage metadata/queries and Neo4j graph keys/queries are scoped to the authenticated owner. Missing or partial graph data is reported as partial evidence rather than treated as full-text evidence.
  - Ingestion status and job coordination still use local SQLite at `RESEARCHGRAPH_DATA_DIR/status.sqlite3`. This file is not durable on an ephemeral Render filesystem; configure persistent storage or move the ledger to a durable store if statuses and leases must survive restarts.
  - Private PDF objects are stored in the configured private Supabase Storage bucket. Access is mediated by authenticated backend routes; do not make the bucket public.

## Deployment (Vercel + Render)

- **Vercel (Frontend SPA)**: `vercel.json` serves the Vite SPA via rewrite rules and does not host FastAPI. Configure these environment variables in Vercel Project Settings:
  - `VITE_SUPABASE_URL` — Supabase project HTTPS URL
  - `VITE_SUPABASE_ANON_KEY` — Public browser anon/publishable key
  - `VITE_API_BASE_URL` — HTTPS origin of the deployed FastAPI service
  - Never place backend API keys, Neo4j credentials, Chroma secrets, or Supabase service-role keys in `VITE_*` variables.
- **Render (FastAPI Backend)**: `render.yaml` defines a Python web service from `rootDir: backend` (`pip install -r requirements.txt` and `uvicorn main:app --host 0.0.0.0 --port $PORT`) with `/api/health/live` as its health check. Configure exact approved frontend origin(s) in `CORS_ORIGINS` (never `*`) and provide private credentials through Render environment settings. Use managed Chroma Cloud and Neo4j instances in production. The local SQLite ingestion/status ledger still needs durable storage if it must survive restarts.

## Checks

- Frontend: `npm run build` and `npm run lint` (supported on Node.js 20.19+ or 22.12+)
- Unit isolation & auth lifecycle checks (Node.js 22.18+ with native type stripping):
  `node --test tests/authLifecycle.test.ts tests/phase2Isolation.test.ts`
- Unit isolation & auth lifecycle checks on Node.js 22.12–22.17 (Node.js 20.19 cannot execute `.ts` files directly):
  `node --experimental-strip-types --test tests/authLifecycle.test.ts tests/phase2Isolation.test.ts`
- Backend tests (with mocked external services / temporary SQLite): `python -m pytest -q backend/tests`
- Live verification requires reachable Supabase Auth/JWKS, OpenAlex, Google Gemini API (`GEMINI_API_KEY`), ChromaDB, and Neo4j; mocked unit/API tests and builds do not verify live hosted services. Do **not** send confidential private user-uploaded PDFs through an unpaid Gemini API tier; use a billing-enabled Gemini API project or local inference for confidential corpora.
- Research Chat AI Settings stores the preferred text model and fallback flag in the signed-in user's Supabase Auth metadata. Configure `GEMINI_TEXT_MODELS` as an ordered, comma-separated list of Gemini models verified for the project, with equivalent `generateContent` capability, JSON support and adequate context windows. The first is Auto and the default for server jobs. Leaving the list empty retains the existing `GEMINI_LLM_MODEL` behavior. Check model capabilities in the [Gemini model API](https://aistudio.google.com/api-reference/models) and actual project quotas in [AI Studio](https://aistudio.google.com/rate-limit). Model availability and free-tier eligibility depend on the project.
- Set `GEMINI_TEXT_RPM`, `GEMINI_EMBED_RPM`, and `GEMINI_EMBED_TPM` below the Google project's quotas after accounting for other callers. Deployed defaults are 5 text RPM, 5 embedding RPM, and 20,000 estimated embedding TPM. Each UTF-8 input byte counts as one estimated token. Large batches split along input boundaries, and individual inputs over the budget are rejected before sending anything to Gemini. Retries and fallback calls count toward the same operation's process budget. See [deployment assumptions](docs/DEPLOYMENT.md) for process and instance limits.
