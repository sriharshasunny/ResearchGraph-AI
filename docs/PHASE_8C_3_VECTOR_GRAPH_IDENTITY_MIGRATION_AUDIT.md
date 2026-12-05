# Phase 8C.3 — ChromaDB and Neo4j Canonical Identity Migration: Architecture Audit & Migration Plan

**Mode:** Architecture Audit & Migration Plan Only (Zero Application Code, Migration, Vector, Graph, SQLite, or Frontend Changes)  
**Repository:** `sriharshasunny/ResearchGraph-AI`  
**Branch:** `feature/unified-workspace-rag-kg`  
**Audited HEAD:** `bbdbae70b9edfefd5df34bce1cb2d15fd457098a` (`bbdbae7 feat(ingestion): integrate transactional paper identity`)  
**Completed Prerequisites:** Phase 8A (`backend/identifiers.py`), Phase 8B (`resolve_or_create_paper` RPC & RLS schema), Subphase 8C.1 (`AuthenticatedCaller` & read-only lookup helpers), Subphase 8C.2 (synchronous ingestion identity resolution & SQLite ingestion leases)  
**Audit Recommendation:** **`READY AFTER ARCHITECTURE DECISIONS`**

---

## 1. Executive Summary

Phase 8C.2 anchored paper identity and SQLite ingestion state (`status.sqlite3`) on Supabase-issued, owner-scoped canonical UUIDs (`public.papers.id`), while preserving an explicit boundary in [`backend/pipeline.py`](../backend/pipeline.py): **both ChromaDB and Neo4j still key records exclusively on mutable external provider identifiers (`metadata["id"]`)**, such as `https://openalex.org/W...` or `arxiv:...`.

An end-to-end inspection of the codebase, SQL migrations, test suites, frontend API consumers, and read-only local development stores reveals five core structural findings:

1. **Multi-alias fragmentation within an owner:** While existing Phase 5+ vector chunk IDs and Neo4j `:ResearchEntity` keys hash `owner_id` (preventing collisions *between* distinct users when `owner_id` is valid), a single user ingesting the same work under multiple external aliases (`OpenAlex W...` vs `arXiv:...` vs DOI, or metadata refresh picking a different provider key) splits vectors across distinct `paper_id` keys and spawns duplicate `:Paper` and `:Author` nodes in Neo4j.
2. **Broken chunk-to-graph provenance:** `_extract_graph()` (`backend/pipeline.py:1087`) validates `chunk_id` against extracted chunks and then drops it when assembling relation dictionaries (`1104`). Neither Neo4j nodes nor relationships retain `source_chunk_id` or `source_paper_uuid`.
3. **Graph retrieval blind spots and inconsistent edge IDs:** `_query_graph()` (`1479`) and `get_graph_for_paper()` (`1575`) traverse only 1-hop direct `(p:Paper)-[r]-(n:ResearchEntity)` edges—ignoring entity-to-entity relationships (`r.paper_id`) extracted from the same paper—and `get_graph_for_paper()` omits `evidence_id` from edge IDs (`1596`), collapsing parallel evidence edges.
4. **Unauthenticated-to-Supabase retrieval endpoints:** All vector and graph read endpoints in [`backend/main.py`](../backend/main.py) (`633–728`) still depend on `get_current_user` (which discards the Bearer JWT) instead of `get_authenticated_caller`. Until upgraded, retrieval routes cannot call owner-scoped Supabase read helpers (`get_owned_paper`, `lookup_paper_ids_by_identifiers`, `get_identifiers_for_paper`) to translate between external aliases and canonical `paper_uuid`s under RLS.
5. **Zero-re-embedding migration feasibility:** ChromaDB supports in-place `collection.update(ids=..., metadatas=...)`, preserving existing vector embeddings and document text without calling the OpenAI Embedding API. Neo4j migration can run safely on both Community and Enterprise editions without APOC plugins by using `_scoped_graph_key(owner_id, "Paper", str(paper_uuid))` under the existing `researchgraph_entity_key` constraint plus parameterized Cypher over the closed 9-relation `ALLOWED_RELATIONS` allowlist.

To eliminate blast radius and guarantee instant rollback, Phase 8C.3 should be executed across three sequential subphases: **8C.3a** (inventory, dry-run manifest, ChromaDB canonical `paper_uuid` writes & in-place backfill with dual-read), **8C.3b** (Neo4j `(owner_id, paper_uuid)` Paper nodes, `source_chunk_id` provenance & non-detaching backfill), and **8C.3c** (`get_authenticated_caller` cutover on retrieval routes and deprecation of legacy external-ID fallbacks).

---

## 2. Actual Current ChromaDB Architecture

Verified directly from [`backend/pipeline.py`](../backend/pipeline.py) and read-only local SQLite inspection of `data/researchgraph/chroma/chroma.sqlite3`:

