"""Opt-in live staging integration test for Researcher Profiles (`/api/profile`).

Executes strictly against the dedicated non-production staging Supabase project
(``eeipjpnxbqjbgmqlxpxp``) using real FastAPI JWT verification and real staging
PostgREST requests under RLS. Never mocks profile persistence and never uses a
service-role or secret key.

Gated behind ``RG_RUN_RESEARCHER_PROFILE_STAGING=1``.
"""
from __future__ import annotations

from datetime import datetime
import os
import time
from urllib.parse import urlparse
import uuid

from fastapi.testclient import TestClient
import pytest
import requests

from backend import main, staging_preflight
from backend.auth import verify_access_token

_EXPECTED_STAGING_PROJECT_REF = "eeipjpnxbqjbgmqlxpxp"
_PRODUCTION_PROJECT_REF = "uhwsbovuzmwvbgrynfiy"
_ENABLED = os.getenv("RG_RUN_RESEARCHER_PROFILE_STAGING", "").strip().lower() in {"1", "true", "yes"}

pytestmark = pytest.mark.skipif(
    not _ENABLED,
    reason=(
        "[SKIPPED - OPT-IN STAGING] Set RG_RUN_RESEARCHER_PROFILE_STAGING=1 "
        "to run live staging researcher profile verification."
    ),
)


def _extract_ref(url: str) -> str:
    host = (urlparse(url.strip()).hostname or "").lower()
    if host.endswith(".supabase.co"):
        return host.split(".", 1)[0]
    return ""


def _parse_iso_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _require_safe_staging_env() -> dict[str, str]:
    target = staging_preflight.verify_non_production_staging_target(
        require_allowlist=True,
        require_dsn=False,
    )
    if not target.get("verified_non_production"):
        pytest.fail(f"SAFETY BLOCK: unverified staging target: {target.get('reason')}")

    required_names = (
        "TEST_SUPABASE_URL",
        "TEST_SUPABASE_PUBLISHABLE_KEY",
        "SUPABASE_URL",
        "SUPABASE_PUBLISHABLE_KEY",
        "TEST_SUPABASE_USER_A_JWT",
        "TEST_SUPABASE_USER_B_JWT",
    )
    missing = [name for name in required_names if not os.getenv(name, "").strip()]
    if missing:
        pytest.fail(f"Missing required staging environment variables: {', '.join(missing)}")

    test_url = os.environ["TEST_SUPABASE_URL"].strip().rstrip("/")
    runtime_url = os.environ["SUPABASE_URL"].strip().rstrip("/")
    test_key = os.environ["TEST_SUPABASE_PUBLISHABLE_KEY"].strip()
    runtime_key = os.environ["SUPABASE_PUBLISHABLE_KEY"].strip()

    test_ref = _extract_ref(test_url)
    runtime_ref = _extract_ref(runtime_url)
    if test_ref == _PRODUCTION_PROJECT_REF or runtime_ref == _PRODUCTION_PROJECT_REF:
        pytest.fail("SAFETY BLOCK: production Supabase project ref is forbidden.")
    if test_ref != _EXPECTED_STAGING_PROJECT_REF or runtime_ref != _EXPECTED_STAGING_PROJECT_REF:
        pytest.fail(
            f"SAFETY BLOCK: expected staging project ref {_EXPECTED_STAGING_PROJECT_REF!r}, "
            f"got TEST={test_ref!r} SUPABASE={runtime_ref!r}."
        )
    if test_url != runtime_url:
        pytest.fail("SAFETY BLOCK: SUPABASE_URL must exactly match TEST_SUPABASE_URL.")
    if test_key != runtime_key:
        pytest.fail("SAFETY BLOCK: SUPABASE_PUBLISHABLE_KEY must exactly match TEST_SUPABASE_PUBLISHABLE_KEY.")

    return {
        "supabase_url": test_url,
        "publishable_key": test_key,
        "jwt_a": os.environ["TEST_SUPABASE_USER_A_JWT"].strip(),
        "jwt_b": os.environ["TEST_SUPABASE_USER_B_JWT"].strip(),
    }


