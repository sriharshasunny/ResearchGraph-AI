-- DISPOSABLE LOCAL POSTGRESQL TEST ONLY.
-- DO NOT RUN AGAINST STAGING (eeipjpnxbqjbgmqlxpxp) OR PRODUCTION (uhwsbovuzmwvbgrynfiy).
--
-- Prerequisites on a fresh disposable local PostgreSQL 15+ database:
--   1. Run this script as a local superuser with psql -v ON_ERROR_STOP=1.
--   2. Requires supabase/migrations/20270102000001_add_researcher_profiles.sql to be
--      applied twice before executing the assertions below (or use \ir lines uncommented
--      inside psql).
--
-- Purpose: verifies schema constraints, updated_at trigger, grants, and two-owner RLS
-- isolation inside a transaction that rolls back cleanly.

\set ON_ERROR_STOP on

begin;

-- Stub minimal Supabase auth schema and roles ONLY if missing on a bare local Postgres DB.
do $$
begin
    if not exists (select 1 from pg_roles where rolname = 'anon') then
        create role anon nologin;
    end if;
    if not exists (select 1 from pg_roles where rolname = 'authenticated') then
        create role authenticated nologin;
    end if;
end $$;

create schema if not exists auth;
create table if not exists auth.users (
    id uuid primary key
);
create or replace function auth.uid()
returns uuid
language sql
stable
as $$
    select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid
$$;

-- Apply the exact migration twice to verify idempotence on a disposable local database.
commit;
\ir ../migrations/20270102000001_add_researcher_profiles.sql
\ir ../migrations/20270102000001_add_researcher_profiles.sql

begin;

insert into auth.users (id) values
    ('00000000-0000-4000-8000-0000000000a1'),
    ('00000000-0000-4000-8000-0000000000b2')
on conflict (id) do nothing;

-- 1. Grant assertions
do $$
begin
    if has_table_privilege('anon', 'public.researcher_profiles', 'SELECT')
       or has_table_privilege('anon', 'public.researcher_profiles', 'INSERT')
       or has_table_privilege('anon', 'public.researcher_profiles', 'UPDATE')
       or has_table_privilege('anon', 'public.researcher_profiles', 'DELETE') then
        raise exception 'FAIL: anon unexpectedly holds privileges on public.researcher_profiles';
    end if;

    if has_table_privilege('authenticated', 'public.researcher_profiles', 'TRUNCATE')
       or has_table_privilege('authenticated', 'public.researcher_profiles', 'REFERENCES')
       or has_table_privilege('authenticated', 'public.researcher_profiles', 'TRIGGER') then
        raise exception 'FAIL: authenticated holds unsafe DDL/TRUNCATE privilege';
    end if;

    if not (
        has_table_privilege('authenticated', 'public.researcher_profiles', 'SELECT')
        and has_table_privilege('authenticated', 'public.researcher_profiles', 'INSERT')
        and has_table_privilege('authenticated', 'public.researcher_profiles', 'UPDATE')
        and has_table_privilege('authenticated', 'public.researcher_profiles', 'DELETE')
    ) then
        raise exception 'FAIL: authenticated missing required CRUD privileges';
    end if;
end $$;

-- 2. Check constraints & updated_at trigger
do $$
declare
    v_before timestamptz;
    v_after timestamptz;
begin
    -- Reject invalid visibility
    begin
        insert into public.researcher_profiles (owner_id, visibility)
        values ('00000000-0000-4000-8000-0000000000a1', 'friends');
        raise exception 'FAIL: visibility check allowed invalid value';
    exception when check_violation then null;
    end;

    -- Reject non-https scholar_url
    begin
        insert into public.researcher_profiles (owner_id, scholar_url)
        values ('00000000-0000-4000-8000-0000000000a1', 'http://scholar.google.com/x');
        raise exception 'FAIL: scholar_url check allowed http://';
    exception when check_violation then null;
    end;

    -- Reject > 12 research_fields
    begin
        insert into public.researcher_profiles (owner_id, research_fields)
        values (
            '00000000-0000-4000-8000-0000000000a1',
            array['1','2','3','4','5','6','7','8','9','10','11','12','13']
        );
        raise exception 'FAIL: research_fields cardinality check allowed 13 items';
    exception when check_violation then null;
    end;

    -- Verify trigger bumps updated_at (and set visibility='public' to confirm RLS still isolates)
    insert into public.researcher_profiles (owner_id, full_name, visibility, updated_at)
    values ('00000000-0000-4000-8000-0000000000a1', 'User A', 'public', '2020-01-01T00:00:00Z')
    returning updated_at into v_before;

    update public.researcher_profiles
       set full_name = 'User A Updated'
     where owner_id = '00000000-0000-4000-8000-0000000000a1'
    returning updated_at into v_after;

    if v_after <= v_before then
        raise exception 'FAIL: updated_at trigger did not advance timestamp (% <= %)', v_after, v_before;
    end if;
end $$;

-- 3. Two-owner RLS isolation (User A vs User B)
set local role authenticated;
select set_config('request.jwt.claim.sub', '00000000-0000-4000-8000-0000000000a1', true);

do $$
declare
    v_count integer;
begin
    select count(*) into v_count from public.researcher_profiles;
    if v_count <> 1 then
        raise exception 'FAIL: User A expected 1 visible row, got %', v_count;
    end if;

    -- User A cannot insert a row owned by User B
    begin
        insert into public.researcher_profiles (owner_id, full_name)
        values ('00000000-0000-4000-8000-0000000000b2', 'Spoofed B');
        raise exception 'FAIL: User A inserted row owned by User B';
    exception when insufficient_privilege then null;
    end;
end $$;

-- Switch to User B
select set_config('request.jwt.claim.sub', '00000000-0000-4000-8000-0000000000b2', true);

do $$
declare
    v_count integer;
begin
    -- Even if User A sets visibility='public', RLS isolates rows strictly per owner
    select count(*) into v_count from public.researcher_profiles;
    if v_count <> 0 then
        raise exception 'FAIL: User B saw % rows belonging to User A', v_count;
    end if;

    update public.researcher_profiles set full_name = 'Hijacked';
    get diagnostics v_count = row_count;
    if v_count <> 0 then
        raise exception 'FAIL: User B updated % rows belonging to User A', v_count;
    end if;

    delete from public.researcher_profiles;
    get diagnostics v_count = row_count;
    if v_count <> 0 then
        raise exception 'FAIL: User B deleted % rows belonging to User A', v_count;
    end if;

    insert into public.researcher_profiles (owner_id, full_name)
    values ('00000000-0000-4000-8000-0000000000b2', 'User B');
end $$;

-- Verify anon fails closed
reset role;
set local role anon;
do $$
begin
    begin
        perform 1 from public.researcher_profiles;
        raise exception 'FAIL: anon unexpectedly executed SELECT on public.researcher_profiles';
    exception when insufficient_privilege then null;
    end;
end $$;

reset role;
rollback;

-- Clean up test-only rows/stubs ONLY on disposable local DB if created above:
\echo 'PASS: researcher_profiles local disposable DB assertions completed (assertion transaction rolled back).'
