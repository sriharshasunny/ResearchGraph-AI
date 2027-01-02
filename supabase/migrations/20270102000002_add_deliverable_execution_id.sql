-- Proposed additive migration: explicit workflow_execution_id for deliverable deduplication.
-- NOTE: NOT applied automatically. Application runtime already stores and deduplicates
-- workflow_execution_id inside output_payload so existing schemas continue working safely.

alter table public.research_workflow_deliverables
    add column if not exists workflow_execution_id text
        check (workflow_execution_id is null or char_length(btrim(workflow_execution_id)) between 8 and 120);

create unique index if not exists research_workflow_deliverables_owner_exec_id_idx
    on public.research_workflow_deliverables (owner_id, workflow_execution_id)
    where workflow_execution_id is not null;

-- Backfill from existing output_payload JSON where already recorded.
update public.research_workflow_deliverables
set workflow_execution_id = nullif(btrim(output_payload->>'workflow_execution_id'), '')
where workflow_execution_id is null
  and jsonb_typeof(output_payload->'workflow_execution_id') = 'string'
  and char_length(btrim(output_payload->>'workflow_execution_id')) between 8 and 120;
