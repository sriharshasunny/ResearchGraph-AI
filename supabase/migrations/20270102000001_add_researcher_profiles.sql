-- Owner-scoped researcher profile details persisted in Supabase PostgreSQL.
-- Preserves strict per-user RLS isolation and denies anonymous access.
begin;

create table if not exists public.researcher_profiles (
    owner_id uuid primary key references auth.users(id) on delete cascade,
    full_name text not null default ''
        check (char_length(full_name) <= 120),
    role_title text not null default ''
        check (char_length(role_title) <= 160),
    affiliation text not null default ''
        check (char_length(affiliation) <= 200),
    bio text not null default ''
        check (char_length(bio) <= 1000),
    orcid text not null default ''
        check (char_length(orcid) <= 64),
    scholar_url text not null default ''
        check (
            scholar_url = ''
            or (
                char_length(scholar_url) <= 300
                and scholar_url ~* '^https://'
            )
        ),
    visibility text not null default 'private'
        check (visibility in ('public', 'private')),
    research_fields text[] not null default '{}'::text[]
        check (cardinality(research_fields) <= 12),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create or replace function public.researchgraph_touch_researcher_profile()
returns trigger
language plpgsql
set search_path = public
as $function$
begin
    new.updated_at := now();
    return new;
end
$function$;

drop trigger if exists researcher_profiles_touch_updated_at on public.researcher_profiles;
create trigger researcher_profiles_touch_updated_at
    before update on public.researcher_profiles
    for each row execute function public.researchgraph_touch_researcher_profile();

alter table public.researcher_profiles enable row level security;

drop policy if exists researcher_profiles_owner_select on public.researcher_profiles;
create policy researcher_profiles_owner_select on public.researcher_profiles
    for select to authenticated
    using (owner_id = (select auth.uid()));

drop policy if exists researcher_profiles_owner_insert on public.researcher_profiles;
create policy researcher_profiles_owner_insert on public.researcher_profiles
    for insert to authenticated
    with check (owner_id = (select auth.uid()));

drop policy if exists researcher_profiles_owner_update on public.researcher_profiles;
create policy researcher_profiles_owner_update on public.researcher_profiles
    for update to authenticated
    using (owner_id = (select auth.uid()))
    with check (owner_id = (select auth.uid()));

drop policy if exists researcher_profiles_owner_delete on public.researcher_profiles;
create policy researcher_profiles_owner_delete on public.researcher_profiles
    for delete to authenticated
    using (owner_id = (select auth.uid()));

revoke all privileges on table public.researcher_profiles from anon, authenticated;
grant select, insert, update, delete on table public.researcher_profiles to authenticated;

commit;
