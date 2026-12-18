-- ResearchGraph AI — Read-Only Verification Suite for Workspace Organizer Persistence
-- Verified migration: 20261205000001_workspace_organizer_cloud_persistence.sql

-- CHECK A: New tables exist with RLS enabled
WITH expected_tables (table_name) AS (
    VALUES
        ('workspace_folders'),
        ('workspace_milestones'),
        ('workspace_chat_sessions'),
        ('workspace_chat_messages')
)
SELECT
    'CHECK_A_ORGANIZER_TABLES_AND_RLS' AS check_id,
    et.table_name,
    (c.oid IS NOT NULL) AS table_exists,
    coalesce(c.relrowsecurity, false) AS rls_enabled,
    CASE WHEN c.oid IS NOT NULL AND c.relrowsecurity THEN 'PASS' ELSE 'FAIL' END AS check_status
FROM expected_tables et
LEFT JOIN pg_namespace n ON n.nspname = 'public'
LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = et.table_name AND c.relkind = 'r'
ORDER BY et.table_name;

-- CHECK B: RLS policies present for every organizer operation
WITH expected_policies (table_name, cmd, policy_name) AS (
    VALUES
        ('workspace_papers', 'UPDATE', 'workspace_papers_update_own'),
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
        ('workspace_chat_messages', 'DELETE', 'workspace_chat_messages_delete_own')
)
SELECT
    'CHECK_B_ORGANIZER_POLICIES' AS check_id,
    ep.table_name,
    ep.cmd,
    ep.policy_name,
    CASE WHEN p.policyname IS NOT NULL THEN 'PASS' ELSE 'FAIL' END AS check_status
FROM expected_policies ep
LEFT JOIN pg_policies p
    ON p.schemaname = 'public'
   AND p.tablename = ep.table_name
   AND p.policyname = ep.policy_name
   AND p.cmd = ep.cmd
ORDER BY ep.table_name, ep.cmd;

-- CHECK C: No anon privileges on organizer tables
SELECT
    'CHECK_C_NO_ANON_ACCESS' AS check_id,
    tp.table_name,
    tp.grantee,
    tp.privilege_type
FROM information_schema.table_privileges tp
WHERE tp.table_schema = 'public'
  AND tp.table_name IN (
      'workspace_folders',
      'workspace_milestones',
      'workspace_chat_sessions',
      'workspace_chat_messages'
  )
  AND tp.grantee = 'anon';
