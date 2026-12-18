-- Canonical owner-scoped research conversations and activity timeline.
-- Preserves legacy workspace chat identifiers and timestamps. Does not apply itself.
begin;

create table if not exists public.research_chat_sessions (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null references auth.users(id) on delete cascade,
    workspace_id uuid null,
    folder_id uuid null,
    title text not null default 'New Research Session'
        check (char_length(btrim(title)) between 1 and 200),
    scope_mode text not null default 'workspace'
        check (scope_mode in ('workspace', 'folder', 'library', 'selected', 'general')),
    scoped_paper_ids uuid[] not null default '{}'::uuid[],
    pinned boolean not null default false,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint research_chat_sessions_workspace_owner_fk
        foreign key (owner_id, workspace_id)
        references public.workspaces(owner_id, id) on delete cascade,
    constraint research_chat_sessions_owner_id_key unique (owner_id, id)
);

create index if not exists research_chat_sessions_owner_recent_idx
    on public.research_chat_sessions(owner_id, pinned desc, updated_at desc, id desc);
create index if not exists research_chat_sessions_owner_workspace_idx
    on public.research_chat_sessions(owner_id, workspace_id, updated_at desc);

create table if not exists public.research_chat_messages (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null references auth.users(id) on delete cascade,
    session_id uuid not null,
    role text not null check (role in ('user', 'assistant')),
    content text not null check (char_length(btrim(content)) >= 1),
    answer_type text null,
    citations jsonb not null default '[]'::jsonb check (jsonb_typeof(citations) = 'array'),
    related_concepts jsonb not null default '[]'::jsonb check (jsonb_typeof(related_concepts) = 'array'),
    graph_evidence jsonb not null default '[]'::jsonb check (jsonb_typeof(graph_evidence) = 'array'),
    scoped_paper_ids uuid[] not null default '{}'::uuid[],
    created_at timestamptz not null default now(),
    constraint research_chat_messages_session_owner_fk
        foreign key (owner_id, session_id)
        references public.research_chat_sessions(owner_id, id) on delete cascade
);

create index if not exists research_chat_messages_session_created_idx
    on public.research_chat_messages(owner_id, session_id, created_at asc, id asc);

-- Backfill once, preserving legacy primary keys, pin state, messages, evidence and timestamps.
insert into public.research_chat_sessions
    (id, owner_id, workspace_id, title, scope_mode, scoped_paper_ids, pinned, created_at, updated_at)
select id, owner_id, workspace_id, title, scope_mode, scoped_paper_ids, pinned, created_at, updated_at
from public.workspace_chat_sessions
on conflict (id) do nothing;

insert into public.research_chat_messages
    (id, owner_id, session_id, role, content, answer_type, citations, related_concepts, scoped_paper_ids, created_at)
select id, owner_id, session_id, role, content, answer_type, citations, related_concepts, scoped_paper_ids, created_at
from public.workspace_chat_messages
on conflict (id) do nothing;

create or replace function public.researchgraph_touch_research_chat_session()
returns trigger language plpgsql set search_path = public as $function$
begin
    if tg_table_name = 'research_chat_messages' then
        update public.research_chat_sessions
           set updated_at = now()
         where id = new.session_id and owner_id = new.owner_id;
    else
        new.updated_at := now();
    end if;
    return new;
end
$function$;
drop trigger if exists research_chat_messages_touch_session on public.research_chat_messages;
create trigger research_chat_messages_touch_session
    after insert on public.research_chat_messages
    for each row execute function public.researchgraph_touch_research_chat_session();
drop trigger if exists research_chat_sessions_touch_updated_at on public.research_chat_sessions;
create trigger research_chat_sessions_touch_updated_at
    before update on public.research_chat_sessions
    for each row execute function public.researchgraph_touch_research_chat_session();

alter table public.research_chat_sessions enable row level security;
alter table public.research_chat_messages enable row level security;
drop policy if exists research_chat_sessions_owner_all on public.research_chat_sessions;
create policy research_chat_sessions_owner_all on public.research_chat_sessions
    for all to authenticated using (owner_id = (select auth.uid()))
    with check (owner_id = (select auth.uid()));
drop policy if exists research_chat_messages_owner_all on public.research_chat_messages;
create policy research_chat_messages_owner_all on public.research_chat_messages
    for all to authenticated using (owner_id = (select auth.uid()))
    with check (owner_id = (select auth.uid()));

create table if not exists public.research_activity_events (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null references auth.users(id) on delete cascade,
    event_type text not null check (event_type ~ '^[a-z][a-z0-9_]{1,63}$'),
    category text not null check (category in ('workspace', 'paper', 'search', 'chat', 'research', 'organization', 'system')),
    title text not null check (char_length(btrim(title)) between 1 and 200),
    description text null check (description is null or char_length(description) <= 1000),
    entity_type text null,
    entity_id text null,
    workspace_id uuid null,
    session_id uuid null,
    paper_id uuid null,
    status text null check (status is null or status in ('completed', 'processing', 'failed', 'accepted')),
    metadata jsonb not null default '{}'::jsonb check (jsonb_typeof(metadata) = 'object'),
    idempotency_key text null check (idempotency_key is null or char_length(idempotency_key) <= 200),
    created_at timestamptz not null default now()
);

create index if not exists research_activity_owner_recent_idx
    on public.research_activity_events(owner_id, created_at desc, id desc);
create index if not exists research_activity_owner_category_recent_idx
    on public.research_activity_events(owner_id, category, created_at desc, id desc);
create index if not exists research_activity_owner_type_recent_idx
    on public.research_activity_events(owner_id, event_type, created_at desc, id desc);
create unique index if not exists research_activity_owner_idempotency_uidx
    on public.research_activity_events(owner_id, idempotency_key)
    where idempotency_key is not null;

-- Only verifiable historical workspace creation times are backfilled. Demo UI events are omitted.
insert into public.research_activity_events
    (owner_id, event_type, category, title, description, entity_type, entity_id, workspace_id, status, metadata, created_at)
select w.owner_id, 'workspace_created', 'workspace', 'Created workspace',
       nullif(btrim(w.description), ''), 'workspace', w.id::text, w.id, 'completed',
       jsonb_build_object('source', 'backfill'), w.created_at
from public.workspaces w
where w.created_at is not null
  and not exists (
      select 1 from public.research_activity_events e
      where e.owner_id = w.owner_id and e.event_type = 'workspace_created'
        and e.entity_type = 'workspace' and e.entity_id = w.id::text
  );

alter table public.research_activity_events enable row level security;
drop policy if exists research_activity_events_owner_select on public.research_activity_events;
create policy research_activity_events_owner_select on public.research_activity_events
    for select to authenticated using (owner_id = (select auth.uid()));
drop policy if exists research_activity_events_owner_insert on public.research_activity_events;
-- Activity writes go through authenticated backend operations, which attach owner_id
-- after checking entity ownership. Browser sessions cannot create privileged events.
drop policy if exists research_activity_events_owner_insert on public.research_activity_events;
drop policy if exists research_activity_events_owner_delete on public.research_activity_events;
create policy research_activity_events_owner_delete on public.research_activity_events
    for delete to authenticated using (owner_id = (select auth.uid()));

revoke all privileges on table public.research_chat_sessions, public.research_chat_messages,
    public.research_activity_events from anon, authenticated;
grant select, insert, update, delete on public.research_chat_sessions to authenticated;
grant select, insert, delete on public.research_chat_messages to authenticated;
grant select, delete on public.research_activity_events to authenticated;
grant select, insert on public.research_activity_events to service_role;

commit;
