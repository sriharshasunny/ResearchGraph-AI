-- Private Supabase Storage bucket for user-uploaded research PDFs.
-- Object names are owner_id/paper_id/random-id.pdf. RLS is required for
-- every object operation; the bucket is never public.

begin;

insert into storage.buckets (
    id,
    name,
    public,
    file_size_limit,
    allowed_mime_types
)
values (
    'research-papers',
    'research-papers',
    false,
    41943040,
    array['application/pdf']::text[]
)
on conflict (id) do update
set
    name = excluded.name,
    public = false,
    file_size_limit = excluded.file_size_limit,
    allowed_mime_types = excluded.allowed_mime_types;

drop policy if exists research_papers_select_own on storage.objects;
create policy research_papers_select_own
on storage.objects
for select
to authenticated
using (
    bucket_id = 'research-papers'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);

drop policy if exists research_papers_insert_own on storage.objects;
create policy research_papers_insert_own
on storage.objects
for insert
to authenticated
with check (
    bucket_id = 'research-papers'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);

drop policy if exists research_papers_delete_own on storage.objects;
create policy research_papers_delete_own
on storage.objects
for delete
to authenticated
using (
    bucket_id = 'research-papers'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);

commit;
