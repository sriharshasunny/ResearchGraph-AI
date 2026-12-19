
-- Private pgvector storage for ResearchGraph AI.
-- Embedding dimension must match Gemini gemini-embedding-001 (768).

CREATE SCHEMA IF NOT EXISTS extensions;

CREATE EXTENSION IF NOT EXISTS vector
WITH SCHEMA extensions;

CREATE TABLE IF NOT EXISTS app_private.paper_chunks (
    owner_id uuid NOT NULL,
    paper_uuid uuid NOT NULL,

    generation_id text NOT NULL,
    generation_seq bigint NOT NULL CHECK (generation_seq >= 1),

    record_id text NOT NULL UNIQUE,
    chunk_id text NOT NULL,
    chunk_index integer NOT NULL CHECK (chunk_index >= 0),

    content text NOT NULL,
    embedding extensions.vector(768) NOT NULL,

    embedding_model text NOT NULL,
    embedding_dimension smallint NOT NULL DEFAULT 768
        CHECK (embedding_dimension = 768),
    chunker_version text NOT NULL,

    content_fingerprint text NOT NULL,
    text_fingerprint text NOT NULL,
    metadata_fingerprint text NOT NULL,

    metadata jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(metadata) = 'object'),

    created_at timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT paper_chunks_pkey
        PRIMARY KEY (owner_id, paper_uuid, generation_id, chunk_id),

    CONSTRAINT paper_chunks_paper_owner_fk
        FOREIGN KEY (owner_id, paper_uuid)
        REFERENCES public.papers (owner_id, id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS paper_chunks_owner_paper_generation_idx
ON app_private.paper_chunks
    (owner_id, paper_uuid, generation_id, chunk_index);

CREATE INDEX IF NOT EXISTS paper_chunks_embedding_hnsw_idx
ON app_private.paper_chunks
USING hnsw (embedding extensions.vector_cosine_ops);

GRANT USAGE ON SCHEMA app_private, extensions
TO researchgraph_runtime;

GRANT USAGE ON TYPE extensions.vector
TO researchgraph_runtime;

ALTER TABLE app_private.paper_chunks
ENABLE ROW LEVEL SECURITY;

ALTER TABLE app_private.paper_chunks
FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS paper_chunks_runtime_access
ON app_private.paper_chunks;

CREATE POLICY paper_chunks_runtime_access
ON app_private.paper_chunks
FOR ALL
TO researchgraph_runtime
USING (true)
WITH CHECK (true);

REVOKE ALL ON TABLE app_private.paper_chunks
FROM PUBLIC, anon, authenticated, service_role;

GRANT SELECT, INSERT, UPDATE, DELETE
ON TABLE app_private.paper_chunks
TO researchgraph_runtime;