@pytest.mark.staging_postgrest_only
def test_live_staging_researcher_profiles_crud_rls_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _require_safe_staging_env()
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")

    supabase_url = cfg["supabase_url"]
    publishable_key = cfg["publishable_key"]
    jwt_a = cfg["jwt_a"]
    jwt_b = cfg["jwt_b"]
    rest_url = f"{supabase_url}/rest/v1/researcher_profiles"

    # Real token verification (never override get_authenticated_caller).
    assert not main.app.dependency_overrides, "Unexpected dependency overrides active during live test."
    owner_a = str(verify_access_token(jwt_a))
    owner_b = str(verify_access_token(jwt_b))
    assert owner_a != owner_b, "Staging test users A and B must be distinct accounts."

    headers_a = {"Authorization": f"Bearer {jwt_a}"}
    headers_b = {"Authorization": f"Bearer {jwt_b}"}
    postgrest_a = {"apikey": publishable_key, "Authorization": f"Bearer {jwt_a}", "Accept": "application/json"}
    postgrest_b = {"apikey": publishable_key, "Authorization": f"Bearer {jwt_b}", "Accept": "application/json"}
    postgrest_anon = {"apikey": publishable_key, "Accept": "application/json"}

    marker = f"staging-profile-smoke-{uuid.uuid4().hex[:10]}"
    synthetic_full_name = f"Staging Smoke {marker}"
    updated_marker = f"{marker}-updated"
    created_by_test = False
    client = TestClient(main.app)

    try:
        # A. Unauthenticated requests must fail closed with 401.
        assert client.get("/api/profile").status_code == 401
        assert client.patch("/api/profile", json={"full_name": marker}).status_code == 401

        # B. User A must start with no existing profile; abort without modifying pre-existing data.
        pre_a = client.get("/api/profile", headers=headers_a)
        assert pre_a.status_code == 200, f"Pre-check GET /api/profile failed: HTTP {pre_a.status_code}"
        pre_body = pre_a.json()
        assert pre_body.get("owner_id") == owner_a
        if pre_body.get("persisted") is True:
            pytest.fail(
                "SAFETY ABORT: Staging User A already has a persisted researcher_profiles row; "
                "refusing to overwrite or delete pre-existing profile data."
            )

        # Create synthetic profile for User A with visibility="public" to confirm RLS still isolates rows.
        create_payload = {
            "full_name": synthetic_full_name,
            "role_title": "Automated Staging Verifier",
            "affiliation": "ResearchGraph Staging",
            "bio": f"Synthetic smoke-test profile {marker}.",
            "orcid": "0000-0002-1825-0097",
            "scholar_url": "https://scholar.google.com/citations?user=staging-smoke",
            "visibility": "public",
            "research_fields": ["Graph RAG", "Verification"],
        }
        r_create = client.patch("/api/profile", headers=headers_a, json=create_payload)
        assert r_create.status_code == 200, f"Create PATCH /api/profile failed: HTTP {r_create.status_code}"
        created_by_test = True
        created = r_create.json()
        assert created["owner_id"] == owner_a
        assert created["persisted"] is True
        assert created["full_name"] == create_payload["full_name"]
        assert created["orcid"] == create_payload["orcid"]
        assert created["visibility"] == "public"
        assert created["research_fields"] == create_payload["research_fields"]
        assert isinstance(created.get("updated_at"), str) and created["updated_at"]
        first_updated_at = _parse_iso_ts(created["updated_at"])

        # Retrieve persisted profile as User A.
        r_get_a = client.get("/api/profile", headers=headers_a)
        assert r_get_a.status_code == 200, f"GET /api/profile failed: HTTP {r_get_a.status_code}"
        got_a = r_get_a.json()
        assert got_a["owner_id"] == owner_a
        assert got_a["persisted"] is True
        assert got_a["bio"] == create_payload["bio"]

        # Update User A profile and verify trigger advances updated_at.
        time.sleep(1.1)
        update_payload = {**create_payload, "bio": f"Updated synthetic profile {updated_marker}."}
        r_update = client.patch("/api/profile", headers=headers_a, json=update_payload)
        assert r_update.status_code == 200, f"Update PATCH /api/profile failed: HTTP {r_update.status_code}"
        updated = r_update.json()
        assert updated["owner_id"] == owner_a
        assert updated["persisted"] is True
        assert updated["bio"] == update_payload["bio"]
        assert isinstance(updated.get("updated_at"), str) and updated["updated_at"]
        second_updated_at = _parse_iso_ts(updated["updated_at"])
        assert second_updated_at > first_updated_at, "Expected updated_at trigger to advance timestamp on UPDATE."

        # C. Two-user RLS isolation: User B cannot read, update, or delete User A's profile.
        r_get_b = client.get("/api/profile", headers=headers_b)
        assert r_get_b.status_code == 200, f"User B GET /api/profile failed: HTTP {r_get_b.status_code}"
        got_b = r_get_b.json()
        assert got_b["owner_id"] == owner_b
        assert got_b["persisted"] is False
        assert marker not in str(got_b)

        b_select = requests.get(
            rest_url,
            params={"owner_id": f"eq.{owner_a}", "select": "*"},
            headers=postgrest_b,
            timeout=(5, 10),
        )
        try:
            assert b_select.status_code == 200, f"User B PostgREST SELECT status: {b_select.status_code}"
            assert b_select.json() == [], "RLS VIOLATION: User B read User A's profile."
        finally:
            b_select.close()

        b_patch = requests.patch(
            rest_url,
            params={"owner_id": f"eq.{owner_a}"},
            headers={**postgrest_b, "Prefer": "return=representation"},
            json={"bio": "unauthorized-overwrite"},
            timeout=(5, 10),
        )
        try:
            assert b_patch.status_code == 200, f"User B PostgREST PATCH status: {b_patch.status_code}"
            assert b_patch.json() == [], "RLS VIOLATION: User B modified User A's profile."
        finally:
            b_patch.close()

        b_delete = requests.delete(
            rest_url,
            params={"owner_id": f"eq.{owner_a}"},
            headers={**postgrest_b, "Prefer": "return=representation"},
            timeout=(5, 10),
        )
        try:
            assert b_delete.status_code == 200, f"User B PostgREST DELETE status: {b_delete.status_code}"
            assert b_delete.json() == [], "RLS VIOLATION: User B deleted User A's profile."
        finally:
            b_delete.close()

        # Verify User A's profile still exists and is unchanged after User B's attempts.
        r_verify_a = client.get("/api/profile", headers=headers_a)
        assert r_verify_a.status_code == 200
        verified_a = r_verify_a.json()
        assert verified_a["persisted"] is True
        assert verified_a["owner_id"] == owner_a
        assert verified_a["bio"] == update_payload["bio"]

        # D. Anonymous access (publishable key, no user JWT) must fail closed.
        anon_get = requests.get(
            rest_url,
            params={"select": "*"},
            headers=postgrest_anon,
            timeout=(5, 10),
        )
        try:
            assert anon_get.status_code in {401, 403}, (
                f"Expected anonymous PostgREST GET to fail closed (401/403), got HTTP {anon_get.status_code}"
            )
            assert marker not in anon_get.text
        finally:
            anon_get.close()

        anon_patch = requests.patch(
            rest_url,
            params={"owner_id": f"eq.{owner_a}"},
            headers=postgrest_anon,
            json={"bio": "unauthorized-anon-overwrite"},
            timeout=(5, 10),
        )
        try:
            assert anon_patch.status_code in {401, 403}, (
                f"Expected anonymous PostgREST PATCH to fail closed (401/403), got HTTP {anon_patch.status_code}"
            )
        finally:
            anon_patch.close()

        anon_delete = requests.delete(
            rest_url,
            params={"owner_id": f"eq.{owner_a}"},
            headers=postgrest_anon,
            timeout=(5, 10),
        )
        try:
            assert anon_delete.status_code in {401, 403}, (
                f"Expected anonymous PostgREST DELETE to fail closed (401/403), got HTTP {anon_delete.status_code}"
            )
        finally:
            anon_delete.close()

        # E. Validation checks (expected HTTP 422 from FastAPI/Pydantic and IdentityValidationError).
        invalid_payloads = [
            ("invalid_orcid", {**update_payload, "orcid": "not-an-orcid"}),
            ("http_scholar_url", {**update_payload, "scholar_url": "http://scholar.google.com/x"}),
            ("javascript_scholar_url", {**update_payload, "scholar_url": "javascript:alert(1)"}),
            ("userinfo_scholar_url", {**update_payload, "scholar_url": "https://user:pass@scholar.google.com/x"}),
            ("too_many_fields", {**update_payload, "research_fields": [f"field-{i}" for i in range(13)]}),
            ("full_name_too_long", {**update_payload, "full_name": "A" * 121}),
            ("invalid_visibility", {**update_payload, "visibility": "everyone"}),
        ]
        for label, payload in invalid_payloads:
            resp = client.patch("/api/profile", headers=headers_a, json=payload)
            assert resp.status_code == 422, f"Expected 422 for {label}, got HTTP {resp.status_code}"

        # Confirm persisted row remains unchanged after rejected invalid requests.
        r_after_invalid = client.get("/api/profile", headers=headers_a)
        assert r_after_invalid.status_code == 200
        assert r_after_invalid.json()["bio"] == update_payload["bio"]
    finally:
        if created_by_test:
            cleanup = requests.delete(
                rest_url,
                params={
                    "owner_id": f"eq.{owner_a}",
                    "full_name": f"eq.{synthetic_full_name}",
                },
                headers={**postgrest_a, "Prefer": "return=representation"},
                timeout=(5, 10),
            )
            try:
                assert cleanup.status_code == 200, f"Cleanup DELETE failed: HTTP {cleanup.status_code}"
                deleted_rows = cleanup.json()
                assert (
                    len(deleted_rows) == 1
                    and deleted_rows[0].get("owner_id") == owner_a
                    and deleted_rows[0].get("full_name") == synthetic_full_name
                ), (
                    "Cleanup aborted safely: expected exactly one row matching both owner_id "
                    "and the unique synthetic full_name marker (never falling back to owner_id alone)."
                )
            finally:
                cleanup.close()

            post_cleanup = client.get("/api/profile", headers=headers_a)
            assert post_cleanup.status_code == 200
            assert post_cleanup.json().get("persisted") is False, "Synthetic profile still persisted after cleanup."
