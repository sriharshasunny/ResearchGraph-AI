-- ResearchGraph AI — Unified Read-Only Staging Verification Suite
-- Covers all 6 chronological migrations:
--   1. 20261125171558_unified_research_data_model.sql
--   2. 20261125171721_restrict_authenticated_table_privileges.sql
--   3. 20261126000001_resolve_or_create_paper_rpc.sql
--   4. 20261205000001_workspace_organizer_cloud_persistence.sql
--   5. 20261206000001_private_pdf_upload_storage.sql
--   6. 20261207000001_research_workflow_deliverables.sql
--
-- Strictly read-only (SELECT statements only). Does not modify or repair schema.
-- Every check emits explicit status values: PASS, FAIL, or WARNING.

-- CHECK 1: Required user-owned tables exist with Row Level Security enabled
WITH required_tables (table_name) AS (
    VALUES
        ('papers'),
        ('paper_identifiers'),
        ('workspaces'),
        ('workspace_papers'),
        ('paper_assets'),
        ('paper_ingestion_status'),
        ('workspace_folders'),
        ('workspace_milestones'),
        ('workspace_chat_sessions'),
        ('workspace_chat_messages'),
        ('research_workflow_deliverables')
)
SELECT
    'CHECK_1_TABLES_AND_RLS' AS check_id,
    rt.table_name AS target,
    (c.oid IS NOT NULL) AS exists_flag,
    coalesce(c.relrowsecurity, false) AS rls_enabled,
    CASE
        WHEN c.oid IS NULL THEN 'FAIL'
        WHEN NOT c.relrowsecurity THEN 'FAIL'
        ELSE 'PASS'
    END AS status,
    CASE
        WHEN c.oid IS NULL THEN 'Required table is missing.'
        WHEN NOT c.relrowsecurity THEN 'Row Level Security is disabled on table.'
        ELSE 'Table exists with RLS enabled.'
    END AS detail
FROM required_tables rt
LEFT JOIN pg_namespace n ON n.nspname = 'public'
LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = rt.table_name AND c.relkind = 'r'
ORDER BY rt.table_name;

-- CHECK 2: Anonymous role holds zero privileges on user-owned tables (always returns explicit PASS or FAIL rows)
WITH required_tables (table_name) AS (
    VALUES
        ('papers'),
        ('paper_identifiers'),
        ('workspaces'),
        ('workspace_papers'),
        ('paper_assets'),
        ('paper_ingestion_status'),
        ('workspace_folders'),
        ('workspace_milestones'),
        ('workspace_chat_sessions'),
        ('workspace_chat_messages'),
        ('research_workflow_deliverables')
),
anon_grants AS (
    SELECT
        rt.table_name,
        string_agg(tp.privilege_type, ', ' ORDER BY tp.privilege_type) AS granted_privileges
    FROM required_tables rt
    LEFT JOIN information_schema.table_privileges tp
        ON tp.table_schema = 'public'
       AND tp.table_name = rt.table_name
       AND tp.grantee = 'anon'
    GROUP BY rt.table_name
)
SELECT
    'CHECK_2_NO_ANON_PRIVS' AS check_id,
    ag.table_name AS target,
    ag.granted_privileges,
    CASE
        WHEN ag.granted_privileges IS NOT NULL THEN 'FAIL'
        ELSE 'PASS'
    END AS status,
    CASE
        WHEN ag.granted_privileges IS NOT NULL THEN 'Anonymous role has unexpected table privileges.'
        ELSE 'Zero anonymous privileges.'
    END AS detail
FROM anon_grants ag
ORDER BY ag.table_name;

