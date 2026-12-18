-- ResearchGraph AI: Workspace organizer, folders, reading status, milestones,
-- notes, and persistent chat storage with strict owner + workspace isolation.
-- Repeatable/idempotent migration; does not delete or overwrite existing user data.

begin;

-- 1. Extend public.workspaces with appearance, pin state, workspace notes, and preferences
alter table public.workspaces
    add column if not exists color text not null default 'blue',
    add column if not exists pinned boolean not null default false,
    add column if not exists notes text not null default '',
    add column if not exists preferences jsonb not null default '{}'::jsonb;

do $constraint$
begin
    if not exists (
        select 1
        from pg_constraint
        where conname = 'workspaces_color_check'
          and conrelid = 'public.workspaces'::regclass
    ) then
        alter table public.workspaces
            add constraint workspaces_color_check
            check (color in ('blue', 'violet', 'emerald', 'amber', 'rose', 'cyan'));
    end if;

    if not exists (
        select 1
        from pg_constraint
        where conname = 'workspaces_preferences_object_check'
          and conrelid = 'public.workspaces'::regclass
    ) then
        alter table public.workspaces
            add constraint workspaces_preferences_object_check
            check (jsonb_typeof(preferences) = 'object');
    end if;
end
$constraint$;


-- 2. Workspace folders (All Papers and Unfiled remain virtual UI views, not stored rows)
create table if not exists public.workspace_folders (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null,
    workspace_id uuid not null,
    name text not null
        check (char_length(btrim(name)) between 1 and 80)
        check (lower(btrim(name)) not in ('all papers', 'unfiled')),
    is_default boolean not null default false,
    sort_order integer not null default 0,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint workspace_folders_workspace_owner_fk
        foreign key (owner_id, workspace_id)
        references public.workspaces (owner_id, id)
        on delete cascade,
    constraint workspace_folders_owner_ws_id_key
        unique (owner_id, workspace_id, id)
);

create unique index if not exists workspace_folders_unique_name_uidx
    on public.workspace_folders (owner_id, workspace_id, lower(btrim(name)));

create index if not exists workspace_folders_owner_ws_sort_idx
    on public.workspace_folders (owner_id, workspace_id, sort_order asc, created_at asc);

drop trigger if exists workspace_folders_set_updated_at on public.workspace_folders;
create trigger workspace_folders_set_updated_at
    before update on public.workspace_folders
    for each row execute function public.researchgraph_set_updated_at();


-- 3. Extend public.workspace_papers with folder assignment, reading status, and per-paper notes
alter table public.workspace_papers
    add column if not exists folder_id uuid references public.workspace_folders (id) on delete set null,
    add column if not exists reading_status text not null default 'to_read',
    add column if not exists notes text not null default '',
    add column if not exists updated_at timestamptz not null default now();

do $constraint$
begin
    if not exists (
        select 1
        from pg_constraint
        where conname = 'workspace_papers_reading_status_check'
          and conrelid = 'public.workspace_papers'::regclass
    ) then
        alter table public.workspace_papers
            add constraint workspace_papers_reading_status_check
            check (reading_status in ('to_read', 'reading', 'completed'));
    end if;
end
$constraint$;

create index if not exists workspace_papers_owner_ws_folder_idx
    on public.workspace_papers (owner_id, workspace_id, folder_id);

create index if not exists workspace_papers_owner_ws_status_idx
    on public.workspace_papers (owner_id, workspace_id, reading_status);

drop trigger if exists workspace_papers_set_updated_at on public.workspace_papers;
create trigger workspace_papers_set_updated_at
    before update on public.workspace_papers
    for each row execute function public.researchgraph_set_updated_at();

-- Prevent assigning a folder from another workspace or another owner even if bypassing API validation
create or replace function public.researchgraph_validate_workspace_paper_folder()
returns trigger
language plpgsql
set search_path = public
as $function$
begin
    if new.folder_id is not null then
        if not exists (
            select 1
            from public.workspace_folders wf
            where wf.id = new.folder_id
              and wf.owner_id = new.owner_id
              and wf.workspace_id = new.workspace_id
        ) then
            raise exception 'Folder % does not belong to workspace % and owner %',
                new.folder_id, new.workspace_id, new.owner_id
                using errcode = '23503';
        end if;
    end if;
    return new;
end;
$function$;

