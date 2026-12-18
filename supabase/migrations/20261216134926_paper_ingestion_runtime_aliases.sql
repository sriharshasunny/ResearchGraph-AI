-- Durable, owner-scoped aliases for canonical ingestion status records.

CREATE TABLE IF NOT EXISTS app_private.paper_ingestion_runtime_aliases (
    owner_id uuid NOT NULL,
    alias_key text NOT NULL,
    paper_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT paper_ingestion_runtime_aliases_pkey
        PRIMARY KEY (owner_id, alias_key),

    CONSTRAINT paper_ingestion_runtime_aliases_alias_nonempty
        CHECK (char_length(btrim(alias_key)) > 0),

    CONSTRAINT paper_ingestion_runtime_aliases_paper_nonempty
        CHECK (char_length(btrim(paper_id)) > 0),

    CONSTRAINT paper_ingestion_runtime_aliases_state_fk
        FOREIGN KEY (owner_id, paper_id)
        REFERENCES app_private.paper_ingestion_runtime_state (owner_id, paper_id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS paper_ingestion_runtime_aliases_paper_idx
    ON app_private.paper_ingestion_runtime_aliases (owner_id, paper_id);

ALTER TABLE app_private.paper_ingestion_runtime_aliases
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE app_private.paper_ingestion_runtime_aliases
    FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS paper_ingestion_runtime_aliases_runtime_access
    ON app_private.paper_ingestion_runtime_aliases;

CREATE POLICY paper_ingestion_runtime_aliases_runtime_access
    ON app_private.paper_ingestion_runtime_aliases
    FOR ALL
    TO researchgraph_runtime
    USING (true)
    WITH CHECK (true);

REVOKE ALL ON TABLE app_private.paper_ingestion_runtime_aliases
    FROM PUBLIC, anon, authenticated, service_role;

GRANT SELECT, INSERT, UPDATE, DELETE
    ON TABLE app_private.paper_ingestion_runtime_aliases
    TO researchgraph_runtime;

COMMENT ON TABLE app_private.paper_ingestion_runtime_aliases IS
    'Owner-scoped mapping from legacy or external identifiers to canonical ingestion status records.';