-- CHECK 2B: Verify authenticated role holds exact least-privilege table grants (no TRUNCATE, exact expected privilege set)
-- Note: workspace_chat_messages intentionally grants SELECT, INSERT, DELETE without UPDATE (immutable messages; DELETE allows owner/cascade cleanup).
WITH expected_auth_grants (table_name, expected_privileges) AS (
    VALUES
        ('papers', 'DELETE, INSERT, SELECT, UPDATE'),
        ('paper_identifiers', 'DELETE, INSERT, SELECT, UPDATE'),
        ('paper_ingestion_status', 'DELETE, INSERT, SELECT, UPDATE'),
        ('workspaces', 'DELETE, INSERT, SELECT, UPDATE'),
        ('workspace_papers', 'DELETE, INSERT, SELECT, UPDATE'),
        ('paper_assets', 'DELETE, INSERT, SELECT, UPDATE'),
        ('workspace_folders', 'DELETE, INSERT, SELECT, UPDATE'),
        ('workspace_milestones', 'DELETE, INSERT, SELECT, UPDATE'),
        ('workspace_chat_sessions', 'DELETE, INSERT, SELECT, UPDATE'),
        ('workspace_chat_messages', 'DELETE, INSERT, SELECT'),
        ('research_workflow_deliverables', 'DELETE, INSERT, SELECT, UPDATE')
),
actual_auth_grants AS (
    SELECT
        eg.table_name,
        eg.expected_privileges,
        coalesce(string_agg(tp.privilege_type, ', ' ORDER BY tp.privilege_type), '') AS granted_privileges
    FROM expected_auth_grants eg
    LEFT JOIN information_schema.table_privileges tp
        ON tp.table_schema = 'public'
       AND tp.table_name = eg.table_name
       AND tp.grantee = 'authenticated'
    GROUP BY eg.table_name, eg.expected_privileges
)
SELECT
    'CHECK_2B_AUTHENTICATED_PRIVS' AS check_id,
    aag.table_name AS target,
    aag.expected_privileges,
    aag.granted_privileges,
    CASE
        WHEN aag.granted_privileges = '' THEN 'FAIL'
        WHEN position('TRUNCATE' in aag.granted_privileges) > 0 THEN 'FAIL'
        WHEN aag.granted_privileges <> aag.expected_privileges THEN 'FAIL'
        ELSE 'PASS'
    END AS status,
    CASE
        WHEN aag.granted_privileges = '' THEN 'Authenticated role lacks required table privileges.'
        WHEN position('TRUNCATE' in aag.granted_privileges) > 0 THEN 'Authenticated role must not hold TRUNCATE privilege.'
        WHEN aag.granted_privileges <> aag.expected_privileges THEN 'Authenticated privileges do not match least-privilege migration grants.'
        ELSE 'Authenticated role holds exact expected least-privilege grants.'
    END AS detail
FROM actual_auth_grants aag
ORDER BY aag.table_name;

-- CHECK 3: Verify public.resolve_or_create_paper(jsonb, jsonb) RPC exists, uses SECURITY INVOKER, and locks out anon execute
WITH expected_rpc AS (
    SELECT 'public.resolve_or_create_paper(jsonb,jsonb)' AS signature
),
matched_proc AS (
    SELECT
        p.oid,
        p.prosecdef,
        has_function_privilege('authenticated', p.oid, 'EXECUTE') AS auth_exec,
        has_function_privilege('anon', p.oid, 'EXECUTE') AS anon_exec
    FROM pg_proc p
    JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public'
      AND p.proname = 'resolve_or_create_paper'
      AND oidvectortypes(p.proargtypes) = 'jsonb, jsonb'
)
SELECT
    'CHECK_3_RESOLVE_OR_CREATE_PAPER_RPC' AS check_id,
    er.signature AS target,
    (mp.oid IS NOT NULL) AS exists_flag,
    coalesce(mp.prosecdef, false) AS security_definer,
    coalesce(mp.auth_exec, false) AS authenticated_execute,
    coalesce(mp.anon_exec, false) AS anon_execute,
    CASE
        WHEN mp.oid IS NULL THEN 'FAIL'
        WHEN mp.anon_exec THEN 'FAIL'
        WHEN NOT mp.auth_exec THEN 'FAIL'
        WHEN mp.prosecdef THEN 'FAIL'
        ELSE 'PASS'
    END AS status,
    CASE
        WHEN mp.oid IS NULL THEN 'RPC public.resolve_or_create_paper(jsonb, jsonb) is missing.'
        WHEN mp.anon_exec THEN 'Anonymous role must not hold EXECUTE on resolve_or_create_paper.'
        WHEN NOT mp.auth_exec THEN 'Authenticated role lacks EXECUTE on resolve_or_create_paper.'
        WHEN mp.prosecdef THEN 'RPC resolve_or_create_paper must be SECURITY INVOKER (prosecdef=false), not SECURITY DEFINER.'
        ELSE 'RPC exists as SECURITY INVOKER with least-privilege authenticated EXECUTE only.'
    END AS detail