drop trigger if exists workspace_papers_validate_folder on public.workspace_papers;
create trigger workspace_papers_validate_folder
    before insert or update on public.workspace_papers
    for each row execute function public.researchgraph_validate_workspace_paper_folder();


-- 4. Workspace milestones
create table if not exists public.workspace_milestones (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null,
    workspace_id uuid not null,
    title text not null check (char_length(btrim(title)) between 1 and 200),
    description text not null default '',
    target_date date,
    completed boolean not null default false,
    completed_at timestamptz,
    sort_order integer not null default 0,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint workspace_milestones_workspace_owner_fk
        foreign key (owner_id, workspace_id)
        references public.workspaces (owner_id, id)
        on delete cascade
);

create index if not exists workspace_milestones_owner_ws_idx
    on public.workspace_milestones (owner_id, workspace_id, completed asc, target_date asc nulls last, created_at asc);

drop trigger if exists workspace_milestones_set_updated_at on public.workspace_milestones;
create trigger workspace_milestones_set_updated_at
    before update on public.workspace_milestones
    for each row execute function public.researchgraph_set_updated_at();


-- 5. Persistent workspace chatbot sessions
create table if not exists public.workspace_chat_sessions (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null,
    workspace_id uuid not null,
    title text not null check (char_length(btrim(title)) between 1 and 200),
    scope_mode text not null default 'workspace'
        check (scope_mode in ('workspace', 'folder', 'selected')),
    scoped_paper_ids uuid[] not null default '{}'::uuid[],
    pinned boolean not null default false,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint workspace_chat_sessions_workspace_owner_fk
        foreign key (owner_id, workspace_id)
        references public.workspaces (owner_id, id)
        on delete cascade,
    constraint workspace_chat_sessions_owner_ws_id_key
        unique (owner_id, workspace_id, id)
);

create index if not exists workspace_chat_sessions_owner_ws_updated_idx
    on public.workspace_chat_sessions (owner_id, workspace_id, pinned desc, updated_at desc);

drop trigger if exists workspace_chat_sessions_set_updated_at on public.workspace_chat_sessions;
create trigger workspace_chat_sessions_set_updated_at
    before update on public.workspace_chat_sessions
    for each row execute function public.researchgraph_set_updated_at();


-- 6. Persistent workspace chatbot messages
create table if not exists public.workspace_chat_messages (
    id uuid primary key default gen_random_uuid(),
    owner_id uuid not null,
    workspace_id uuid not null,
    session_id uuid not null,
    role text not null check (role in ('user', 'assistant')),
    content text not null check (char_length(btrim(content)) >= 1),
    answer_type text
        check (answer_type is null or answer_type in ('grounded_generation', 'retrieval_only', 'insufficient_context', 'error')),
    citations jsonb not null default '[]'::jsonb
        check (jsonb_typeof(citations) = 'array'),
    related_concepts jsonb not null default '[]'::jsonb
        check (jsonb_typeof(related_concepts) = 'array'),
    scoped_paper_ids uuid[] not null default '{}'::uuid[],
    created_at timestamptz not null default now(),
    constraint workspace_chat_messages_session_owner_fk
        foreign key (owner_id, workspace_id, session_id)
        references public.workspace_chat_sessions (owner_id, workspace_id, id)
        on delete cascade
);

create index if not exists workspace_chat_messages_session_created_idx
    on public.workspace_chat_messages (owner_id, workspace_id, session_id, created_at asc);

-- Bump session updated_at whenever a message is inserted
create or replace function public.researchgraph_touch_chat_session_updated_at()
returns trigger
language plpgsql
set search_path = public
as $function$
begin
    update public.workspace_chat_sessions
       set updated_at = now()
     where id = new.session_id
       and owner_id = new.owner_id
       and workspace_id = new.workspace_id;
    return new;
end;
$function$;

drop trigger if exists workspace_chat_messages_touch_session on public.workspace_chat_messages;
create trigger workspace_chat_messages_touch_session
    after insert on public.workspace_chat_messages
    for each row execute function public.researchgraph_touch_chat_session_updated_at();


-- 7. Strict RLS and least-privilege grants
alter table public.workspace_folders enable row level security;
alter table public.workspace_milestones enable row level security;
alter table public.workspace_chat_sessions enable row level security;
alter table public.workspace_chat_messages enable row level security;

