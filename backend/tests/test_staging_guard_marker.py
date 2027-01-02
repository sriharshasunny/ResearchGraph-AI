"""Unit tests for the staging_postgrest_only marker and DSN-exemption safety guard."""
from __future__ import annotations

import pytest

from backend.tests.integration import conftest as integration_conftest


def _set_valid_staging_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("RG_STAGING_CONFIRMED", "1")
    monkeypatch.setenv("RG_REQUIRE_STAGING_ALLOWLIST", "1")
    monkeypatch.setenv("RG_STAGING_PROJECT_ALLOWLIST", "eeipjpnxbqjbgmqlxpxp")
    monkeypatch.setenv("TEST_SUPABASE_URL", "https://eeipjpnxbqjbgmqlxpxp.supabase.co")
    monkeypatch.setenv("SUPABASE_URL", "https://eeipjpnxbqjbgmqlxpxp.supabase.co")
    monkeypatch.setenv("TEST_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    monkeypatch.setenv("TEST_SUPABASE_USER_A_JWT", "jwt-a")
    monkeypatch.setenv("TEST_SUPABASE_USER_B_JWT", "jwt-b")
    monkeypatch.delenv("TEST_POSTGRES_DSN", raising=False)


def test_postgrest_only_guard_allows_missing_dsn_with_valid_staging_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_staging_env(monkeypatch)
    integration_conftest.reject_production_environment(require_dsn=False)


def test_unmarked_guard_still_requires_postgres_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_valid_staging_env(monkeypatch)
    with pytest.raises(RuntimeError, match="TEST_POSTGRES_DSN"):
        integration_conftest.reject_production_environment()


def test_postgrest_only_guard_still_rejects_production_env_and_prod_ref(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_staging_env(monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError, match="APP_ENV=production"):
        integration_conftest.reject_production_environment(require_dsn=False)

    _set_valid_staging_env(monkeypatch)
    monkeypatch.setenv("RG_STAGING_PROJECT_ALLOWLIST", "uhwsbovuzmwvbgrynfiy")
    monkeypatch.setenv("TEST_SUPABASE_URL", "https://uhwsbovuzmwvbgrynfiy.supabase.co")
    monkeypatch.setenv("SUPABASE_URL", "https://uhwsbovuzmwvbgrynfiy.supabase.co")
    with pytest.raises(RuntimeError, match="production"):
        integration_conftest.reject_production_environment(require_dsn=False)


def test_postgrest_only_guard_rejects_unapproved_ref_and_missing_allowlist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_valid_staging_env(monkeypatch)
    monkeypatch.delenv("RG_STAGING_PROJECT_ALLOWLIST", raising=False)
    with pytest.raises(RuntimeError, match="RG_STAGING_PROJECT_ALLOWLIST"):
        integration_conftest.reject_production_environment(require_dsn=False)

    _set_valid_staging_env(monkeypatch)
    monkeypatch.setenv("TEST_SUPABASE_URL", "https://otherproject1234.supabase.co")
    monkeypatch.setenv("SUPABASE_URL", "https://otherproject1234.supabase.co")
    with pytest.raises(RuntimeError, match="SAFETY BLOCK"):
        integration_conftest.reject_production_environment(require_dsn=False)


def test_researcher_profiles_live_test_carries_staging_postgrest_only_marker() -> None:
    from backend.tests.integration import test_staging_researcher_profiles as mod

    marks = [m.name for m in getattr(mod.test_live_staging_researcher_profiles_crud_rls_and_validation, "pytestmark", [])]
    assert "staging_postgrest_only" in marks