FROM expected_rpc er
LEFT JOIN matched_proc mp ON true;

-- CHECK 4: Verify expected columns on public.paper_assets
WITH expected_columns (column_name) AS (
    VALUES
        ('id'),
        ('owner_id'),
        ('paper_id'),
        ('asset_kind'),
        ('storage_bucket'),
        ('storage_path'),
        ('file_name'),
        ('content_type'),
        ('byte_size'),
        ('checksum_sha256'),
        ('version_number'),
        ('processing_status'),
        ('published_generation_id'),
        ('error_message'),
        ('created_at'),
        ('updated_at')
)
SELECT
    'CHECK_4_PAPER_ASSETS_COLUMNS' AS check_id,
    ec.column_name AS target,
    (c.column_name IS NOT NULL) AS exists_flag,
    c.data_type,
    CASE
        WHEN c.column_name IS NULL THEN 'FAIL'
        ELSE 'PASS'
    END AS status,
    CASE
        WHEN c.column_name IS NULL THEN 'Expected paper_assets column is missing.'
        ELSE 'Column present.'
    END AS detail
FROM expected_columns ec
LEFT JOIN information_schema.columns c
    ON c.table_schema = 'public'
   AND c.table_name = 'paper_assets'
   AND c.column_name = ec.column_name
ORDER BY ec.column_name;

-- CHECK 5: Explicitly verify private 'research-papers' bucket exists and is strictly non-public
WITH expected_bucket (bucket_id) AS (
    VALUES ('research-papers')
)
SELECT
    'CHECK_5_PRIVATE_BUCKET' AS check_id,
    eb.bucket_id AS target,
    (b.id IS NOT NULL) AS exists_flag,
    b.public,
    b.file_size_limit,
    b.allowed_mime_types,
    CASE
        WHEN b.id IS NULL THEN 'FAIL'
        WHEN b.public IS DISTINCT FROM false THEN 'FAIL'
        WHEN b.file_size_limit IS DISTINCT FROM 41943040 THEN 'FAIL'
        WHEN b.allowed_mime_types IS DISTINCT FROM array['application/pdf']::text[] THEN 'FAIL'
        ELSE 'PASS'
    END AS status,
    CASE
        WHEN b.id IS NULL THEN 'Private storage bucket research-papers is missing.'
        WHEN b.public IS DISTINCT FROM false THEN 'Bucket must have public = false.'
        WHEN b.file_size_limit IS DISTINCT FROM 41943040 THEN 'Bucket file_size_limit must be 41943040 bytes (40 MB).'
        WHEN b.allowed_mime_types IS DISTINCT FROM array['application/pdf']::text[] THEN 'Bucket allowed_mime_types must restrict uploads to application/pdf.'
        ELSE 'Private bucket is configured with 40 MB PDF-only enforcement.'
    END AS detail
FROM expected_bucket eb
LEFT JOIN storage.buckets b ON b.id = eb.bucket_id;

