
BEGIN;

-- 1. Create a dedicated, non-login runtime permission role.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'researchgraph_runtime'
    ) THEN
        EXECUTE
            'CREATE ROLE researchgraph_runtime
             NOLOGIN INHERIT NOBYPASSRLS';
    END IF;

    -- Do not silently accept an incorrectly privileged existing role.
    IF EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'researchgraph_runtime'
          AND (
              rolcanlogin
              OR rolsuper
              OR rolbypassrls
              OR NOT rolinherit
          )
    ) THEN
        RAISE EXCEPTION
            'researchgraph_runtime has unsafe role attributes';
    END IF;
END
$$;

-- 2. Create a private, non-API-facing schema.
CREATE SCHEMA IF NOT EXISTS app_private;

REVOKE ALL ON SCHEMA app_private
FROM PUBLIC, anon, authenticated, service_role;

GRANT USAGE ON SCHEMA app_private
TO researchgraph_runtime;

-- 3. Create the canonical PostgreSQL runtime-state table.
CREATE TABLE app_private.paper_ingestion_runtime_state (
    owner_id uuid NOT NULL
        REFERENCES auth.users(id) ON DELETE CASCADE,

    -- TEXT is intentional: legacy paper identifiers may not be UUIDs.
    paper_id text NOT NULL
        CHECK (char_length(btrim(paper_id)) > 0),

    -- Complete ingestion lifecycle and generation-tracking document.
    state jsonb NOT NULL
        CHECK (jsonb_typeof(state) = 'object'),

    updated_at timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT paper_ingestion_runtime_state_pkey
        PRIMARY KEY (owner_id, paper_id)
);

-- 4. Support reconciliation ordered by oldest update.
CREATE INDEX paper_ingestion_runtime_updated_at_idx
    ON app_private.paper_ingestion_runtime_state
       (updated_at ASC, owner_id ASC, paper_id ASC);

-- 5. Apply defense-in-depth row security.
ALTER TABLE app_private.paper_ingestion_runtime_state
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE app_private.paper_ingestion_runtime_state
    FORCE ROW LEVEL SECURITY;

CREATE POLICY paper_ingestion_runtime_state_runtime_access
    ON app_private.paper_ingestion_runtime_state
    FOR ALL
    TO researchgraph_runtime
    USING (true)
    WITH CHECK (true);

-- 6. Explicitly deny Data API roles access.
REVOKE ALL PRIVILEGES
    ON TABLE app_private.paper_ingestion_runtime_state
    FROM PUBLIC, anon, authenticated, service_role;

-- 7. Allow the dedicated backend runtime role to operate.
GRANT SELECT, INSERT, UPDATE, DELETE
    ON TABLE app_private.paper_ingestion_runtime_state
    TO researchgraph_runtime;

COMMENT ON TABLE app_private.paper_ingestion_runtime_state IS
    'Private owner-scoped JSONB runtime state for research paper ingestion, leases and vector/graph generations.';

COMMENT ON COLUMN app_private.paper_ingestion_runtime_state.paper_id IS
    'TEXT deliberately supports canonical UUIDs and legacy non-UUID paper identifiers.';

COMMENT ON COLUMN app_private.paper_ingestion_runtime_state.state IS
    'Complete JSONB ingestion status, lease, readiness and generation-tracking document.';

COMMIT;