-- Allow owner-scoped UPDATE on workspace_papers (reading_status, folder_id, notes)
drop policy if exists workspace_papers_update_own on public.workspace_papers;
create policy workspace_papers_update_own on public.workspace_papers
    for update to authenticated
    using (owner_id = (select auth.uid()))
    with check (owner_id = (select auth.uid()));

-- workspace_folders policies
drop policy if exists workspace_folders_select_own on public.workspace_folders;
create policy workspace_folders_select_own on public.workspace_folders
    for select to authenticated using (owner_id = (select auth.uid()));
drop policy if exists workspace_folders_insert_own on public.workspace_folders;
create policy workspace_folders_insert_own on public.workspace_folders
    for insert to authenticated with check (owner_id = (select auth.uid()));
drop policy if exists workspace_folders_update_own on public.workspace_folders;
create policy workspace_folders_update_own on public.workspace_folders
    for update to authenticated
    using (owner_id = (select auth.uid()))
    with check (owner_id = (select auth.uid()));
drop policy if exists workspace_folders_delete_own on public.workspace_folders;
create policy workspace_folders_delete_own on public.workspace_folders
    for delete to authenticated using (owner_id = (select auth.uid()));

-- workspace_milestones policies
drop policy if exists workspace_milestones_select_own on public.workspace_milestones;
create policy workspace_milestones_select_own on public.workspace_milestones
    for select to authenticated using (owner_id = (select auth.uid()));
drop policy if exists workspace_milestones_insert_own on public.workspace_milestones;
create policy workspace_milestones_insert_own on public.workspace_milestones
    for insert to authenticated with check (owner_id = (select auth.uid()));
drop policy if exists workspace_milestones_update_own on public.workspace_milestones;
create policy workspace_milestones_update_own on public.workspace_milestones
    for update to authenticated
    using (owner_id = (select auth.uid()))
    with check (owner_id = (select auth.uid()));
drop policy if exists workspace_milestones_delete_own on public.workspace_milestones;
create policy workspace_milestones_delete_own on public.workspace_milestones
    for delete to authenticated using (owner_id = (select auth.uid()));

-- workspace_chat_sessions policies
drop policy if exists workspace_chat_sessions_select_own on public.workspace_chat_sessions;
create policy workspace_chat_sessions_select_own on public.workspace_chat_sessions
    for select to authenticated using (owner_id = (select auth.uid()));
drop policy if exists workspace_chat_sessions_insert_own on public.workspace_chat_sessions;
create policy workspace_chat_sessions_insert_own on public.workspace_chat_sessions
    for insert to authenticated with check (owner_id = (select auth.uid()));
drop policy if exists workspace_chat_sessions_update_own on public.workspace_chat_sessions;
create policy workspace_chat_sessions_update_own on public.workspace_chat_sessions
    for update to authenticated
    using (owner_id = (select auth.uid()))
    with check (owner_id = (select auth.uid()));
drop policy if exists workspace_chat_sessions_delete_own on public.workspace_chat_sessions;
create policy workspace_chat_sessions_delete_own on public.workspace_chat_sessions
    for delete to authenticated using (owner_id = (select auth.uid()));

-- workspace_chat_messages policies
drop policy if exists workspace_chat_messages_select_own on public.workspace_chat_messages;
create policy workspace_chat_messages_select_own on public.workspace_chat_messages
    for select to authenticated using (owner_id = (select auth.uid()));
drop policy if exists workspace_chat_messages_insert_own on public.workspace_chat_messages;
create policy workspace_chat_messages_insert_own on public.workspace_chat_messages
    for insert to authenticated with check (owner_id = (select auth.uid()));
drop policy if exists workspace_chat_messages_delete_own on public.workspace_chat_messages;
create policy workspace_chat_messages_delete_own on public.workspace_chat_messages
    for delete to authenticated using (owner_id = (select auth.uid()));

-- Least-privilege grants (never expose TRUNCATE or anon access)
revoke all privileges on table
    public.workspace_folders,
    public.workspace_milestones,
    public.workspace_chat_sessions,
    public.workspace_chat_messages
from anon, authenticated;

grant select, insert, update, delete on
    public.workspace_folders,
    public.workspace_milestones,
    public.workspace_chat_sessions
to authenticated;

grant select, insert, delete on
    public.workspace_chat_messages
to authenticated;

grant update on public.workspace_papers to authenticated;

commit;
