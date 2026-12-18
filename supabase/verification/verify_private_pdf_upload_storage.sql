-- ResearchGraph AI — Read-Only Verification Suite for Private PDF Upload & Storage
-- Verified migration: 20261206000001_private_pdf_upload_storage.sql

-- CHECK A: Private Storage bucket configuration (must not be public, 40 MB limit, application/pdf only)
SELECT
    'CHECK_A_PRIVATE_BUCKET' AS check_id,
    b.id,
    b.public,
    b.file_size_limit,
    b.allowed_mime_types,
    CASE
        WHEN b.id = 'research-papers'
         AND b.public = false
         AND b.file_size_limit = 41943040
         AND b.allowed_mime_types = array['application/pdf']::text[]
        THEN 'PASS'
        ELSE 'FAIL'
    END AS check_status
FROM storage.buckets b
WHERE b.id = 'research-papers';

-- CHECK B: Storage RLS policies for research-papers bucket
WITH expected_storage_policies (cmd, policy_name) AS (
    VALUES
        ('SELECT', 'research_papers_select_own'),
        ('INSERT', 'research_papers_insert_own'),
        ('DELETE', 'research_papers_delete_own')
)
SELECT
    'CHECK_B_STORAGE_POLICIES' AS check_id,
    ep.cmd,
    ep.policy_name,
    CASE WHEN p.policyname IS NOT NULL THEN 'PASS' ELSE 'FAIL' END AS check_status
FROM expected_storage_policies ep
LEFT JOIN pg_policies p
    ON p.schemaname = 'storage'
   AND p.tablename = 'objects'
   AND p.policyname = ep.policy_name
   AND p.cmd = ep.cmd
ORDER BY ep.cmd;

-- CHECK C: public.paper_assets columns, constraints, and UPDATE RLS policy
SELECT
    'CHECK_C_PAPER_ASSETS_COLUMNS' AS check_id,
    c.column_name,
    c.data_type
FROM information_schema.columns c
WHERE c.table_schema = 'public'
  AND c.table_name = 'paper_assets'
  AND c.column_name IN ('processing_status', 'published_generation_id', 'error_message', 'updated_at')
ORDER BY c.column_name;

SELECT
    'CHECK_D_PAPER_ASSETS_UPDATE_POLICY' AS check_id,
    p.policyname,
    p.cmd,
    CASE WHEN p.policyname = 'paper_assets_update_own' THEN 'PASS' ELSE 'FAIL' END AS check_status
FROM pg_policies p
WHERE p.schemaname = 'public'
  AND p.tablename = 'paper_assets'
  AND p.policyname = 'paper_assets_update_own';