| Dimension | Current Verified Behavior | Source Location |
|---|---|---|
| **Client Modes** | Three mutually exclusive client initializers:<br>1. **Cloud:** `chromadb.CloudClient(api_key, tenant, database)` when `CHROMA_API_KEY`, `CHROMA_TENANT`, `CHROMA_DATABASE` are set (partial config raises `PipelineError`).<br>2. **HTTP:** `chromadb.HttpClient(host, port=int(CHROMA_PORT or 8000), ssl=(CHROMA_SSL == "true"))` when `CHROMA_HOST` is set.<br>3. **Local Persistent:** `chromadb.PersistentClient(path=str(_root() / "chroma"))` where `_root()` defaults `RESEARCHGRAPH_DATA_DIR` to `./data/researchgraph`. | [`backend/pipeline.py:138–140`](../backend/pipeline.py#L138-L140), [`1007–1029`](../backend/pipeline.py#L1007-L1029), [`1688`](../backend/pipeline.py#L1688) |
| **Collection Name & Metric** | Single shared collection: `os.getenv("CHROMA_COLLECTION", "researchgraph_public")` with distance metadata `{"hnsw:space": "cosine"}`. | [`backend/pipeline.py:1025`](../backend/pipeline.py#L1025) |
| **Local Dev Inspection (Read-Only)** | `data/researchgraph/chroma/chroma.sqlite3` contains 1 collection (`id='7557e9b1-8091-40bd-9dc3-0e7bd10ba7d6'`, `name='researchgraph_public'`, `dimension=None`), `embedding_metadata` keys: `[]` (0 stored chunks locally; populated embeddings live in external/configured runtime stores). | Read-only SQLite check (`?mode=ro`) |
| **Embedding Model & Dimensions** | `EmbeddingProvider` defaults to `LLM_BASE_URL="https://api.openai.com/v1"` (`EMBEDDING_API_KEY \|\| LLM_API_KEY \|\| OPENAI_API_KEY`) and `EMBEDDING_MODEL="text-embedding-3-small"` (`1536` dims when OpenAI default is used; Chroma sets collection dimension lazily on first write). | [`backend/pipeline.py:971–1005`](../backend/pipeline.py#L971-L1005) |
| **Chunking Parameters** | `CHUNK_SIZE = int(os.getenv("RAG_CHUNK_CHARS", "1800"))`, `CHUNK_OVERLAP = int(os.getenv("RAG_CHUNK_OVERLAP_CHARS", "240"))` (`step = max(1, CHUNK_SIZE - CHUNK_OVERLAP)`). | [`backend/pipeline.py:50–51`](../backend/pipeline.py#L50-L51), [`956–962`](../backend/pipeline.py#L956-L962) |
| **Vector / Document ID (`chunk_id`)** | - **PDF chunks (`_chunks`):** `sha256(f"{owner_id}\|{metadata['id']}\|{page['page']}\|{start}\|{body}".encode("utf-8")).hexdigest()`<br>- **Abstract-only fallback (`ingest_paper`):** `sha256(f"{owner_id}\|{canonical}\|abstract\|{metadata['abstract']}".encode("utf-8")).hexdigest()` where `canonical = metadata["id"]`. | [`backend/pipeline.py:963`](../backend/pipeline.py#L963), [`1299–1302`](../backend/pipeline.py#L1299-L1302) |
| **Metadata Schema** | Current keys written per vector record:<br>- `owner_id` (forced to verified caller UUID in `_index_chunks`: `cleaned_meta["owner_id"] = owner_id`)<br>- `paper_id` (forced to `metadata["id"]`, i.e., **external provider ID** such as `https://openalex.org/W...` or `arxiv:...`)<br>- `title`, `source`, `source_url`, `doi` (`""` if absent)<br>- `page` (int on PDF chunks; omitted on abstract-only fallback chunks)<br>- `section` (`""` or detected section heading on PDF; `"Abstract"` on abstract-only)<br>- `access_type` (`"open_access_pdf"` or `"abstract_only"`).<br>**Absent keys:** `paper_uuid`, `external_id`, `chunk_index`, content digest. | [`backend/pipeline.py:964`](../backend/pipeline.py#L964), [`1222–1225`](../backend/pipeline.py#L1222-L1225), [`1305–1310`](../backend/pipeline.py#L1305-L1310) |
| **Chroma Operations Used** | - **Write:** `collection.upsert(ids=..., documents=..., embeddings=..., metadatas=...)` (`1229`)<br>- **Similarity Query:** `collection.query(query_embeddings=[embedding], n_results=..., where={"$and": [{"owner_id": owner_id}, {"paper_id": {"$in": allowed_paper_ids}}]}, include=["documents", "metadatas", "distances"])` (`1430–1437`)<br>- **Paper Chunk Read:** `collection.get(where={"$and": [{"owner_id": owner_id}, {"paper_id": paper_id}]}, limit=max(1, min(limit, 500)), include=["documents", "metadatas"])` (`1553–1557`)<br>- **Health Count:** `collection.count()` (`1666`)<br>- **`collection.add`, `collection.update`, `collection.delete`:** Zero occurrences in codebase. | [`backend/pipeline.py:1229`](../backend/pipeline.py#L1229), [`1430–1458`](../backend/pipeline.py#L1430-L1458), [`1553–1564`](../backend/pipeline.py#L1553-L1564), [`1666`](../backend/pipeline.py#L1666) |
| **Cross-Owner Collision Assessment** | **Does `https://openalex.org/W1` for User A collide with `https://openalex.org/W1` for User B?** **No** for Phase 5+ records: `owner_id` is baked into the `sha256` `chunk_id`, overwritten unconditionally inside `_index_chunks()`, filtered in `where`, and post-validated in Python (`1454, 1563`). **Yes** only as a historical/multi-alias risk: pre-Phase-5 records missing `owner_id` lack isolation guarantees (and are excluded by `where` queries), and **within a single owner**, ingesting duplicate aliases creates separate `chunk_id`s and split `paper_id`s. | [`backend/pipeline.py:963`](../backend/pipeline.py#L963), [`1224–1225`](../backend/pipeline.py#L1224-L1225), [`1454`](../backend/pipeline.py#L1454), [`1563`](../backend/pipeline.py#L1563) |

---

## 3. Actual Current Neo4j Architecture

Verified directly from [`backend/pipeline.py`](../backend/pipeline.py):

| Dimension | Current Verified Behavior | Source Location |
|---|---|---|
| **Driver & Session** | `GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USERNAME, NEO4J_PASSWORD))` via `neo4j>=5.28,<7.0`; sessions open with `database=os.getenv("NEO4J_DATABASE") or None`. | [`backend/pipeline.py:1032–1044`](../backend/pipeline.py#L1032-L1044), [`1137`](../backend/pipeline.py#L1137), [`backend/requirements.txt:5`](../backend/requirements.txt#L5) |
| **Node Labels** | Base label `ResearchEntity` on every node, plus dynamic label from `ALLOWED_ENTITY_TYPES = {"Author", "Method", "Model", "Dataset", "Algorithm", "Concept", "ResearchTask", "Paper"}`. | [`backend/pipeline.py:56`](../backend/pipeline.py#L56), [`1145`](../backend/pipeline.py#L1145), [`1159`](../backend/pipeline.py#L1159), [`1166`](../backend/pipeline.py#L1166) |
| **Relationship Types** | Closed allowlist: `ALLOWED_RELATIONS = {"AUTHORED_BY", "USES_METHOD", "USES_MODEL", "USES_DATASET", "USES_ALGORITHM", "ADDRESSES_TASK", "RELATED_TO", "CITES", "HAS_TOPIC"}`. | [`backend/pipeline.py:52–55`](../backend/pipeline.py#L52-L55) |
| **Constraints & Indexes** | **Single constraint only:** `CREATE CONSTRAINT researchgraph_entity_key IF NOT EXISTS FOR (n:ResearchEntity) REQUIRE n.key IS UNIQUE`. No indexes or constraints on `(owner_id, paper_id)`, `paper_uuid`, `owner_id`, or relationships. | [`backend/pipeline.py:1140–1141`](../backend/pipeline.py#L1140-L1141) |
| **Paper Node Identity & Properties** | `paper_key = _scoped_graph_key(owner_id, "Paper", paper_id)` where `paper_id = metadata["id"]` (external ID) and `_scoped_graph_key(owner_id, entity_type, raw_key) = sha256(f"{owner_id}\|{entity_type}\|{raw_key}")`.<br>Properties written: `p.name`, `p.paper_id` (external ID), `p.source_url`, `p.doi`, `p.owner_id`. *(Note: `p.type` is NOT set on `:Paper`; `get_graph()` defaults `item.get("type", "Paper")` on read.)* | [`backend/pipeline.py:1109–1111`](../backend/pipeline.py#L1109-L1111), [`1123–1151`](../backend/pipeline.py#L1123-L1151), [`1629`](../backend/pipeline.py#L1629) |
| **Entity Node Identity & Properties** | - **Author key (`_extract_graph`):** `author.get("id") or sha256(f"Author\|{metadata['id']}\|{name.casefold()}")`, then owner-scoped via `_scoped_graph_key(owner_id, "Author", key)`. OpenAlex provides author IDs (`https://openalex.org/A...`), while arXiv yields `None` -> paper-bound hash.<br>- **Topics & LLM entities:** owner-scoped via `_scoped_graph_key(owner_id, entity["type"], entity["key"])`.<br>- **Properties written:** `e.name`, `e.type`, `e.owner_id` (plus dynamic type label). Non-`Paper` entities do not store `paper_id`. | [`backend/pipeline.py:1052–1083`](../backend/pipeline.py#L1052-L1083), [`1126–1128`](../backend/pipeline.py#L1126-L1128), [`1158–1169`](../backend/pipeline.py#L1158-L1169) |
| **Relationship Identity & Properties** | `evidence_id = sha256(f"{owner_id}\|{paper_id}\|{source_key}\|{target_key}\|{relation_type}\|{relation['evidence']}").hexdigest()`.<br>Query: `MATCH (s:ResearchEntity {key:$source, owner_id:$owner_id}) MATCH (t:ResearchEntity {key:$target, owner_id:$owner_id}) MERGE (s)-[r:{relation_type} {evidence_id:$evidence_id}]->(t)`.<br>Properties written: `r.owner_id`, `r.paper_id` (external ID!), `r.evidence`, `r.page`, `r.extraction_method`. | [`backend/pipeline.py:1179–1196`](../backend/pipeline.py#L1179-L1196) |
| **Cypher Retrieval Queries & Post-Checks** | - **`_query_graph` (`1479–1495`):** `MATCH (p:Paper)-[r]-(n:ResearchEntity) WHERE p.owner_id=$owner_id AND n.owner_id=$owner_id AND r.owner_id=$owner_id AND p.paper_id IN $paper_ids AND any(term IN $terms WHERE toLower(n.name) CONTAINS toLower(term)) ... LIMIT 40` + Python post-check on `p_owner_id`, `n_owner_id`, `r_owner_id`, `paper_id`.<br>- **`get_graph_for_paper` (`1575–1597`):** `MATCH (p:Paper {owner_id:$owner_id, paper_id:$paper_id})-[r]-(n:ResearchEntity {owner_id:$owner_id}) WHERE r.owner_id=$owner_id ... LIMIT 150` + Python post-check.<br>- **`get_graph` (`1612–1635`):** `MATCH (a:ResearchEntity {owner_id:$owner_id})-[r]->(b:ResearchEntity {owner_id:$owner_id}) WHERE r.owner_id=$owner_id RETURN a,r,b LIMIT $limit`.<br>- **`get_graph_search` (`1644–1655`):** `MATCH (n:ResearchEntity {owner_id:$owner_id}) WHERE toLower(n.name) CONTAINS toLower($query) ... LIMIT $limit`. | [`backend/pipeline.py:1465–1660`](../backend/pipeline.py#L1465-L1660) |
| **Cross-User Graph Traversal Assessment** | **Can paths accidentally connect separate users today?** For all Phase 5+ writes, **No**, because every node `key` incorporates `owner_id`, `MATCH`/`MERGE` binds `owner_id` on both endpoints and edges, and Python post-checks strip any leaked row. Pre-Phase-5 nodes missing `owner_id` remain isolated *unless* a query omits `owner_id` checks or future cross-user entity sharing is added unsafely. | [`backend/pipeline.py:1110–1111`](../backend/pipeline.py#L1110-L1111), [`1492–1495`](../backend/pipeline.py#L1492-L1495), [`1586–1589`](../backend/pipeline.py#L1586-L1589), [`1621–1623`](../backend/pipeline.py#L1621-L1623) |

### Supabase Authoritative Identity Anchor (Phase 8A–8C.2)

Per [`supabase/migrations/20261125171558_unified_research_data_model.sql`](../supabase/migrations/20261125171558_unified_research_data_model.sql) and [`20261126000001_resolve_or_create_paper_rpc.sql`](../supabase/migrations/20261126000001_resolve_or_create_paper_rpc.sql):

- `public.papers(id uuid PRIMARY KEY, owner_id uuid, ..., metadata jsonb)` enforces `unique (owner_id, id)` (`constraint papers_owner_id_id_key`) and RLS `owner_id = (select auth.uid())`.
- `public.paper_identifiers(id uuid, owner_id uuid, paper_id uuid, identifier_type, original_value, normalized_value, source_provider, is_primary)` enforces `unique (owner_id, identifier_type, normalized_value)` (`constraint paper_identifiers_unique_per_owner`) and foreign key `(owner_id, paper_id) -> papers(owner_id, id) on delete cascade`.
- `backend/paper_identity.py` exposes `resolve_or_create_paper()`, `get_owned_paper()`, `lookup_paper_ids_by_identifiers()`, and `get_identifiers_for_paper()`, all operating with `AuthenticatedCaller(user_id, access_token)` under PostgREST RLS (never `service_role`).
- Phase 8C.2 [`backend/main.py:221–247`](../backend/main.py#L221-L247) already populates `worker_metadata["internal_paper_id"] = str(paper_uuid)` before dispatching `ingest_paper()`, while keeping `worker_metadata["id"]` as the external indexing ID until Phase 8C.3.

---

## 4. Existing Identity and Owner-Provenance Gaps

| # | Severity | Gap Description | Verified Evidence |
|---|---|---|---|
| **G1** | **Critical** | **Vector & Graph records keyed by mutable external IDs, not canonical `paper_uuid`.** One owner ingesting via `https://openalex.org/W...` and later resolving/ingesting via `arxiv:...` or DOI under `_resolve_external_indexing_id()` / legacy keys fragments chunks and `:Paper` nodes across multiple external keys (`test_uuid_worker_keys_sqlite_on_uuid_while_chroma_and_neo4j_keep_external_id`). | [`backend/pipeline.py:963–964`](../backend/pipeline.py#L963-L964), [`1123–1151`](../backend/pipeline.py#L1123-L1151), [`backend/paper_identity.py:748–832`](../backend/paper_identity.py#L748-L832) |
| **G2** | **Critical** | **Retrieval endpoints drop JWTs and bypass Supabase UUID/alias resolution.** `/api/papers/{id}/chunks`, `/api/graph/paper`, `/api/graph/paper/{id}`, `/api/graph`, `/api/graph/search`, `/api/rag/query`, and `/api/chat` inject `get_current_user` (returning only `str` UUID) instead of `get_authenticated_caller`, passing unverified raw client strings directly to ChromaDB and Neo4j without checking `papers`/`paper_identifiers` ownership or expanding aliases to `paper_uuid`. | [`backend/main.py:294–296`](../backend/main.py#L294-L296), [`633–728`](../backend/main.py#L633-L728) |
| **G3** | **High** | **`source_chunk_id` discarded before Neo4j writes.** `_extract_graph()` sends `chunk_id` to the LLM (`1061`), validates `chunk = chunk_by_id.get(item.get("chunk_id"))` (`1087`), extracts `page` (`1104`), and omits `chunk_id` from relation payloads and `_write_graph()` (`1186–1196`). Extracted claims cannot trace back to the originating Chroma vector chunk. | [`backend/pipeline.py:1061`](../backend/pipeline.py#L1061), [`1087–1104`](../backend/pipeline.py#L1087-L1104), [`1186–1196`](../backend/pipeline.py#L1186-L1196) |
| **G4** | **High** | **Paper-scoped graph queries omit entity-to-entity relationships.** `_query_graph()` (`1479`) and `get_graph_for_paper()` (`1575`) match only `(p:Paper)-[r]-(n:ResearchEntity)`, silently excluding extracted `(Method)-[USES_DATASET]->(Dataset)` facts tagged with `r.paper_id` (which appear only in workspace-wide `get_graph()`). | [`backend/pipeline.py:1479–1485`](../backend/pipeline.py#L1479-L1485), [`1575–1578`](../backend/pipeline.py#L1575-L1578), [`1612`](../backend/pipeline.py#L1612) |
| **G5** | **High** | **Dual-keyed Neo4j relationship `evidence_id` and `Author` duplication across providers.** `evidence_id` hashes external `paper_id` (`1180–1181`), and `Author` keys differ between OpenAlex (`author.get("id")`) and arXiv (`sha256("Author\|ext\|name")`) (`1052`), creating duplicate `Author` nodes and differing `evidence_id` hashes for identical papers across providers. | [`backend/pipeline.py:1052`](../backend/pipeline.py#L1052), [`1180–1181`](../backend/pipeline.py#L1180-L1181) |
| **G6** | **Medium** | **Missing `chunk_index` and inconsistent `get_graph_for_paper()` edge IDs.** Chunks lack a monotonic `chunk_index` metadata integer for deterministic ordering; abstract-only chunks omit `page`; `get_graph_for_paper()` (`1596`) builds edge IDs without `evidence_id` (unlike `get_graph()` at `1630`), colliding on multi-evidence relations. | [`backend/pipeline.py:964`](../backend/pipeline.py#L964), [`1305–1310`](../backend/pipeline.py#L1305-L1310), [`1596`](../backend/pipeline.py#L1596), [`1630`](../backend/pipeline.py#L1630) |
| **G7** | **Medium** | **Historical ownerless / unmapped records lack quarantine classification.** Pre-Phase-5 records missing `owner_id` (or orphaned `owner_id`s not matching Supabase `papers`) have no formal quarantine ledger, telemetry count, or exclusion reporting. | [`docs/PHASE_8_INTERNAL_PAPER_ID_MIGRATION_PLAN.md:257–269`](PHASE_8_INTERNAL_PAPER_ID_MIGRATION_PLAN.md#L257-L269) |
| **G8** | **Medium** | **Frontend `localStorage` and React context still pass external `Paper.id` strings to RAG/Details until Stage 8E.** `SearchPage`, `ChatPage` (`contextPaperIds`), and `PaperDetailsPage` pass external provider IDs unless backend retrieval endpoints resolve external aliases transparently or return `paper_uuid` alongside `external_id`. | [`src/features/chat/ChatPage.tsx:95`](../src/features/chat/ChatPage.tsx#L95), [`src/features/graph/KnowledgeGraphPage.tsx:422–423`](../src/features/graph/KnowledgeGraphPage.tsx#L422-L423), [`src/services/api.ts:70`](../src/services/api.ts#L70) |

---

## 5. Proposed Target Data Models

The target model strictly decouples **internal identity** (`paper_uuid`), **external provider identity** (`external_id`), **ownership** (`owner_id`), **vector chunk identity** (`chunk_id`), and **graph provenance** (`source_paper_uuid`, `source_chunk_id`):

| Entity / Concept | Target Identifier Rule | Provenance & Metadata Fields | Constraints & Invariants |
|---|---|---|---|
| **1. Vector Record (`chunk_id`)** | Preserve historical `chunk_id` in place during backfill via `collection.update`; for new canonical writes post-cutover, compute `sha256(f"{owner_id}\|{paper_uuid}\|{kind}\|{page}\|{start}\|{body}")` (PDF) or `sha256(f"{owner_id}\|{paper_uuid}\|abstract\|{abstract}")` (abstract-only). *(See Architecture Decision D1 below on re-ingest cleanup vs re-keying.)* | `chunk_id` stays deterministic per `(owner_id, paper_uuid, content)`; record includes `chunk_index` (int), `content_sha256` (optional dedup digest), `page`, `section`, `access_type`. | Never change embeddings on metadata backfill; never infer `owner_id` from document text. |
| **2. Paper Identity in Vector Metadata** | `paper_id = str(paper_uuid)` **AND** explicit `paper_uuid = str(paper_uuid)` alongside preserved `external_id = canonical_external_id`. | `owner_id`, `paper_id` (`UUID`), `paper_uuid` (`UUID`), `external_id` (original indexing string), `doi`, `title`, `source`, `source_url`, `page`, `section`, `access_type`, `chunk_index`, `migrated_from_paper_id` (if backfilled), `migration_version`. | Never send `paper_uuid` to OpenAlex/arXiv; keep `external_id` & `doi` searchable and renderable in RAG citations. |
| **3. Graph `:Paper` Node** | `p.key = _scoped_graph_key(owner_id, "Paper", str(paper_uuid))` where hash input is `f"{owner_id}\|Paper\|{paper_uuid}"`. | Labels `:ResearchEntity:Paper`; properties: `key`, `type = "Paper"`, `owner_id`, `paper_uuid = str(paper_uuid)`, `paper_id = str(paper_uuid)`, `external_id = primary_external_id`, `external_ids = sorted(list[str])`, `name = title`, `source_url`, `doi`. | Global unique constraint on `(n:ResearchEntity).key` **+** range index on `:Paper(owner_id, paper_uuid)` (compatible with Community & Enterprise Neo4j `5.28+`; composite `UNIQUE` optional on Enterprise/Aura). |
| **4. Graph Entity Node (`Author`, `Method`, etc.)** | Strictly owner-scoped: `e.key = _scoped_graph_key(owner_id, entity_type, normalized_raw_key)`. **Never global / cross-user.** | Labels `:ResearchEntity:<EntityType>`; properties: `key`, `name`, `type`, `owner_id`. Standardize `Author` `raw_key` within an owner to reduce OpenAlex-vs-arXiv duplication (prefer canonical name slug or linked author alias inside `(owner_id, Author)`). | No non-`Paper` entity node holds another user's ID or leaks neighbor count across users. |
| **5. Graph Relationship Identity** | Deterministic per canonical paper + owner: `evidence_id = sha256(f"{owner_id}\|{paper_uuid}\|{source_key}\|{target_key}\|{relation_type}\|{source_chunk_id or 'metadata'}\|{evidence_text}").hexdigest()`. | `MERGE (s)-[r:{relation_type} {evidence_id:$evidence_id}]->(t)`; properties set cleanly (without changing relation types outside `ALLOWED_RELATIONS`). | Guaranteed idempotent `MERGE` regardless of which external alias triggered re-ingestion or backfill retry. |
| **6. Evidence / Provenance** | Embedded on relationship `r` (**Option G1 recommended** over `:Evidence` nodes): `r.source_paper_uuid = str(paper_uuid)`, `r.paper_id = str(paper_uuid)`, `r.source_chunk_id = chunk_id \| ""`, `r.external_id = external_id`, `r.owner_id = owner_id`, `r.evidence_id`, `r.evidence`, `r.page`, `r.extraction_method`, `r.source_kind = "chunk" \| "metadata"`. | Answers cleanly on every edge: (1) canonical paper (`source_paper_uuid`), (2) originating Chroma vector chunk (`source_chunk_id`, empty string + `source_kind="metadata"` for author/topic metadata edges), (3) owner (`owner_id`), (4) extraction method & page. | Preserves existing graph visualization & Cypher topology; compatible with `ALLOWED_RELATIONS` and `KnowledgeGraphPage.tsx`. |

---

## 6. ChromaDB Migration Design

### Evaluation: `collection.update` (In-Place Metadata Enrichment) vs Reinsertion

| Criterion | **Option V1 (Recommended): `collection.update` In-Place Metadata Migration + Re-Ingest Dedup** | Option V2: Re-Key & Re-Insert via `get(include=["embeddings"])` + `upsert` + `delete` |
|---|---|---|
| **Embedding Preservation** | 100% preserved untouched in Chroma index (`0` Embedding API calls, `0` vector drift). | Preserved *only* if embeddings are fetched cleanly over network (`include=["embeddings"]`) and passed verbatim; fails or drops precision on malformed segments. |
| **Document & Chunk ID Stability** | Original `chunk_id` stays unchanged (`collection.update(ids=batch_ids, metadatas=batch_metas)`), preserving exact `chunk_id` bindings when Neo4j backfills `source_chunk_id`. | Changes every historical `chunk_id` hash (`ext_id` -> `paper_uuid`); breaks any concurrent/stale reference unless Neo4j updates in lockstep. |
| **Failure / Partial Crash Safety** | Single atomic Chroma call per batch (`ids`, `metadatas`); retry is 100% idempotent (re-running `collection.update` with identical dict overwrites cleanly). | Non-atomic two-step (`upsert` new IDs -> `delete` old IDs); a crash between `upsert` and `delete` temporarily doubles vector counts and distorts HNSW top-k recall. |
| **Trade-off / Edge Case** | Historical `chunk_id` keeps its legacy SHA-256 preimage (`sha256(owner\|old_ext\|...)`). When the user later **re-ingests** the paper under `paper_uuid`, `_index_chunks()` must delete prior chunks matching `{"$and": [{"owner_id": owner_id}, {"paper_uuid": paper_uuid}]}` **only after** the replacement batch succeeds (after checking `_check_lease` / `LeaseLostError`). Also duplicates across two historical external aliases (`old_ext_1`, `old_ext_2`) are deduplicated explicitly via content hash before cutover. | Leaves uniform `sha256(owner\|paper_uuid\|...)` `chunk_id` format everywhere immediately after backfill cleanly deletes all legacy IDs. |

**Recommendation:** Adopt **Option V1** (`collection.update` in place) for existing chunks, paired with deterministic **duplicate-alias chunk deduplication** during Phase 8C.3a and **post-upsert obsolete-chunk cleanup** on future full re-ingestions.

### ChromaDB Authorized Resolution & Operation Matrix

All migration mapping strictly obeys:
`(owner_id, normalized external identifier) -> paper_uuid` resolved exclusively against the owner's `public.paper_identifiers` / `public.papers` rows. **Never** run global cross-owner external-ID lookups, and **never** assign a placeholder owner when `owner_id` is absent or invalid.

| Migration Operation | Existing State | Target State | Idempotency Mechanism | Failure Behavior | Validation Method | Rollback Behavior |
|---|---|---|---|---|---|---|
| **1. Ownerless / Malformed Record Triage** | Missing `owner_id`, non-UUID `owner_id`, or empty `paper_id`. | Unmodified in Chroma **or** logged to quarantine manifest (`reason="missing_owner"` / `"invalid_owner"`). Not given `paper_uuid`. | Deterministic `chunk_id` key recorded in quarantine ledger (`SKIPPED_QUARANTINE`). | Halts nothing; skipped cleanly and excluded from all owner queries (`where` always requires valid `owner_id`). | Verify quarantined chunks are unmutated (`count` unchanged) and absent from all authenticated RAG/chunk queries. | Zero mutation applied -> no rollback needed. |
| **2. Unmapped Alias Quarantine** | Valid `owner_id` UUID + external `paper_id`, but `(owner_id, identifier_type, normalized_value)` has **no row** in owner's `paper_identifiers`. | Metadata unchanged (`migration_status` untouched in Chroma; logged to quarantine manifest `"missing_supabase_mapping"`). | Keyed by `(chunk_id, external_id)` in quarantine ledger; safe to re-evaluate after user/admin sync. | Does **not** guess UUID or delete chunk; remains readable via dual-read only if explicitly authorized, or re-ingestable cleanly. | Confirm `(owner_id, external_id)` absent in Supabase and `quarantine_count` matches dry-run manifest. | Zero mutation applied. |
| **3. In-Place Metadata Enrichment (`collection.update`)** | Valid `owner_id`, `paper_id = ext_id`, no `paper_uuid`. | `paper_uuid = str(uuid)`, `paper_id = str(uuid)`, `external_id = original_ext_id`, `chunk_index = ordinal_or_sentinel`, `migrated_from_paper_id = original_ext_id`, `migration_version = "8c3"`. Embeddings & documents untouched. | Skip if already `meta.get("paper_uuid") == target_uuid and meta.get("paper_id") == target_uuid and meta.get("external_id") == ext_id`. Checkpoint cursor commits per batch (`batch_size=250`). | Retry batch up to 3x with exponential backoff on HTTP/Cloud transient errors; on hard failure, record failed batch in checkpoint DB without touching remaining batches. | Compare vector count per `(owner_id, paper_uuid)` against pre-migration sum across aliases; inspect `embeddings` / `documents` SHA-256 byte equality pre/post batch. | Restore original metadata dict (`paper_id = original_ext_id`, pop `paper_uuid`/`migrated_from_paper_id`/`migration_version`) from pre-migration backup snapshot JSONL using `collection.update`. |
| **4. Duplicate-Alias Vector Dedup** | Same `(owner_id, paper_uuid)` ingested earlier under both `ext_1` and `ext_2`, yielding identical `(page, start_or_text_sha256, document)`. | Single canonical representative chunk kept per content signature; redundant duplicate chunk IDs deleted **only after** Neo4j provenance relinks cleanly (`8C.3b` / post-acceptance cleanup). | Keep lexicographically smallest (or OpenAlex-preferred then smallest) `chunk_id` deterministically; record `replaced_by_chunk_id` in rollback backup. | If `backup_jsonl` flush fails, abort deletion (`0` chunks deleted). | Assert distinct content-signature count per `(owner_id, paper_uuid)` before == total chunks after dedup. | Re-upsert deleted duplicate chunk `{id, document, embedding, metadata}` verbatim from pre-delete backup snapshot. |
| **5. Post-Cutover New Chunk Writes (`_index_chunks`)** | `_chunks()` hashes external ID; `_index_chunks()` writes `paper_id = ext_id`. | `_chunks()` & abstract fallback require `paper_uuid` + `external_id`, hash `owner_id\|paper_uuid\|...`, write `paper_id = paper_uuid`, `paper_uuid = paper_uuid`, `external_id = ext_id`, `chunk_index = idx`, preserving `page`/`section`/`doi`/`source`/`source_url`/`access_type`. | After lease verification (`heartbeat_cb`), `collection.upsert` writes new chunks first; only then deletes older chunks for `(owner_id, paper_uuid)` whose `id not in new_chunk_ids`. | Lease lost -> abort before `upsert` and before `delete` (`LeaseLostError`); partial write leaves old or new valid chunks under `paper_uuid`. | Assert all newly ingested chunks match `paper_id == paper_uuid == internal_paper_id` and never `external_id == internal_paper_id`. | Roll back application code / feature flag `WRITE_CANONICAL_CHROMA_IDS=false` if needed before retiring dual-read. |

---

## 7. Neo4j Migration Design

### Target Graph Identity, Constraints & Edition Compatibility

1. **Paper Node Identity `(owner_id, paper_uuid)`:**
   - Primary key property remains `p.key = _scoped_graph_key(owner_id, "Paper", str(paper_uuid))` (SHA-256 of `f"{owner_id}\|Paper\|{paper_uuid}"`).
   - Why retain single-property `p.key` alongside `(p.owner_id, p.paper_uuid)`?
     - Existing constraint `researchgraph_entity_key` (`FOR (n:ResearchEntity) REQUIRE n.key IS UNIQUE`, [`backend/pipeline.py:1140`](../backend/pipeline.py#L1140)) works identically across **Neo4j Community Edition, Enterprise Edition, and AuraDB**.
     - By contrast, multi-property `REQUIRE (p.owner_id, p.paper_uuid) IS UNIQUE` / `NODE KEY` is an **Enterprise/Aura-only** Cypher constraint that raises an administration error on Neo4j Community Edition!
     - **Target DDL (Edition-Safe Default):**
       - Keep `CREATE CONSTRAINT researchgraph_entity_key IF NOT EXISTS FOR (n:ResearchEntity) REQUIRE n.key IS UNIQUE`.
       - Add range indexes on ALL Neo4j `5.28+` editions (Community + Enterprise):
         - `CREATE INDEX paper_owner_uuid_idx IF NOT EXISTS FOR (p:Paper) ON (p.owner_id, p.paper_uuid)`
         - `CREATE INDEX paper_owner_paper_id_idx IF NOT EXISTS FOR (p:Paper) ON (p.owner_id, p.paper_id)`
         - `CREATE INDEX entity_owner_type_idx IF NOT EXISTS FOR (n:ResearchEntity) ON (n.owner_id, n.type)`
       - Optionally (Enterprise/Aura only, gated by server edition probe): `CREATE CONSTRAINT paper_owner_uuid_unique IF NOT EXISTS FOR (p:Paper) REQUIRE (p.owner_id, p.paper_uuid) IS UNIQUE`.
2. **External ID Preservation on `:Paper`:**
   - Set `p.paper_uuid = $paper_uuid`, `p.paper_id = $paper_uuid`, `p.external_id = $external_id`, `p.external_ids = $external_ids`, `p.type = "Paper"`, `p.doi = coalesce($doi, p.doi, "")`, `p.source_url = coalesce($source_url, p.source_url, "")`, `p.owner_id = $owner_id`.
3. **Entity Ownership & Deduplication Assessment:**
   - **Never share entity nodes across users.** Retaining owner-scoped keys (`_scoped_graph_key(owner_id, entity_type, raw_key)`) guarantees that User A's extracted `Method` or `Author` neighbors, relation counts, and private entity labels can **never** leak to User B—even if a single Cypher `WHERE` predicate is accidentally omitted on an adjacent traversal. Cross-user shared entities would turn every 2-hop graph expansion into an oracle disclosing which other users study the same method/author and create concurrent update races on shared entity properties.
   - **Within the same owner:** Canonicalize `Author` `raw_key` consistently (`normalized_name_slug` paired with author external ID mapping per owner, or normalized `Author|{name.casefold()}` when merging OpenAlex + arXiv ingests for the same paper) so arXiv ingestion and OpenAlex ingestion for the same owner do not create duplicate `Author` nodes for the same researcher.
4. **Evidence Representation Trade-Offs (Relationship Properties vs Explicit `:Evidence` Nodes):**

| Evaluation Axis | **Option G1 (Recommended): Evidence as Relationship Properties** | Option G2: Explicit `:Evidence` Reification Nodes |
|---|---|---|
| **Graph Schema** | `(s)-[r:{ALLOWED_RELATION} {evidence_id, owner_id, paper_id: paper_uuid, source_paper_uuid: paper_uuid, source_chunk_id, external_id, evidence, page, extraction_method, source_kind}]->(t)` | `(p:Paper)-[:HAS_EVIDENCE]->(ev:Evidence {key, owner_id, source_paper_uuid, source_chunk_id, external_id, evidence, page, extraction_method})-[:EVIDENCE_OF]->(t)` (plus `:Chunk` / source entity link) |
| **Fit with Current Codebase (`backend/pipeline.py`)** | Directly extends `_write_graph()` (`1180–1196`) and `_extract_graph()` (`1087–1104` stops discarding `chunk["id"]`). Preserves `ALLOWED_RELATIONS` (`52–55`) and `ALLOWED_ENTITY_TYPES` (`56`) verbatim. | Requires expanding allowlists, rewriting `_extract_graph()`, `_write_graph()`, `_query_graph()`, `get_graph_for_paper()`, and `get_graph()` completely. |
| **Frontend Compatibility (`KnowledgeGraphPage.tsx`)** | 100% compatible: `get_graph()` and `get_graph_for_paper()` continue returning semantic entity nodes + typed relation edges; adding `source_chunk_id` & `source_paper_uuid` enriches inspector drawers cleanly. | Breaks `KnowledgeGraphPage.tsx` (`144`): every `:Evidence` node renders as a visual node cluttering the canvas unless backend hides/projects it back into edges. |
| **Cardinality & Performance** | `1x` edge per extracted fact. Low storage overhead; fast bounded Cypher traversal without 2-hop `:Evidence` fan-out. | `2x–3x` nodes and `2x` relationships; forces multi-hop filtering on every RAG graph lookup (`_query_graph`). |
| **Chunk Provenance Completeness** | Retains `source_paper_uuid`, `source_chunk_id` (populated for all chunk-extracted relations; `""` + `source_kind="metadata"` for author/topic links), `owner_id`, `extraction_method`, `page`, `evidence`. | Natural if one claim needs links to 5+ heterogeneous chunks simultaneously without parallel edges; unnecessary for 1-excerpt-per-relation LLM extraction (`1061–1091`). |

**Recommendation:** Implement **Option G1** (`r.source_paper_uuid`, `r.source_chunk_id`, `r.external_id`, `r.owner_id`, `r.evidence_id`, `r.extraction_method`, `r.page`, `r.evidence`, `r.source_kind`) alongside fixing `_query_graph()` and `get_graph_for_paper()` to traverse **both** 1-hop `(:Paper {paper_id: $paper_uuid})-[r]-()` edges **and** entity-to-entity edges `()-[r {owner_id: $owner_id, source_paper_uuid: $paper_uuid}]->()` matching the paper's `paper_uuid`. Also include `evidence_id` in `get_graph_for_paper()` edge IDs (`sha256((paper_key + relation + entity_key + evidence_id).encode()).hexdigest()[:20]`) matching `get_graph()` (`1630`).

### Safe, Non-Detaching Paper-Node Migration Procedure

Because `neo4j>=5.28,<7.0` (`backend/requirements.txt:5`) must run cleanly without assuming APOC plugins (`apoc.refactor.mergeNodes`), migrating a Paper node **without accidentally detaching or duplicating entity relationships** uses deterministic typed Cypher per `ALLOWED_RELATIONS`:

```mermaid
flowchart TD
    A["1. Resolve (owner_id, legacy external_ids) -> paper_uuid via Supabase"] --> B["2. MERGE canonical (:ResearchEntity:Paper {key: scoped(owner_id, Paper, paper_uuid)})"]
    B --> C["3. Rewrite Entity-to-Entity edges where r.owner_id=owner_id AND r.paper_id IN legacy_ids -> set source_paper_uuid, paper_id=paper_uuid, deterministic evidence_id"]
    C --> D["4. For each rel_type in ALLOWED_RELATIONS: copy/MERGE (canonical_p)-[r_new {evidence_id: canonical_ev_id}]-(entity) preserving all provenance"]
    D --> E["5. Reconcile exact fact count on canonical_p + entity edges for (owner_id, paper_uuid)"]
    E -->|Count verified| F["6. Delete old duplicate external (:Paper) nodes & superseded alias edges inside verified cleanup pass"]
    E -->|Mismatch| G["Abort paper transaction, log to quarantine, preserve legacy graph intact"]
```

Key guarantees inside each `session.execute_write` transaction per `(owner_id, paper_uuid)`:
1. **No APOC dependency:** Iterating `ALLOWED_RELATIONS` in Python (`9` closed types) emits safe, allowlist-validated Cypher `MERGE` statements (`s)-[r_new:{rel_type} {evidence_id: $new_ev_id}]->(t)` copying `evidence`, `page`, `extraction_method`, `source_chunk_id`, `external_id`, `owner_id`, `source_paper_uuid = $paper_uuid`, `paper_id = $paper_uuid`.
2. **Entity-to-entity preservation:** Relationships between non-Paper entities (`Method -[USES_DATASET]-> Dataset`) carry `r.paper_id = ext_id`; Step 3 updates their `r.paper_id = $paper_uuid`, `r.source_paper_uuid = $paper_uuid`, `r.external_id = coalesce(r.external_id, old_paper_id)`, and deduplicates if identical semantic facts were previously created under `ext_1` and `ext_2`.
3. **Deterministic `evidence_id` recomputation:** Compute `sha256(f"{owner_id}|{paper_uuid}|{new_source_key}|{new_target_key}|{rel_type}|{source_chunk_id or 'metadata'}|{evidence}")` so migrating `ext_1` and `ext_2` collapses duplicate edges cleanly on `MERGE` instead of creating parallel duplicate edges.
4. **Strict non-detaching rule:** Legacy `:Paper` nodes (`old_p.key != canonical_key`) and old outgoing/incoming edges are **never detached before** Step 5 verifies that every distinct `(relation_type, other_node_key, evidence_hash)` has materialized on `canonical_p`. Any non-`ALLOWED_RELATIONS` edge encountered on `old_p` aborts removal of `old_p` and quarantines the paper cleanly.

---

## 8. Owner Isolation Model

### Dual-User Isolation Guarantee Matrix

Assume two distinct authenticated Supabase users (`USER_A`, `USER_B`), where both ingest identical DOI `10.48550/arXiv.1706.03762` -> resolving in Supabase under RLS to `uuid_a != uuid_b`:

| Security Property | Mechanism Enforced in Target Architecture | Fail-Closed Guardrail |
|---|---|---|
| **User A vectors isolated from User B vectors** | `chunk_id` hashes `owner_id`; Chroma `where` enforces `$and: [{"owner_id": caller.user_id}, {"paper_id": {"$in": authorized_uuids}}]`; Python post-filter validates `meta["owner_id"] == owner_id and meta["paper_id"] in allowed_set`. | Empty `authorized_uuids` returns `[]` before calling Chroma or OpenAI Embeddings (`test_rag_empty_scope_never_runs_an_unfiltered_vector_query`). |
| **User A graph isolated from User B graph** | Node `.key` hashes `owner_id`; every Cypher `MATCH`/`MERGE` requires `owner_id = $owner_id` on source node, target node, **and** relationship `r`; Python post-filter validates all returned `owner_id` properties. | Missing/invalid `owner_id` raises `PipelineError` in `_require_owner_id()` (`backend/pipeline.py:197–200`). |
| **Identical external IDs never collide** | User A `(USER_A, doi, 10.48550/...) -> uuid_a`; User B `(USER_B, doi, 10.48550/...) -> uuid_b`. Chroma `paper_uuid` & Neo4j `:Paper.key` derive from distinct `(owner_id, paper_uuid)`. | `paper_identifiers` `UNIQUE (owner_id, identifier_type, normalized_value)` isolates alias lookup per caller JWT. |
| **Entity deduplication cannot leak cross-user facts** | All non-Paper entities (`Author`, `Method`, `Concept`, etc.) remain strictly partitioned by `owner_id` in `_scoped_graph_key(owner_id, type, raw_key)`. Zero shared cross-tenant nodes exist. | Cross-user shared entities prohibited explicitly. |
| **UUID authorization before vector/graph access** | Upgrade retrieval endpoints (`main.py:633–728`) from `get_current_user` to `get_authenticated_caller`. Incoming UUIDs check `get_owned_paper(caller, uuid)` under user JWT (`RLS`); foreign or absent UUIDs immediately return `404 Not Found` (single-paper routes) or filter out safely without oracle disclosure (`rag`). | Never use `SUPABASE_SERVICE_ROLE_KEY` in FastAPI request/retrieval handlers (`main.py`). |
| **Background tasks use verified `owner_id` without JWTs** | `ingest` passes verified `(caller.user_id, paper_uuid, worker_metadata, job_id)` from synchronous auth/identity resolution into `BackgroundTasks`; workers never read `owner_id` from request payloads or Chroma/Neo4j metadata blindly (`_index_chunks` & `_write_graph` overwrite `owner_id`). | Lease fencing (`job_id`) stops stale workers before Chroma `upsert` and before every Neo4j write transaction. |

---

## 9. Conflict and Duplicate Handling

All 12 edge cases are partitioned into deterministic automatic resolution vs explicit quarantine (no guessing of ownership or canonical UUIDs; zero cross-owner merges):

| # | Scenario | Resolution Policy | Disposition |
|---|---|---|---|
| **1** | **Two external IDs mapping to one canonical paper** (e.g., owner has chunks/nodes under both `W2626778328` and `arxiv:1706.03762`, both linked to `uuid_1` in Supabase) | Map both aliases to `uuid_1`. In ChromaDB, enrich metadata to `paper_uuid=uuid_1, paper_id=uuid_1`, then deduplicate identical `(page, text_sha256)` chunks keeping oldest/primary. In Neo4j, `MERGE` into single `Paper(uuid_1)`, remap edges with canonical `evidence_id` (merging duplicates), remove redundant `:Paper` node after count check. | **Automatic** |
| **2** | **One external ID mapping to multiple papers/records for the same owner** (e.g., Supabase `P0409` / `AliasConflictError` across distinct owned UUIDs, or conflicting Chroma metadata for same `external_id`) | Never auto-merge or pick arbitrarily (`docs/PHASE_8_INTERNAL_PAPER_ID_MIGRATION_PLAN.md:273`). Freeze affected records, log conflicting `(owner_id, external_id, candidate_paper_uuids)` in conflict manifest. | **Quarantine (Manual Review)** |
| **3** | **Same DOI used by two different owners (`USER_A`, `USER_B`)** | Look up `(USER_A, doi)` -> `uuid_a` and `(USER_B, doi)` -> `uuid_b` strictly independently. | **Automatic (Isolated)** |
| **4** | **Duplicate historical `:Paper` nodes for one `(owner_id, paper_uuid)`** | Copy/merge all unique typed relationships + metadata properties (`external_ids` union, prefer non-empty `doi`/`title`/`source_url`) onto canonical `:Paper {key: scoped(owner_id, Paper, paper_uuid)}`, verify count parity, delete duplicate `:Paper` shells. | **Automatic** |
| **5** | **Duplicate vector chunks (same text, page, owner, canonical `paper_uuid`)** | Rank deterministically: prefer chunk whose `external_id` matches primary identifier, then earliest/lowest `chunk_id`. Retain winner + preserve backup JSONL snapshot before deleting duplicate IDs. | **Automatic (with Backup)** |
| **6** | **Missing or malformed `owner_id` metadata** (pre-Phase-5 ownerless records or non-UUID `owner_id`) | Never adopt, assign a user, or migrate into `papers`. Log record ID/count into `"missing_owner"` quarantine manifest. Remains invisible to all `owner_id`-filtered queries. | **Quarantine (Do Not Adopt/Delete)** |
| **7** | **Missing Supabase alias mapping** (valid `owner_id`, external `paper_id` absent from caller's `paper_identifiers`) | Never run global OpenAlex/arXiv resolution during unattended backfill without explicit policy sign-off; log to `"missing_alias_mapping"` quarantine. Becomes resolvable automatically when that owner re-ingests via 8C.2 or runs authorized user sync. | **Quarantine (unless Decision D3 allows authorized user backfill)** |
| **8** | **Orphan graph entities** (non-`Paper` `:ResearchEntity` node with valid `owner_id` and degree `0`, i.e., no relationships remaining) | Retain untouched with `owner_id` intact or tag in audit inventory (`orphan_entities`); do not delete automatically unless separate GC approved later. | **Audit Log / Retain Safe** |
| **9** | **Orphan relationships** (relationship whose `r.paper_id` is empty/unmapped or whose `r.owner_id != endpoint.owner_id`) | Cross-owner or missing-owner edge: **Quarantine immediately** and alert as Security/Integrity Violation (`Critical`). Unmapped external `r.paper_id` matching endpoint `owner_id`: hold in `"unmapped_relation"` quarantine without deleting. | **Quarantine / Alert** |
| **10** | **Missing chunk provenance on historical Neo4j edges** | Backfill sets `r.source_paper_uuid = uuid`, `r.paper_id = uuid`; set `r.source_chunk_id = ""` and `r.source_kind = "metadata"` for `AUTHORED_BY`/`HAS_TOPIC`, or `"legacy_unknown_chunk"` (with exact content match attempt against migrated owner chunks *only* if unambiguous 1-to-1 substring match exists, otherwise `""` / `"legacy_unlinked_chunk"`). Never fabricate `chunk_id`. | **Automatic (Honest Null/Sentinel)** |
| **11** | **Conflicting metadata across aliases** (e.g., stale `title` or `doi` on arXiv chunk vs OpenAlex chunk) | Supabase `public.papers` record is authoritative for canonical bibliographic `title`/`doi`/`source_url` on `:Paper`; preserve per-chunk `external_id`, `page`, `section`, `access_type`, and `source_url` verbatim so chunk provenance never lies about PDF/abstract origin. | **Automatic (Supabase Paper Authoritative + Chunk Origin Preserved)** |
| **12** | **Partially migrated records** (e.g., batch interrupted mid-Chroma or Neo4j migrated before Chroma dedup) | Every transform checks current target state (`paper_uuid`, `key == canonical_paper_key`, checkpoint cursor) and executes idempotent `collection.update` / `MERGE` without duplicating records or losing existing attributes. | **Automatic (Idempotent Resume)** |

---

## 10. Detailed Migration Sequence

### Phased Subphase Split (`8C.3a` -> `8C.3b` -> `8C.3c`)

ChromaDB and Neo4j migrations are safer when split into separate deployable subphases backed by shared inventory/mapping tooling:

```mermaid
flowchart LR
    P0["Stage A-C: Inventory, Supabase Mapping & Dry-Run Manifest (Read-Only)"] --> S1["Subphase 8C.3a: ChromaDB Canonical Writes + In-Place Backfill + Dual-Read RAG/Chunks"]
    S1 --> S2["Subphase 8C.3b: Neo4j Canonical (:Paper) + source_chunk_id + Non-Detaching Backfill"]
    S2 --> S3["Subphase 8C.3c: Retrieval Routes get_authenticated_caller Cutover & Legacy Alias Retirement"]
```

### Step-by-Step Execution Strategy (Phases A–H)

1. **Phase A — Pre-Migration Inventory (Read-Only):**
   - Scan Chroma collection in paginated batches (`collection.get(limit=500, offset=..., include=["metadatas"])`): record total chunks, chunks per `owner_id`, distinct external `paper_id`s, already-migrated chunks (`paper_uuid` present), and missing/invalid `owner_id` counts.
   - Query Neo4j read-only (`session.execute_read`): count `:Paper` nodes, non-`Paper` `:ResearchEntity` nodes, total relationships by `type(r)`, records per `owner_id`, nodes/edges missing `owner_id` or `paper_id`, duplicate `(owner_id, paper_id)` `:Paper` nodes, and cross-owner edges (`startNode.owner_id <> endNode.owner_id` or `r.owner_id <> node.owner_id`).
2. **Phase B — Owner-Scoped Canonical Mapping:**
   - For each valid `(owner_id, external_id)` discovered in Phase A, parse via `parse_external_identifier()` (`backend/identifiers.py`) cleanly without global cross-owner queries.
   - Resolve `(owner_id, identifier_type, normalized_value)` against `public.paper_identifiers` -> `paper_uuid` (flagging any missing alias or `P0409` multi-paper collision into quarantine; **never** fabricate UUIDs).
3. **Phase C — Dry-Run Manifest (Zero Mutation):**
   - Emit deterministic JSONL manifest (`migration_manifest.jsonl`) + summary JSON (`expected_chroma_updates`, `expected_chroma_dedup_deletes`, `expected_neo4j_paper_merges`, `expected_neo4j_rel_updates`, `quarantine_counts` by reason).
   - Abort gate if unexpected conflicts or cross-owner anomalies appear (`quarantine` review before touching any live data).
4. **Phase D — ChromaDB Migration (`Subphase 8C.3a`):**
   - **Code changes (new writes):** Pass `paper_uuid` + `external_id` explicitly into `_chunks()` / abstract-fallback / `_index_chunks()`; stamp `paper_uuid`, `paper_id = str(paper_uuid)`, `external_id`, `chunk_index`, and clean up superseded chunks of `(owner_id, paper_uuid)` after successful upsert + lease verification.
   - **Backfill:** Paginate mapped `SAFE` records (`batch_size = 250` locally, `100` on Chroma Cloud / HTTP with rate-limit jitter), snapshot pre-migration `{id, document, metadata}` (and embeddings if any row is queued for dedup deletion) to local backup JSONL, run `collection.update(ids=..., metadatas=...)`, commit batch cursor in SQLite checkpoint store (`RESEARCHGRAPH_DATA_DIR/migration_state.sqlite3`). Retry transient HTTP `429/502/503` with bounded exponential backoff.
   - Enable owner-scoped **dual-read** in `_query_chunks()` and `get_paper_chunks()` (`$or: [{"paper_uuid": paper_uuid}, {"$and": [{"paper_id": {"$in": owner_external_aliases}}, {"paper_uuid": {"$exists": false}}]}]`, checking `Chroma $or` compatibility across local/Cloud or unifying via Python post-merge of two filtered queries per owner!) — **note:** verify `paper_uuid` vs `paper_id IN all_ids` in Chroma `where`: filtering `{"$and": [{"owner_id": owner_id}, {"paper_id": {"$in": [str(paper_uuid), *owner_external_aliases]}}]}` uses Chroma's existing `$and` + `$in` operators cleanly with **zero duplicate results** once records update in place and deduplicate in Python by `chunk_id`!
5. **Phase E — Neo4j Migration (`Subphase 8C.3b`):**
   - **Constraints & Indexes first (idempotent):** Keep `researchgraph_entity_key` (`n.key IS UNIQUE`), create `paper_owner_uuid_idx`, `paper_owner_paper_id_idx`, `entity_owner_type_idx`.
   - **Code changes (new writes):** Fix `_extract_graph()` (`1087–1104`) to emit `source_chunk_id` (`chunk["id"]` or `""`), update `_write_graph()` (`1114–1202`) to write `:Paper` keyed by `(owner_id, "Paper", paper_uuid)` with `paper_id = str(paper_uuid)`, `paper_uuid`, `external_id`, `type = "Paper"`, deterministic `evidence_id`, and `r.source_paper_uuid` + `r.source_chunk_id`. Update `_query_graph()`, `get_graph_for_paper()`, and `get_graph()` to traverse/project `paper_uuid` + entity-to-entity paper edges safely and include `evidence_id` in edge IDs.
   - **Backfill (chunked per 50 papers per tx or 1 `(owner_id, paper_uuid)` atomic write tx):** Execute non-detaching Paper migration + relation provenance rewrite + verified legacy `:Paper` merge cleanup cleanly, updating checkpoint cursor per `(owner_id, paper_uuid)`.
6. **Phase F — Validation Gate:**
   - Run automated read-only count/invariant assertions + RAG & KG smoke queries comparing pre-migration inventory vs post-migration counts, verifying `0` missing embeddings, `0` detached entity edges, `0` cross-owner edges, and 100% mapped chunk/edge provenance parity.
7. **Phase G — Cutover (`Subphase 8C.3c`):**
   - Upgrade all retrieval routes in `backend/main.py` (`633–728`) from `get_current_user` to `get_authenticated_caller`, resolving any UUID via `get_owned_paper` (`404` if foreign/absent on single-paper routes) and external IDs via `lookup_paper_ids_by_identifiers` + `get_identifiers_for_paper`.
   - Once Phase F reaches `100%` of safe records across Chroma and Neo4j (and dual-read hits `0` fallback alias matches over staging verification window), switch reads cleanly to strict `paper_uuid` (retaining `external_id` and `doi` in citation/node DTOs for UI rendering).
8. **Phase H — Controlled Cleanup & Rollback Readiness:**
   - Keep pre-migration backup snapshots (`backup_chroma_*.jsonl`, `backup_neo4j_*.json`), quarantined legacy records, and Neo4j `legacy_paper_id` breadcrumbs intact until post-cutover acceptance sign-off completes. **Never** delete quarantined records automatically.

---

## 11. Rollback and Recovery

| Store / Failure Mode | Backup Before Mutation | Checkpoint & Resume | Rollback Procedure |
|---|---|---|---|
| **ChromaDB Backfill Crash** | Write immutable local backup JSONL per batch (`chunk_id`, original `metadata`, `document`, and `embedding` only when targeted for dedup deletion) + copy `chroma.sqlite3` directory on persistent disk. | Record `(batch_id, status, last_chunk_id, checksum)` inside local `migration_state.sqlite3` (NOT `status.sqlite3`, avoiding lock contention with active ingestion leases!). Resume skips committed batches and inspects idempotently on restart. | Reverse-replay `collection.update(ids=..., metadatas=original_metadatas)` from backup JSONL (and re-upsert any dedup-deleted rows with saved embeddings), or restore `chroma/` directory snapshot cleanly. |
| **Neo4j Backfill Crash / Mid-Transaction Error** | Export pre-migration JSON snapshot of all affected `(owner_id, paper_uuid)` subgraphs (nodes, labels, properties, typed relationships). | Each `(owner_id, paper_uuid)` runs inside a single `session.execute_write` ACID transaction; partial graph failure rolls back that paper automatically while checkpoint ledger saves committed `paper_uuid`s. | Before old `:Paper` shell deletion completes: abort/replay cleanly. Post-cleanup rollback: execute compensating Cypher transaction from backup JSON to recreate external `:Paper` nodes, restore `r.paper_id = r.legacy_paper_id` / `external_id`, and revert `evidence_id`. |
| **Application Regression Post-Cutover** | Feature flags (`CHROMA_DUAL_READ`, `NEO4J_DUAL_READ`) and untouched old metadata backups (`external_id`, `legacy_paper_id`) keep compatibility intact during rollout. | N/A (code-level revert + read-flag toggle). | Toggle retrieval back to dual-read (`[paper_uuid, *external_aliases]`) or revert FastAPI release while keeping already-migrated UUID metadata readable. |

---

## 12. Testing and Acceptance Criteria

### Quantitative Acceptance Thresholds

| Metric | Target Acceptance Threshold |
|---|---|
| Cross-owner data leakage (Chroma & Neo4j) | **0 rows / 0 nodes / 0 edges** across all two-user isolation tests & live DB validation queries |
| Mapped Chroma embedding preservation | **100.0%** vector & document text byte-equality on migrated chunks (`0` re-embeddings called) |
| Mapped Paper-to-Edge non-detachment in Neo4j | **`migrated_fact_count >= pre_distinct_fact_count`**, **`0` orphaned paper relationships** |
| Chunk-to-Graph provenance (newly ingested post-8C.3b) | **100%** of LLM-extracted relations carry valid `source_paper_uuid == paper_uuid` and non-empty `source_chunk_id` matching an existing owner chunk in Chroma (`100%` of metadata edges carry `source_kind="metadata"`) |
| Idempotent re-run delta | Running migration backfill twice produces **`0` net node/edge/chunk creation on 2nd run** |
| Ownerless / unmapped record safety | **0** ownerless or unmapped records silently adopted, guessed, or deleted |
| Full backend regression + live Postgres gate | **100%** pass (`0` skipped tests in live Supabase suite when `REQUIRE_LIVE_IDENTITY_TESTS=1`) |

### Validation Queries (Post-Migration Verification)

**1. Neo4j Validation Cypher Queries (Read-Only):**
- *Detect any cross-owner edge leak (`must return 0`):*
  ```cypher
  MATCH (a:ResearchEntity)-[r]->(b:ResearchEntity)
  WHERE a.owner_id IS NULL OR b.owner_id IS NULL OR r.owner_id IS NULL
     OR a.owner_id <> b.owner_id OR r.owner_id <> a.owner_id
  RETURN count(r) AS invalid_owner_edges
  ```
- *Detect migrated `:Paper` nodes missing UUIDs or duplicating `(owner_id, paper_uuid)` (`must return 0` post-8C.3b cleanup):*
  ```cypher
  MATCH (p:Paper)
  WHERE p.owner_id IS NOT NULL
  WITH p.owner_id AS owner_id, p.paper_uuid AS paper_uuid, collect(p) AS nodes
  WHERE paper_uuid IS NULL OR size(nodes) > 1
  RETURN owner_id, paper_uuid, size(nodes) AS duplicate_count
  ```
- *Detect duplicate parallel identical facts between same endpoints & relation type:*
  ```cypher
  MATCH (s:ResearchEntity)-[r]->(t:ResearchEntity)
  WHERE r.owner_id IS NOT NULL
  WITH r.owner_id AS owner_id, s.key AS sk, type(r) AS rel, t.key AS tk, r.evidence AS ev, count(r) AS c
  WHERE c > 1
  RETURN owner_id, sk, rel, tk, c
  ```

**2. ChromaDB Validation Check (Read-Only Python Verification):**
- Paginate all chunks via `collection.get(limit=500, offset=..., include=["metadatas", "documents"])`: verify every chunk NOT in quarantine satisfies: `is_valid_uuid(meta["owner_id"])`, `is_valid_uuid(meta["paper_uuid"])`, `meta["paper_id"] == meta["paper_uuid"]`, and `bool(meta.get("external_id"))`; assert count per `(owner_id, paper_uuid)` matches manifest expectation (`total_chunks - dedup_deleted - quarantined`).

### Required Test Matrix (`backend/tests/`)

| Suite | Required Test Scenarios |
|---|---|
| **ChromaDB (`test_pipeline.py` & backfill tests)** | - Metadata backfill preserves exact vector embeddings, documents, and `chunk_id`s (`0` `EmbeddingProvider.embed` calls).<br>- Idempotent repeated migration batches (2nd run is a strict no-op).<br>- Interrupted batch checkpoint resume after injected mid-batch failure recovers missed batches with zero duplicate chunks.<br>- Duplicate chunks across OA + arXiv aliases for same owner deduplicate deterministically after backup snapshot.<br>- Missing `owner_id` & unmapped alias quarantine remain untouched and excluded from RAG.<br>- Cross-user retrieval isolation: `USER_A` and `USER_B` ingest same DOI -> separate `uuid_a != uuid_b`; `USER_A` RAG/chunk queries never surface `USER_B` chunks.<br>- Missing/empty `owner_id` fails closed before querying Chroma. |
| **Neo4j (`test_pipeline.py` & backfill tests)** | - Canonical `:Paper` creation sets `(owner_id, paper_uuid)`, `paper_id=paper_uuid`, `external_id`, `type="Paper"`, `_scoped_graph_key(owner_id, "Paper", paper_uuid)`.<br>- Duplicate `:Paper` nodes across aliases merge cleanly onto single canonical `:Paper` without detaching or duplicating outgoing, incoming, or entity-to-entity relationships.<br>- Relationship provenance: LLM-extracted edges persist `source_chunk_id`, `source_paper_uuid`, `external_id`, `owner_id`, `evidence_id`; metadata edges persist `source_kind="metadata"`.<br>- Entity ownership isolation: identical author/method names under `USER_A` and `USER_B` remain distinct scoped nodes (`key_a != key_b`), zero cross-user graph traversal paths.<br>- Cross-user & ownerless edge rejection on `_query_graph`, `get_graph_for_paper`, `get_graph`, `get_graph_search`.<br>- Orphan & unmapped handling: ownerless nodes/edges quarantined safely without mutation; partial migration failure rolls back cleanly per paper.<br>- `_query_graph` and `get_graph_for_paper` surface entity-to-entity edges belonging to the target `paper_uuid`, and `get_graph_for_paper` edge IDs include `evidence_id`. |
| **API & E2E (`test_api.py`, `test_paper_identity.py`)** | - Same DOI ingested by `USER_A` and `USER_B`: distinct canonical UUIDs, isolated SQLite leases, isolated Chroma chunks, isolated Neo4j subgraphs.<br>- Single owner discovers paper via OpenAlex, saves/queries via DOI/arXiv/UUID -> resolves one `paper_uuid`, hybrid RAG returns chunks + graph evidence + UUID citations with preserved `external_id`/`doi`.<br>- Foreign UUID on `/api/papers/{id}/chunks`, `/api/graph/paper`, `/api/graph/paper/{id}` returns `404 Not Found` (`get_owned_paper` under RLS JWT).<br>- Retry after simulated mid-backfill interruption completes parity checks cleanly. |

---

## 13. Exact Source File and Line References

| File | Verified Lines | Relevant Symbols / Observed Behavior |
|---|---|---|
| [`backend/pipeline.py`](../backend/pipeline.py) | [`46–56`](../backend/pipeline.py#L46-L56) | `CHUNK_SIZE=1800`, `CHUNK_OVERLAP=240`, `ALLOWED_RELATIONS`, `ALLOWED_ENTITY_TYPES` |
| [`backend/pipeline.py`](../backend/pipeline.py) | [`138–140`](../backend/pipeline.py#L138-L140), [`197–206`](../backend/pipeline.py#L197-L206) | `_root()` (`RESEARCHGRAPH_DATA_DIR`, default `./data/researchgraph`), `_require_owner_id()`, `_require_paper_id()` (`PipelineError` fail-closed guards) |
| [`backend/pipeline.py`](../backend/pipeline.py) | [`948–968`](../backend/pipeline.py#L948-L968) | `_chunks()` (`chunk_id` hashes `owner_id \| metadata['id'] \| page \| start \| body`; `paper_id = metadata['id']`) |
| [`backend/pipeline.py`](../backend/pipeline.py) | [`971–1005`](../backend/pipeline.py#L971-L1005) | `EmbeddingProvider` (`EMBEDDING_MODEL`, default `text-embedding-3-small`; `LLM_MODEL`, default `gpt-4o-mini`) |
| [`backend/pipeline.py`](../backend/pipeline.py) | [`1007–1029`](../backend/pipeline.py#L1007-L1029) | `_chroma_collection()` (Cloud/HTTP/PersistentClient, `CHROMA_COLLECTION="researchgraph_public"`, cosine space) |
| [`backend/pipeline.py`](../backend/pipeline.py) | [`1032–1044`](../backend/pipeline.py#L1032-L1044) | `_neo4j_driver()` (`NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`) |
| [`backend/pipeline.py`](../backend/pipeline.py) | [`1047–1106`](../backend/pipeline.py#L1047-L1106) | `_extract_graph()` (author key `author.get("id")` vs paper hash `1052`; validates `chunk_id` at `1087` then discards it before `1104`) |
| [`backend/pipeline.py`](../backend/pipeline.py) | [`1109–1202`](../backend/pipeline.py#L1109-L1202) | `_scoped_graph_key()`, `_write_graph()` (lease checks `1132`, constraint `researchgraph_entity_key` `1140`, `:Paper` MERGE `1145–1151`, `:ResearchEntity` `1159–1169`, `evidence_id` `1180–1196`) |
| [`backend/pipeline.py`](../backend/pipeline.py) | [`1205–1234`](../backend/pipeline.py#L1205-L1234) | `_index_chunks()` (`cleaned_meta["paper_id"]`, `cleaned_meta["owner_id"]`, `collection.upsert` `1229`) |
| [`backend/pipeline.py`](../backend/pipeline.py) | [`1247–1404`](../backend/pipeline.py#L1247-L1404) | `ingest_paper()` (abstract-only chunk `1299–1311`, Chroma/Neo4j calls `1326–1340`) |
| [`backend/pipeline.py`](../backend/pipeline.py) | [`1418–1503`](../backend/pipeline.py#L1418-L1503) | `_query_chunks()` (`collection.query`, `$and` filter `1430`), `_query_graph()` (`MATCH (p:Paper)-[r]-(n:ResearchEntity)` `1479–1495`) |
| [`backend/pipeline.py`](../backend/pipeline.py) | [`1506–1660`](../backend/pipeline.py#L1506-L1660) | `query_research()` (`1506–1545`), `get_paper_chunks()` (`1548–1565`), `get_graph_for_paper()` (`1568–1603`), `get_graph()` (`1606–1635`), `get_graph_search()` (`1638–1660`) |
| [`backend/pipeline.py`](../backend/pipeline.py) | [`1663–1693`](../backend/pipeline.py#L1663-L1693) | `health_status()` (`collection.count()` `1666`, Neo4j/Chroma env mode diagnostics) |
| [`backend/main.py`](../backend/main.py) | [`221–247`](../backend/main.py#L221-L247), [`287–296`](../backend/main.py#L287-L296) | `_prepare_owned_worker_metadata()` (attaches `internal_paper_id`), `get_authenticated_caller()`, `get_current_user()` |
| [`backend/main.py`](../backend/main.py) | [`532–621`](../backend/main.py#L532-L621), [`633–728`](../backend/main.py#L633-L728) | `ingest()` synchronous UUID resolution; un-migrated retrieval routes (`paper_chunks`, `graph_for_paper`, `graph_search`, `graph_all`, `graph_for_paper_by_id`, `rag`, `legacy_chat`) |
| [`backend/paper_identity.py`](../backend/paper_identity.py) | [`321–621`](../backend/paper_identity.py#L321-L621), [`748–832`](../backend/paper_identity.py#L748-L832) | `resolve_or_create_paper()`, `get_owned_paper()`, `lookup_paper_ids_by_identifiers()`, `get_identifiers_for_paper()`, `_resolve_external_indexing_id()`, `stored_paper_to_metadata_dict()` |
| [`backend/identifiers.py`](../backend/identifiers.py) | [`84–539`](../backend/identifiers.py#L84-L539) | `is_valid_uuid()`, typed normalizers, `parse_external_identifier()`, `extract_metadata_identifiers()`, `serialize_identifier_records()` |
| [`backend/auth.py`](../backend/auth.py) | [`32–56`](../backend/auth.py#L32-L56) | `AuthenticatedCaller` (`user_id`, redacted `access_token`) |
| [`supabase/migrations/`](../supabase/migrations/20261125171558_unified_research_data_model.sql) | [`26–73`](../supabase/migrations/20261125171558_unified_research_data_model.sql#L26-L73), [`190–240`](../supabase/migrations/20261125171558_unified_research_data_model.sql#L190-L240) | `papers`, `paper_identifiers` schema, uniqueness & FK constraints, RLS owner policies |
| [`supabase/migrations/`](../supabase/migrations/20261126000001_resolve_or_create_paper_rpc.sql) | [`1–394`](../supabase/migrations/20261126000001_resolve_or_create_paper_rpc.sql#L1-L394) | `public.resolve_or_create_paper(p_identifiers, p_paper)` `SECURITY INVOKER` transactional RPC |
| [`src/services/api.ts`](../src/services/api.ts), [`src/features/`](../src/features/chat/ChatPage.tsx) | `api.ts:37,70,106–139`; `ChatPage.tsx:95,168`; `KnowledgeGraphPage.tsx:78,144,422` | Frontend DTO contracts (`canonical_paper_id`, `ResearchGraph.nodes[].paperId`, RAG `contextPaperIds` & citation clicks) |
| [`backend/tests/`](../backend/tests/test_pipeline.py) | `test_pipeline.py:37–489,1083–1354`; `test_api.py:279–355,602,1085` | Vector/Graph owner isolation, lease fencing, and 8C.2 UUID-worker external-ID contract tests |

---

## 14. Operational Considerations & Risk Register

### Deployment & Operational Findings

- **Local vs Persistent/Cloud ChromaDB:** Local development uses `PersistentClient(path=str(_root() / "chroma"))` on local SQLite + HNSW segment files, whereas production may use `CloudClient` or `HttpClient`. `PersistentClient` SQLite locks prohibit two separate migration/backend OS processes from writing concurrently cleanly unless routed over single writer / HTTP server (`HttpClient`) or run inside an exclusive maintenance window. Cloud/HTTP deployments require batch sizes of `100–250` with rate-limit backoff and payload size checks (`< 10 MB` per request, which `collection.update(ids, metadatas)` satisfies easily since embeddings stay off the wire).
- **Neo4j Transaction & Edition Behavior:** Keep single-paper migration transactions small (`session.execute_write` per `(owner_id, paper_uuid)` or `<= 50` small papers per batch) to prevent transaction heap memory exhaustion on Aura Free / small Community instances. Never depend on APOC plugins or Enterprise-only composite uniqueness constraints (`NODE KEY`).
- **Multi-Worker Coordination & Ledger Choice:** Preserving the known Phase 8C.2 constraint (multiple backend workers using SQLite ingestion leases must share one persistent `RESEARCHGRAPH_DATA_DIR/status.sqlite3` file), **do not overload `status.sqlite3`** with backfill batch rows (to avoid `BEGIN IMMEDIATE` contention with active ingestion heartbeats) and **do not add a new Postgres migration table** unless the production deployment runs ephemeral multi-host workers without a shared persistent volume. A dedicated local SQLite checkpoint ledger (`RESEARCHGRAPH_DATA_DIR/migration_state.sqlite3`) plus JSONL backup/quarantine manifests in `RESEARCHGRAPH_DATA_DIR/migrations/` suffices cleanly for single-host / shared-volume runs.
- **Unresolved Operational Boundary for Offline Alias Resolution:** Ordinary application requests MUST never use `SUPABASE_SERVICE_ROLE_KEY`. An offline migration script running outside an interactive user JWT session needs an explicit operator decision on whether to **strictly read/map** against existing `paper_identifiers` (quarantining pre-8C.2 records whose user hasn't re-synced yet) or run under a restricted CI/admin maintenance credential solely inside the offline CLI (`--admin-sync` mode, gated strictly against verified `auth.users` IDs and existing allowlisted provider lookups).

### Risk Register

| Risk ID | Severity | Risk Description | Mitigation |
|---|---|---|---|
| **R1** | **Critical** | **Detaching or duplicating Neo4j edges during Paper node merge / re-keying.** If a legacy `:Paper` node is deleted or renamed before entity/relation migration commits, or if `evidence_id` drifts, knowledge graph edges orphan or double. | Run per-paper ACID `execute_write`, verify `post_fact_count >= pre_distinct_fact_count`, compute deterministic `evidence_id`, never delete legacy `:Paper` nodes until validation passes. |
| **R2** | **Critical** | **Cross-owner data exposure if retrieval routes or backfill miss `owner_id` filtering or perform global DOI lookup.** | Upgrade all routes (`main.py:633–728`) to `get_authenticated_caller`, enforce `(owner_id, normalized_id) -> paper_uuid` strictly, fail closed in `_require_owner_id()`, and verify in 2-user isolation matrix tests. |
| **R3** | **High** | **Re-ingesting a paper post-cutover creates duplicate vectors alongside in-place-updated legacy `chunk_id`s.** Because historical `chunk_id`s hashed `external_id`, newly hashed `paper_uuid` `chunk_id`s won't overwrite them via `upsert`. | In `_index_chunks()`, after lease verification and successful `upsert` of the new chunk set, query and delete older chunks for `(owner_id, paper_uuid)` not in `new_chunk_ids`. |
| **R4** | **High** | **Frontend breaks when `PaperDetailsPage` or `ChatPage` passes external IDs to UUID-cutover retrieval routes.** `SearchPage` and `ChatPage` still hold `Paper.id` = external ID prior to Stage 8E. | Retrieval routes accept both internal UUIDs and caller-owned external aliases (translating external aliases via `lookup_paper_ids_by_identifiers` + `get_identifiers_for_paper`) cleanly through Stage 8E; citations return `paper_id = uuid` alongside preserved `external_id`/`doi`. |
| **R5** | **Medium** | **SQLite lock contention or Chroma `PersistentClient` multi-writer corruption during live migration.** | Isolate migration checkpoints in `migration_state.sqlite3`; run local Chroma backfill with worker concurrency halted or over `HttpClient`/`CloudClient`. |
| **R6** | **Medium** | **ChromaDB `$exists` metadata filter quirks across Chroma versions (`1.x`) / Cloud vs Persistent.** | Instead of complex nested `$exists` clauses during dual-read, filter uniformly on `{"$and": [{"owner_id": owner_id}, {"paper_id": {"$in": [*uuids, *resolved_aliases]}}]}` and deduplicate cleanly by `chunk_id` in Python. |
| **R7** | **Low** | **Neo4j Community Edition failure on composite `NODE KEY` constraint DDL.** | Use single-property `n.key IS UNIQUE` + standard range indexes `FOR (p:Paper) ON (p.owner_id, p.paper_uuid)` across all editions; gate Enterprise composite constraints cleanly behind capability detection if ever desired. |

---

## 15. Files Expected to Change in Future Implementation Subphases

*(Not modified in this audit.)*

| Target Subphase | Planned Files | Purpose |
|---|---|---|
| **8C.3a (ChromaDB)** | [`backend/pipeline.py`](../backend/pipeline.py), [`backend/paper_identity.py`](../backend/paper_identity.py) *(if alias helper extended)*, new offline/CLI module (e.g., `backend/migrations/vector_graph_identity.py` or `scripts/migrate_vector_graph_identity.py`), [`backend/tests/test_pipeline.py`](../backend/tests/test_pipeline.py) | Inventory, dry-run manifest, Chroma `paper_uuid` + `external_id` + `chunk_index` writes, post-upsert obsolete-chunk cleanup, `collection.update` backfill with checkpoint ledger & rollback support. |
| **8C.3b (Neo4j)** | [`backend/pipeline.py`](../backend/pipeline.py), `backend/migrations/vector_graph_identity.py` (or script), [`backend/tests/test_pipeline.py`](../backend/tests/test_pipeline.py) | Fix `_extract_graph()` to preserve `source_chunk_id`, update `_write_graph()` to `(owner_id, paper_uuid)` Paper keys + `r.source_paper_uuid` + `r.source_chunk_id`, add Cypher range indexes, include `r.paper_id`/`r.source_paper_uuid` entity-edge traversal & `evidence_id` edge keys, non-detaching Neo4j backfill + rollback. |
| **8C.3c (Retrieval Cutover)** | [`backend/main.py`](../backend/main.py), [`backend/pipeline.py`](../backend/pipeline.py), [`backend/tests/test_api.py`](../backend/tests/test_api.py), [`backend/tests/test_pipeline.py`](../backend/tests/test_pipeline.py) | Upgrade `paper_chunks`, `graph_for_paper`, `graph_for_paper_by_id`, `graph_all`, `graph_search`, `rag`, `legacy_chat` from `get_current_user` to `get_authenticated_caller`, enforce `get_owned_paper` / `lookup_paper_ids_by_identifiers`, retire dual-read fallback once parity verified. |
| **Later Stage 8E (Out of 8C.3 Scope)** | `src/types/index.ts`, `src/services/api.ts`, `src/features/*`, `src/context/*` | Frontend UUID primary identity cutover and `localStorage` saved-paper reconciliation. |

---

## 16. Explicit List of Files and Systems Untouched During This Audit

During this Phase 8C.3 audit and planning task, **zero modifications** were made to any runtime code, database, index, UI, or baseline audit files:

- **Backend application & tests:** `backend/main.py`, `backend/pipeline.py`, `backend/paper_identity.py`, `backend/identifiers.py`, `backend/auth.py`, `backend/requirements.txt`, and all files under `backend/tests/` remain completely untouched.
- **Frontend UI & state:** All files under `src/`, `public/`, `package.json`, and browser `localStorage` helpers remain completely untouched.
- **Supabase & PostgreSQL:** `supabase/migrations/*`, `public.papers`, `public.paper_identifiers`, `public.resolve_or_create_paper`, RLS policies, and live/test PostgreSQL databases remain completely untouched.
- **Vector, Graph, and Local Status Stores:** ChromaDB collections (`data/researchgraph/chroma/chroma.sqlite3` and any configured Cloud/HTTP collections), Neo4j nodes/relationships/constraints/indexes, and `data/researchgraph/status.sqlite3` remain completely unmodified (inspected read-only via `?mode=ro` SQLite only).
- **Existing Documentation:** `docs/PHASE_8C_2_INGESTION_IDENTITY_INTEGRATION_AUDIT.md`, `docs/PHASE_8_INTERNAL_PAPER_ID_MIGRATION_PLAN.md`, and all prior commit history remain completely untouched. **Only** `docs/PHASE_8C_3_VECTOR_GRAPH_IDENTITY_MIGRATION_AUDIT.md` was created.

---

## Architectural Recommendation

**Recommendation: `READY AFTER ARCHITECTURE DECISIONS`**

Phase 8C.3 can begin implementation immediately once the following **five architectural decisions** are explicitly confirmed (with recommended defaults noted):

1. **ChromaDB Chunk ID Backfill Strategy (Decision D1):** Approve **Option V1** (`collection.update` in-place metadata enrichment keeping existing `chunk_id` + zero re-embedding, paired with scoped deletion of superseded chunks during explicit future re-ingestions) vs Option V2 (re-keying `chunk_id` to `sha256(owner|paper_uuid|...)` via `get(include=["embeddings"])` + `upsert` + deferred delete).
2. **Neo4j Evidence Storage Model (Decision D2):** Approve **Option G1** (provenance stored directly as typed relationship properties: `source_paper_uuid`, `source_chunk_id`, `external_id`, `owner_id`, `evidence_id`, `extraction_method`, `page`, `source_kind`) vs Option G2 (explicit `:Evidence` intermediate nodes).
3. **Unmapped Valid-Owner Record Policy in Offline Backfill (Decision D3):** Confirm whether historical `(owner_id, external_id)` records absent from `public.paper_identifiers` should **strictly quarantine** until user re-sync/re-ingestion (default safest zero-privileged-credential stance) vs permitting an operator-only CI maintenance backfill mode with verified `auth.users` checks.
4. **Migration Checkpoint Ledger Location (Decision D4):** Approve dedicated local SQLite checkpoint database (`RESEARCHGRAPH_DATA_DIR/migration_state.sqlite3`) + JSONL backup/quarantine manifests alongside `status.sqlite3` (avoiding Postgres DDL changes and avoiding lock contention on `status.sqlite3`), reserving a Postgres ledger table only if ephemeral multi-host migration workers are introduced.
5. **Retrieval Cutover Window (Decision D5):** Approve executing **8C.3a -> 8C.3b -> 8C.3c** sequentially with owner-scoped external-alias compatibility (`lookup_paper_ids_by_identifiers` + `[paper_uuid, *aliases]`) preserved cleanly until Stage 8E updates React frontend paper IDs.