-- CHECK 6: Verify private Storage RLS policies and inspect owner-scoping + WITH CHECK expressions
WITH expected_storage_policies (cmd, policy_name) AS (
    VALUES
        ('SELECT', 'research_papers_select_own'),
        ('INSERT', 'research_papers_insert_own'),
        ('DELETE', 'research_papers_delete_own')
),
matched AS (
    SELECT
        esp.cmd,
        esp.policy_name,
        p.policyname AS found_policy,
        p.roles AS policy_roles,
        coalesce(p.qual, '') AS qual_expr,
        coalesce(p.with_check, '') AS with_check_expr
    FROM expected_storage_policies esp
    LEFT JOIN pg_policies p
        ON p.schemaname = 'storage'
       AND p.tablename = 'objects'
       AND p.policyname = esp.policy_name
       AND p.cmd = esp.cmd
)
SELECT
    'CHECK_6_STORAGE_POLICIES' AS check_id,
    m.policy_name AS target,
    m.cmd,
    m.policy_roles,
    m.qual_expr,
    m.with_check_expr,
    CASE
        WHEN m.found_policy IS NULL THEN 'FAIL'
        WHEN NOT ('authenticated' = ANY(coalesce(m.policy_roles, ARRAY[]::name[]))) THEN 'FAIL'
        WHEN ('anon' = ANY(coalesce(m.policy_roles, ARRAY[]::name[])) OR 'public' = ANY(coalesce(m.policy_roles, ARRAY[]::name[]))) THEN 'FAIL'
        WHEN m.cmd = 'INSERT' AND (
            position('auth.uid()' in lower(m.with_check_expr)) = 0
            OR position('research-papers' in lower(m.with_check_expr)) = 0
            OR position('storage.foldername' in lower(m.with_check_expr)) = 0
        ) THEN 'FAIL'
        WHEN m.cmd IN ('SELECT', 'DELETE') AND (
            position('auth.uid()' in lower(m.qual_expr)) = 0
            OR position('research-papers' in lower(m.qual_expr)) = 0
            OR position('storage.foldername' in lower(m.qual_expr)) = 0
        ) THEN 'FAIL'
        WHEN (
            position('..' in lower(coalesce(m.qual_expr, '') || ' ' || coalesce(m.with_check_expr, ''))) = 0
            OR position('.pdf' in lower(coalesce(m.qual_expr, '') || ' ' || coalesce(m.with_check_expr, ''))) = 0
        ) THEN 'WARNING'
        ELSE 'PASS'
    END AS status,
    CASE
        WHEN m.found_policy IS NULL THEN 'Expected storage.objects RLS policy is missing.'
        WHEN NOT ('authenticated' = ANY(coalesce(m.policy_roles, ARRAY[]::name[]))) THEN 'Storage RLS policy does not target the authenticated role.'
        WHEN ('anon' = ANY(coalesce(m.policy_roles, ARRAY[]::name[])) OR 'public' = ANY(coalesce(m.policy_roles, ARRAY[]::name[]))) THEN 'Storage RLS policy must not apply to anon or public roles.'
        WHEN m.cmd = 'INSERT' AND (
            position('auth.uid()' in lower(m.with_check_expr)) = 0
            OR position('research-papers' in lower(m.with_check_expr)) = 0
            OR position('storage.foldername' in lower(m.with_check_expr)) = 0
        ) THEN 'INSERT policy WITH CHECK does not enforce owner-scoped bucket/folder ownership.'
        WHEN m.cmd IN ('SELECT', 'DELETE') AND (
            position('auth.uid()' in lower(m.qual_expr)) = 0
            OR position('research-papers' in lower(m.qual_expr)) = 0
            OR position('storage.foldername' in lower(m.qual_expr)) = 0
        ) THEN 'Policy USING expression does not enforce owner-scoped bucket/folder ownership.'
        WHEN (
            position('..' in lower(coalesce(m.qual_expr, '') || ' ' || coalesce(m.with_check_expr, ''))) = 0
            OR position('.pdf' in lower(coalesce(m.qual_expr, '') || ' ' || coalesce(m.with_check_expr, ''))) = 0
        ) THEN 'Owner check present, but traversal or .pdf suffix guard was not matched in policy text.'
        ELSE 'Storage RLS policy enforces owner-scoped bucket, folder, and PDF constraints.'
    END AS detail
FROM matched m
ORDER BY m.cmd, m.policy_name;

