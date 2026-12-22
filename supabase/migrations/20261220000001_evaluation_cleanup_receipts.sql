BEGIN;

-- Durable proof of a completed evaluation cleanup. Written in the same
-- transaction that removes its runtime status and aliases.
CREATE TABLE app_private.paper_evaluation_cleanup_receipts (
    owner_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    paper_id text NOT NULL CHECK (char_length(btrim(paper_id)) > 0),
    job_id text NOT NULL CHECK (char_length(btrim(job_id)) > 0),
    vector_generation_ids jsonb NOT NULL CHECK (jsonb_typeof(vector_generation_ids) = 'array'),
    graph_generation_ids jsonb NOT NULL CHECK (jsonb_typeof(graph_generation_ids) = 'array'),
    state text NOT NULL DEFAULT 'completed' CHECK (state = 'completed'),
    completed_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT paper_evaluation_cleanup_receipts_pkey PRIMARY KEY (owner_id, paper_id, job_id)
);

ALTER TABLE app_private.paper_evaluation_cleanup_receipts ENABLE ROW LEVEL SECURITY;
ALTER TABLE app_private.paper_evaluation_cleanup_receipts FORCE ROW LEVEL SECURITY;
CREATE POLICY paper_evaluation_cleanup_receipts_runtime_access
    ON app_private.paper_evaluation_cleanup_receipts
    FOR ALL TO researchgraph_runtime USING (true) WITH CHECK (true);
REVOKE ALL ON TABLE app_private.paper_evaluation_cleanup_receipts
    FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT ON TABLE app_private.paper_evaluation_cleanup_receipts
    TO researchgraph_runtime;

-- The backend sets this transaction-local owner from a verified Supabase JWT.
-- The runtime role remains subject to RLS and can only finalize a marked
-- evaluation paper for that owner. Client roles receive no new privileges.
GRANT SELECT, DELETE ON TABLE public.papers TO researchgraph_runtime;
CREATE POLICY papers_runtime_evaluation_read ON public.papers
    FOR SELECT TO researchgraph_runtime
    USING (owner_id::text = nullif(current_setting('rg.cleanup_owner_id', true), ''));
CREATE POLICY papers_runtime_evaluation_delete ON public.papers
    FOR DELETE TO researchgraph_runtime
    USING (
        owner_id::text = nullif(current_setting('rg.cleanup_owner_id', true), '')
        AND EXISTS (
            SELECT 1 FROM app_private.paper_ingestion_runtime_state s
            WHERE s.owner_id = public.papers.owner_id
              AND s.paper_id = public.papers.id::text
              AND s.state->>'evaluation_cleanup_job_id' =
                  nullif(current_setting('rg.cleanup_job_id', true), '')
        )
    );

COMMIT;
