-- Verification script for 20261207000001_research_workflow_deliverables.sql

select
    tablename,
    rowsecurity
from pg_tables
where schemaname = 'public'
  and tablename = 'research_workflow_deliverables';

select
    policyname,
    cmd,
    qual,
    with_check
from pg_policies
where schemaname = 'public'
  and tablename = 'research_workflow_deliverables'
order by policyname;

select
    grantee,
    privilege_type
from information_schema.role_table_grants
where table_schema = 'public'
  and table_name = 'research_workflow_deliverables'
order by grantee, privilege_type;
