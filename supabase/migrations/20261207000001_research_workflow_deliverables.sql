-- ResearchGraph AI Phase 9C: Cloud-persisted Research Workflow Deliverables
-- Additive, idempotent migration preserving existing Prompt 1/2/9A/9B tables & policies.

create table if not exists public.research_workflow_deliverables (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null,
    workspace_id uuid,
    workflow_type text not null
        check (workflow_type in (
            'literature_review',
            'paper_comparison',
            'research_gap_analysis',
            'research_question_analysis',
            'methodology_discovery',
            'dataset_discovery',
            'model_analysis'
        )),
    title text not null check (char_length(btrim(title)) between 1 and 240),
    question text not null default '',
    status text not null default 'completed'
        check (status in ('completed', 'partial', 'insufficient_evidence', 'failed')),
    scoped_paper_ids uuid[] not null default '{}'::uuid[],
    output_payload jsonb not null default '{}'::jsonb
        check (jsonb_typeof(output_payload) = 'object'),
    citations jsonb not null default '[]'::jsonb
        check (jsonb_typeof(citations) = 'array'),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint research_workflow_deliverables_ws_owner_fk
        foreign key (owner_id, workspace_id)
        references public.workspaces (owner_id, id)
        on delete cascade
);

create index if not exists research_workflow_deliverables_owner_created_idx
    on public.research_workflow_deliverables (owner_id, created_at desc);

create index if not exists research_workflow_deliverables_owner_ws_idx
    on public.research_workflow_deliverables (owner_id, workspace_id, updated_at desc);

drop trigger if exists research_workflow_deliverables_set_updated_at on public.research_workflow_deliverables;
create trigger research_workflow_deliverables_set_updated_at
    before update on public.research_workflow_deliverables
    for each row execute function public.researchgraph_set_updated_at();

alter table public.research_workflow_deliverables enable row level security;

drop policy if exists research_workflow_deliverables_select_own on public.research_workflow_deliverables;
create policy research_workflow_deliverables_select_own on public.research_workflow_deliverables
    for select to authenticated
    using (owner_id = (select auth.uid()));

drop policy if exists research_workflow_deliverables_insert_own on public.research_workflow_deliverables;
create policy research_workflow_deliverables_insert_own on public.research_workflow_deliverables
    for insert to authenticated
    with check (owner_id = (select auth.uid()));

drop policy if exists research_workflow_deliverables_update_own on public.research_workflow_deliverables;
create policy research_workflow_deliverables_update_own on public.research_workflow_deliverables
    for update to authenticated
    using (owner_id = (select auth.uid()))
    with check (owner_id = (select auth.uid()));

drop policy if exists research_workflow_deliverables_delete_own on public.research_workflow_deliverables;
create policy research_workflow_deliverables_delete_own on public.research_workflow_deliverables
    for delete to authenticated
    using (owner_id = (select auth.uid()));

revoke all on table public.research_workflow_deliverables from anon;
revoke all on table public.research_workflow_deliverables from authenticated;
grant select, insert, update, delete on table public.research_workflow_deliverables to authenticated;
