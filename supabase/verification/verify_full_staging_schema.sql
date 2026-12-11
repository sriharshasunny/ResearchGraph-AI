-- ResearchGraph AI — Unified Read-Only Staging Verification Suite
-- Covers migrations:
--   20261125171558_unified_research_data_model.sql
--   20261125171721_restrict_authenticated_table_privileges.sql
--   20261205000001_workspace_organizer_cloud_persistence.sql
--   20261206000001_private_pdf_upload_storage.sql
--   20261207000001_research_workflow_deliverables.sql

-- 1. Verify RLS enabled across all user-owned public tables
WITH required_tables (table_name) AS (
    VALUES
        ('papers'),
        ('paper_identifiers'),
        ('workspaces'),
        ('workspace_papers'),
        ('paper_assets'),
        ('workspace_folders'),
        ('workspace_milestones'),
        ('workspace_chat_sessions'),
        ('workspace_chat_messages'),
        ('research_workflow_deliverables')
)
SELECT
    'CHECK_1_TABLES_AND_RLS' AS check_id,
    rt.table_name,
    (c.oid IS NOT NULL) AS exists_flag,
    coalesce(c.relrowsecurity, false) AS rls_enabled,
    CASE WHEN c.oid IS NOT NULL AND c.relrowsecurity THEN 'PASS' ELSE 'FAIL' END AS status
FROM required_tables rt
LEFT JOIN pg_namespace n ON n.nspname = 'public'
LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = rt.table_name AND c.relkind = 'r'
ORDER BY rt.table_name;

-- 2. Verify anonymous role holds zero privileges on user-owned tables
SELECT
    'CHECK_2_NO_ANON_PRIVS' AS check_id,
    table_name,
    grantee,
    privilege_type,
    'FAIL' AS status
FROM information_schema.table_privileges
WHERE table_schema = 'public'
  AND grantee = 'anon'
  AND table_name IN (
      'papers', 'paper_identifiers', 'workspaces', 'workspace_papers',
      'paper_assets', 'workspace_folders', 'workspace_milestones',
      'workspace_chat_sessions', 'workspace_chat_messages',
      'research_workflow_deliverables'
  );

-- 3. Verify private research-papers storage bucket settings
SELECT
    'CHECK_3_PRIVATE_BUCKET' AS check_id,
    id,
    public,
    file_size_limit,
    allowed_mime_types,
    CASE
        WHEN id = 'research-papers'
         AND public = false
         AND file_size_limit = 41943040
         AND allowed_mime_types = array['application/pdf']::text[]
        THEN 'PASS'
        ELSE 'FAIL'
    END AS status
FROM storage.buckets
WHERE id = 'research-papers';

-- 4. Verify RLS policies exist across deliverables, storage, and workspace organizer tables
SELECT
    schemaname,
    tablename,
    policyname,
    cmd
FROM pg_policies
WHERE (schemaname = 'public' AND tablename IN (
    'papers', 'paper_identifiers', 'workspaces', 'workspace_papers',
    'paper_assets', 'workspace_folders', 'workspace_milestones',
    'workspace_chat_sessions', 'workspace_chat_messages',
    'research_workflow_deliverables'
))
   OR (schemaname = 'storage' AND tablename = 'objects' AND policyname LIKE 'research_papers_%')
ORDER BY schemaname, tablename, cmd, policyname;