-- CHECK 7: Verify RLS policy coverage and owner-scoping across all user-owned public tables
WITH required_policies (tablename, cmd, policyname) AS (
    VALUES
        ('papers', 'SELECT', 'papers_select_own'),
        ('papers', 'INSERT', 'papers_insert_own'),
        ('papers', 'UPDATE', 'papers_update_own'),
        ('papers', 'DELETE', 'papers_delete_own'),
        ('paper_identifiers', 'SELECT', 'paper_identifiers_select_own'),
        ('paper_identifiers', 'INSERT', 'paper_identifiers_insert_own'),
        ('paper_identifiers', 'DELETE', 'paper_identifiers_delete_own'),
        ('workspaces', 'SELECT', 'workspaces_select_own'),
        ('workspaces', 'INSERT', 'workspaces_insert_own'),
        ('workspaces', 'UPDATE', 'workspaces_update_own'),
        ('workspaces', 'DELETE', 'workspaces_delete_own'),
        ('workspace_papers', 'SELECT', 'workspace_papers_select_own'),
        ('workspace_papers', 'INSERT', 'workspace_papers_insert_own'),
        ('workspace_papers', 'UPDATE', 'workspace_papers_update_own'),
        ('workspace_papers', 'DELETE', 'workspace_papers_delete_own'),
        ('paper_assets', 'SELECT', 'paper_assets_select_own'),
        ('paper_assets', 'INSERT', 'paper_assets_insert_own'),
        ('paper_assets', 'UPDATE', 'paper_assets_update_own'),
        ('paper_assets', 'DELETE', 'paper_assets_delete_own'),
        ('paper_ingestion_status', 'SELECT', 'paper_ingestion_status_select_own'),
        ('paper_ingestion_status', 'INSERT', 'paper_ingestion_status_insert_own'),
        ('paper_ingestion_status', 'UPDATE', 'paper_ingestion_status_update_own'),
        ('paper_ingestion_status', 'DELETE', 'paper_ingestion_status_delete_own'),
        ('workspace_folders', 'SELECT', 'workspace_folders_select_own'),
        ('workspace_folders', 'INSERT', 'workspace_folders_insert_own'),
        ('workspace_folders', 'UPDATE', 'workspace_folders_update_own'),
        ('workspace_folders', 'DELETE', 'workspace_folders_delete_own'),
        ('workspace_milestones', 'SELECT', 'workspace_milestones_select_own'),
        ('workspace_milestones', 'INSERT', 'workspace_milestones_insert_own'),
        ('workspace_milestones', 'UPDATE', 'workspace_milestones_update_own'),
        ('workspace_milestones', 'DELETE', 'workspace_milestones_delete_own'),
        ('workspace_chat_sessions', 'SELECT', 'workspace_chat_sessions_select_own'),
        ('workspace_chat_sessions', 'INSERT', 'workspace_chat_sessions_insert_own'),
        ('workspace_chat_sessions', 'UPDATE', 'workspace_chat_sessions_update_own'),
        ('workspace_chat_sessions', 'DELETE', 'workspace_chat_sessions_delete_own'),
        ('workspace_chat_messages', 'SELECT', 'workspace_chat_messages_select_own'),
        ('workspace_chat_messages', 'INSERT', 'workspace_chat_messages_insert_own'),
        ('workspace_chat_messages', 'DELETE', 'workspace_chat_messages_delete_own'),
        ('research_workflow_deliverables', 'SELECT', 'research_workflow_deliverables_select_own'),
        ('research_workflow_deliverables', 'INSERT', 'research_workflow_deliverables_insert_own'),
        ('research_workflow_deliverables', 'UPDATE', 'research_workflow_deliverables_update_own'),
        ('research_workflow_deliverables', 'DELETE', 'research_workflow_deliverables_delete_own')
)
SELECT
    'CHECK_7_TABLE_RLS_POLICIES' AS check_id,
    rp.tablename || '.' || rp.policyname AS target,
    rp.cmd,
    p.qual,
    p.with_check,
    CASE
        WHEN p.policyname IS NULL THEN 'FAIL'
        WHEN rp.cmd IN ('INSERT', 'UPDATE') AND position('auth.uid()' in lower(coalesce(p.with_check, ''))) = 0 THEN 'FAIL'
        WHEN rp.cmd IN ('SELECT', 'UPDATE', 'DELETE') AND position('auth.uid()' in lower(coalesce(p.qual, ''))) = 0 THEN 'FAIL'
        ELSE 'PASS'
    END AS status,
    CASE
        WHEN p.policyname IS NULL THEN 'Expected owner-scoped RLS policy is missing.'
        WHEN rp.cmd IN ('INSERT', 'UPDATE') AND position('auth.uid()' in lower(coalesce(p.with_check, ''))) = 0 THEN 'Missing owner auth.uid() WITH CHECK guard.'
        WHEN rp.cmd IN ('SELECT', 'UPDATE', 'DELETE') AND position('auth.uid()' in lower(coalesce(p.qual, ''))) = 0 THEN 'Missing owner auth.uid() USING guard.'
        ELSE 'Policy enforces owner isolation.'
    END AS detail
FROM required_policies rp
LEFT JOIN pg_policies p
    ON p.schemaname = 'public'
   AND p.tablename = rp.tablename
   AND p.policyname = rp.policyname
   AND p.cmd = rp.cmd
ORDER BY rp.tablename, rp.cmd, rp.policyname;
