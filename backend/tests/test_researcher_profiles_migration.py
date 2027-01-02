"""Static contract tests for the researcher_profiles migration and verification scripts.

NOTE: These tests inspect SQL text and alignment with backend/paper_identity.py.
They do NOT execute PostgreSQL DDL/RLS and must NOT be treated as a substitute for
running supabase/verification/test_researcher_profiles_local.sql against a disposable
local PostgreSQL instance and supabase/verification/verify_researcher_profiles.sql on staging.
"""
from __future__ import annotations

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
MIGRATION_SQL = ROOT / "supabase" / "migrations" / "20270102000001_add_researcher_profiles.sql"
VERIFY_SQL = ROOT / "supabase" / "verification" / "verify_researcher_profiles.sql"
LOCAL_TEST_SQL = ROOT / "supabase" / "verification" / "test_researcher_profiles_local.sql"
RUNBOOK_MD = ROOT / "docs" / "RESEARCHER_PROFILES_MIGRATION_RUNBOOK.md"


def _strip_sql_comments(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def test_migration_is_transactional_idempotent_and_least_privilege() -> None:
    raw = MIGRATION_SQL.read_text(encoding="utf-8")
    sql = _strip_sql_comments(raw).lower()

    assert sql.strip().startswith("begin;")
    assert sql.strip().endswith("commit;")

    # Idempotence patterns
    assert "create table if not exists public.researcher_profiles" in sql
    assert "create or replace function public.researchgraph_touch_researcher_profile()" in sql
    assert "drop trigger if exists researcher_profiles_touch_updated_at on public.researcher_profiles;" in sql
    for action in ("select", "insert", "update", "delete"):
        assert f"drop policy if exists researcher_profiles_owner_{action} on public.researcher_profiles;" in sql

    # Owner FK cascade & trigger search_path safety
    assert "owner_id uuid primary key references auth.users(id) on delete cascade" in sql
    assert "set search_path = public" in sql
    assert "security definer" not in sql

    # Strict RLS enablement and per-command authenticated-only policies
    assert "alter table public.researcher_profiles enable row level security;" in sql
    assert "using (owner_id = (select auth.uid()))" in sql
    assert "with check (owner_id = (select auth.uid()))" in sql
    assert "to anon" not in sql
    assert "to public" not in sql

    # Least-privilege grants (no TRUNCATE, REFERENCES, TRIGGER)
    assert "revoke all privileges on table public.researcher_profiles from anon, authenticated;" in sql
    assert "grant select, insert, update, delete on table public.researcher_profiles to authenticated;" in sql
    for forbidden in ("truncate", "references (", "grant all"):
        assert forbidden not in sql


def test_migration_columns_and_bounds_match_backend_profile_payload() -> None:
    sql = _strip_sql_comments(MIGRATION_SQL.read_text(encoding="utf-8")).lower()
    for expected_col in (
        "owner_id",
        "full_name",
        "role_title",
        "affiliation",
        "bio",
        "orcid",
        "scholar_url",
        "visibility",
        "research_fields",
        "created_at",
        "updated_at",
    ):
        assert re.search(rf"\b{expected_col}\b", sql), f"Missing column {expected_col}"

    # Bounds aligned with backend/paper_identity.py
    assert "char_length(full_name) <= 120" in sql
    assert "char_length(role_title) <= 160" in sql
    assert "char_length(affiliation) <= 200" in sql
    assert "char_length(bio) <= 1000" in sql
    assert "char_length(orcid) <= 64" in sql
    assert "char_length(scholar_url) <= 300" in sql
    assert "scholar_url ~* '^https://'" in sql
    assert "visibility in ('public', 'private')" in sql
    assert "cardinality(research_fields) <= 12" in sql


def test_verify_script_is_strictly_read_only_and_covers_all_invariants() -> None:
    raw = VERIFY_SQL.read_text(encoding="utf-8")
    upper = _strip_sql_comments(raw).upper()

    for write_kw in ("INSERT INTO", "UPDATE ", "DELETE FROM", "CREATE TABLE", "ALTER TABLE", "DROP TABLE", "TRUNCATE "):
        assert write_kw not in upper, f"Unexpected write statement {write_kw!r} in read-only verify script"

    for check_id in (
        "CHECK_1_TABLE_AND_RLS",
        "CHECK_2_COLUMNS",
        "CHECK_3_OWNER_FK",
        "CHECK_4_TRIGGER_FUNCTION",
        "CHECK_5_TRIGGER",
        "CHECK_6_RLS_POLICIES",
        "CHECK_7_NO_ANON_OR_PUBLIC_PRIVS",
        "CHECK_8_AUTHENTICATED_PRIVS",
    ):
        assert check_id in raw


def test_local_disposable_db_script_and_runbook_exist_and_guard_targets() -> None:
    local_sql = LOCAL_TEST_SQL.read_text(encoding="utf-8")
    assert "DO NOT RUN AGAINST STAGING" in local_sql
    assert "rollback;" in local_sql.lower()
    assert local_sql.count(r"\ir ../migrations/20270102000001_add_researcher_profiles.sql") == 2

    runbook = RUNBOOK_MD.read_text(encoding="utf-8")
    for section in ("## 1. Prerequisites", "## 2. Preflight", "## 3. Apply", "## 4. Post-Apply", "## 5. Review Findings", "## 6. Rollback"):
        assert section in runbook
    assert "eeipjpnxbqjbgmqlxpxp" in runbook
    assert "verify_researcher_profiles.sql" in runbook
