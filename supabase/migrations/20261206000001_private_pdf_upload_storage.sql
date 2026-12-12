-- ResearchGraph AI — Private PDF Upload Storage & Asset Metadata Persistence
-- Idempotent migration: creates the private 'research-papers' Storage bucket,
-- owner-scoped Storage RLS policies, and extends public.paper_assets with
-- processing lifecycle & generation tracking. Never stores PDF binaries or signed URLs.

begin;

-- 1. Extend public.paper_assets with explicit lifecycle & generation fields
alter table public.paper_assets
    add column if not exists processing_status text not null default 'uploaded';

alter table public.paper_assets
    add column if not exists published_generation_id text;

alter table public.paper_assets
    add column if not exists error_message text;

alter table public.paper_assets
    add column if not exists updated_at timestamptz not null default now();

do $$
begin
    if not exists (
        select 1
        from pg_constraint
        where conname = 'paper_assets_processing_status_check'
          and conrelid = 'public.paper_assets'::regclass
    ) then
        alter table public.paper_assets
            add constraint paper_assets_processing_status_check
            check (processing_status in ('uploaded', 'processing', 'indexed', 'failed'));
    end if;

    if not exists (
        select 1
        from pg_constraint
        where conname = 'paper_assets_owner_scoped_path_check'
          and conrelid = 'public.paper_assets'::regclass
    ) then
        alter table public.paper_assets
            add constraint paper_assets_owner_scoped_path_check
            check (
                storage_bucket = 'research-papers'
                and strpos(storage_path, '..') = 0
                and strpos(storage_path, '\') = 0
                and array_length(string_to_array(storage_path, '/'), 1) = 3
                and split_part(storage_path, '/', 1) = owner_id::text
                and split_part(storage_path, '/', 2) = paper_id::text
                and right(lower(storage_path), 4) = '.pdf'
            );
    end if;
end $$;

create index if not exists paper_assets_owner_checksum_idx
    on public.paper_assets (owner_id, paper_id, checksum_sha256)
    where checksum_sha256 is not null;

drop trigger if exists paper_assets_set_updated_at on public.paper_assets;
create trigger paper_assets_set_updated_at
    before update on public.paper_assets
    for each row execute function public.researchgraph_set_updated_at();

-- Enable owner-scoped UPDATE on public.paper_assets for status/generation updates
drop policy if exists paper_assets_update_own on public.paper_assets;
create policy paper_assets_update_own on public.paper_assets
    for update to authenticated
    using (owner_id = (select auth.uid()))
    with check (owner_id = (select auth.uid()));

grant select, insert, update, delete on public.paper_assets to authenticated;
revoke all on public.paper_assets from anon;

-- 2. Private Supabase Storage bucket for uploaded PDFs (40 MB limit, PDF-only)
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
    'research-papers',
    'research-papers',
    false,
    41943040,
    array['application/pdf']::text[]
)
on conflict (id) do update set
    name = excluded.name,
    public = false,
    file_size_limit = 41943040,
    allowed_mime_types = array['application/pdf']::text[];

-- 3. Strict owner-scoped Storage RLS policies (<owner_uuid>/<paper_uuid>/<object>.pdf)
drop policy if exists research_papers_select_own on storage.objects;
create policy research_papers_select_own on storage.objects
    for select to authenticated
    using (
        bucket_id = 'research-papers'
        and strpos(name, '..') = 0
        and strpos(name, '\') = 0
        and array_length(storage.foldername(name), 1) = 2
        and (storage.foldername(name))[1] = (select auth.uid())::text
        and (storage.foldername(name))[2] ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        and lower(right(name, 4)) = '.pdf'
    );

drop policy if exists research_papers_insert_own on storage.objects;
create policy research_papers_insert_own on storage.objects
    for insert to authenticated
    with check (
        bucket_id = 'research-papers'
        and strpos(name, '..') = 0
        and strpos(name, '\') = 0
        and array_length(storage.foldername(name), 1) = 2
        and (storage.foldername(name))[1] = (select auth.uid())::text
        and (storage.foldername(name))[2] ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        and lower(right(name, 4)) = '.pdf'
    );

drop policy if exists research_papers_delete_own on storage.objects;
create policy research_papers_delete_own on storage.objects
    for delete to authenticated
    using (
        bucket_id = 'research-papers'
        and strpos(name, '..') = 0
        and strpos(name, '\') = 0
        and array_length(storage.foldername(name), 1) = 2
        and (storage.foldername(name))[1] = (select auth.uid())::text
        and (storage.foldername(name))[2] ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        and lower(right(name, 4)) = '.pdf'
    );

commit;
