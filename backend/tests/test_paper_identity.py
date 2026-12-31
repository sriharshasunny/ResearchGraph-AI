"""Unit tests and env-gated DB integration tests for Stage 8B paper identity resolution."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import importlib
import os
import re
import threading
import time
import uuid

import pytest
import requests

from backend import paper_identity
from backend.auth import AuthenticatedCaller
from backend.identifiers import (
    InvalidIdentifierError,
    NormalizedIdentifier,
    normalize_arxiv,
    normalize_doi,
    normalize_openalex,
    normalize_pmcid,
    normalize_pmid,
    normalize_uuid,
)
from backend.paper_identity import (
    AliasConflictError,
    IdentityAuthenticationError,
    IdentityConfigurationError,
    IdentityServiceUnavailable,
    IdentityValidationError,
    PaperIdentityError,
    PaperLookupResult,
    PaperMetadataInput,
    PaperResolutionResult,
    StoredPaperRecord,
    WorkspaceConflictError,
    WorkspaceNotFoundError,
    WorkspaceResourceNotFoundError,
    add_paper_to_workspace,
    append_workspace_chat_message,
    create_owned_workspace,
    create_workspace_chat_session,
    create_workspace_folder,
    create_workspace_milestone,
    delete_owned_workspace,
    delete_workspace_chat_session,
    delete_workspace_folder,
    delete_workspace_milestone,
    ensure_default_workspace_folders,
    get_identifiers_for_paper,
    get_owned_paper,
    get_workspace_organizer_bundle,
    list_workspace_chat_messages,
    list_workspace_chat_sessions,
    list_workspace_folders,
    list_workspace_milestones,
    lookup_paper_ids_by_identifiers,
    map_provider_metadata_to_input,
    rename_workspace_folder,
    resolve_or_create_paper,
    stored_paper_to_metadata_dict,
    update_owned_workspace,
    update_workspace_chat_session,
    update_workspace_milestone,
    update_workspace_paper_state,
)

PROJECT_URL = "https://researchgraph-fixture.supabase.co"
USER_A = "00000000-0000-4000-8000-000000000001"
USER_B = "00000000-0000-4000-8000-000000000002"
TOKEN_A = "Bearer-subject-A-jwt-fixture"
TOKEN_B = "Bearer-subject-B-jwt-fixture"


class StatefulFakePostgrest:
    """In-memory transactional mirror of resolve_or_create_paper for isolated service tests."""

    def __init__(self, token_to_uid: dict[str, str] | None = None) -> None:
        self._lock = threading.Lock()
        self.token_to_uid = token_to_uid or {TOKEN_A: USER_A, TOKEN_B: USER_B}
        self.papers: dict[str, dict] = {}
        self.identifiers: dict[tuple[str, str, str], dict] = {}
        self.requests_seen: list[dict] = []
        self.inject_failure: tuple[int, dict] | None = None
        self.inject_get_failure: tuple[int, object] | None = None
        self.inject_foreign_leak: bool = False

    class _FakeResponse:
        def __init__(self, status_code: int, payload: object):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            if isinstance(self._payload, Exception):
                raise self._payload
            return self._payload

    def get(self, url, *, params=None, headers=None, timeout=None):
        with self._lock:
            params = params or {}
            headers = headers or {}
            self.requests_seen.append(
                {"method": "GET", "url": url, "params": params, "headers": headers, "timeout": timeout}
            )
            if self.inject_get_failure is not None:
                code, body = self.inject_get_failure
                return self._FakeResponse(code, body)

            auth_header = headers.get("Authorization", "")
            token = auth_header.removeprefix("Bearer ").strip()
            owner_id = self.token_to_uid.get(token)
            if not owner_id:
                return self._FakeResponse(401, {"code": "28000", "message": "RG_UNAUTHENTICATED"})

            owner_filter = str(params.get("owner_id") or "")
            expected_owner = owner_filter.removeprefix("eq.") if owner_filter.startswith("eq.") else owner_id

            if url.endswith("/rest/v1/papers"):
                id_filter = str(params.get("id") or "")
                target_id = id_filter.removeprefix("eq.")
                rows = []
                for paper_id, rec in self.papers.items():
                    if paper_id != target_id:
                        continue
                    if not self.inject_foreign_leak and rec["owner_id"] != expected_owner:
                        continue
                    p = rec.get("paper") or {}
                    rows.append(
                        {
                            "id": rec["id"],
                            "owner_id": rec["owner_id"],
                            "title": p.get("title", "Untitled paper"),
                            "abstract": p.get("abstract"),
                            "publication_year": p.get("publication_year"),
                            "venue": p.get("venue"),
                            "source_provider": p.get("source_provider", "other"),
                            "source_url": p.get("source_url"),
                            "pdf_url": p.get("pdf_url"),
                            "open_access": p.get("open_access"),
                            "access_type": p.get("access_type", "metadata_only"),
                            "metadata": p.get("metadata", {}),
                            "created_at": "2026-12-03T00:00:00Z",
                            "updated_at": "2026-12-03T00:00:00Z",
                        }
                    )
                return self._FakeResponse(200, rows[:1])

            if url.endswith("/rest/v1/paper_identifiers"):
                paper_filter = str(params.get("paper_id") or "")
                or_expr = str(params.get("or") or "")
                rows = []
                if paper_filter.startswith("eq."):
                    target_paper_id = paper_filter.removeprefix("eq.")
                    for (row_owner, _row_type, _row_norm), item in self.identifiers.items():
                        if not self.inject_foreign_leak and row_owner != expected_owner:
                            continue
                        if item["paper_id"] == target_paper_id:
                            rows.append(
                                {
                                    "paper_id": item["paper_id"],
                                    "owner_id": item["owner_id"],
                                    "identifier_type": item["identifier_type"],
                                    "original_value": item["original_value"],
                                    "normalized_value": item["normalized_value"],
                                    "is_primary": bool(item.get("is_primary", False)),
                                }
                            )
                    if str(params.get("order") or "").startswith("is_primary.desc"):
                        rows.sort(
                            key=lambda r: (
                                0 if r.get("is_primary") else 1,
                                str(r["identifier_type"]),
                                str(r["normalized_value"]),
                            )
                        )
                    return self._FakeResponse(200, rows)

                clause_pairs = re.findall(
                    r'and\(identifier_type\.eq\.([^,]+),normalized_value\.eq\."((?:\\.|[^"\\])*)"\)',
                    or_expr,
                )
                wanted = {
                    (id_type, norm.replace('\\"', '"').replace("\\\\", "\\"))
                    for id_type, norm in clause_pairs
                }
                for (row_owner, row_type, row_norm), item in self.identifiers.items():
                    if not self.inject_foreign_leak and row_owner != expected_owner:
                        continue
                    if (row_type, row_norm) in wanted:
                        rows.append(
                            {
                                "paper_id": item["paper_id"],
                                "owner_id": item["owner_id"],
                                "identifier_type": item["identifier_type"],
                                "normalized_value": item["normalized_value"],
                            }
                        )
                return self._FakeResponse(200, rows)

            return self._FakeResponse(404, {"message": "Not found"})

    def post(self, url, *, json, headers, timeout):
        with self._lock:
            self.requests_seen.append({"method": "POST", "url": url, "json": json, "headers": headers, "timeout": timeout})
            if self.inject_failure is not None:
                code, body = self.inject_failure
                return self._FakeResponse(code, body)

            auth_header = headers.get("Authorization", "")
            token = auth_header.removeprefix("Bearer ").strip()
            owner_id = self.token_to_uid.get(token)
            if not owner_id:
                return self._FakeResponse(401, {"code": "28000", "message": "RG_UNAUTHENTICATED"})

            items = json.get("p_identifiers")
            if not isinstance(items, list) or not items:
                return self._FakeResponse(400, {"code": "22023", "message": "RG_INVALID_IDENTIFIER"})

            matched: set[str] = set()
            for item in items:
                key = (owner_id, item["identifier_type"], item["normalized_value"])
                if key in self.identifiers:
                    matched.add(self.identifiers[key]["paper_id"])

            if len(matched) > 1:
                ordered = ",".join(sorted(matched))
                return self._FakeResponse(
                    409,
                    {"code": "P0409", "message": f"RG_ALIAS_CONFLICT: identifiers resolve to multiple papers ({ordered})"},
                )

            if len(matched) == 1:
                paper_id = next(iter(matched))
                created = False
            else:
                paper_id = str(uuid.uuid4())
                self.papers[paper_id] = {"id": paper_id, "owner_id": owner_id, "paper": json.get("p_paper", {})}
                created = True

            for item in items:
                key = (owner_id, item["identifier_type"], item["normalized_value"])
                self.identifiers.setdefault(
                    key,
                    {
                        "owner_id": owner_id,
                        "paper_id": paper_id,
                        "identifier_type": item["identifier_type"],
                        "normalized_value": item["normalized_value"],
                        "original_value": item["original_value"],
                        "is_primary": bool(item.get("is_primary", False)),
                    },
                )

            return self._FakeResponse(200, {"paper_id": paper_id, "created": created})


def _configure_env(monkeypatch, fake_store: StatefulFakePostgrest | None = None):
    monkeypatch.setenv("SUPABASE_URL", PROJECT_URL)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_fixture")
    store = fake_store or StatefulFakePostgrest()
    monkeypatch.setattr(paper_identity.requests, "post", store.post)
    monkeypatch.setattr(paper_identity.requests, "get", store.get)
    return store


def test_creates_new_paper_and_resolves_idempotently(monkeypatch):
    store = _configure_env(monkeypatch)
    doi = normalize_doi("https://doi.org/10.48550/arXiv.1706.03762")

    first = resolve_or_create_paper(
        access_token=TOKEN_A,
        identifiers=[doi],
        paper=PaperMetadataInput(title="Attention Is All You Need", source_provider="openalex"),
    )
    second = resolve_or_create_paper(
        access_token=TOKEN_A,
        identifiers=[normalize_doi("10.48550/ARXIV.1706.03762")],
    )

    assert first.created is True
    assert second.created is False
    assert first.paper_id == second.paper_id
    assert len(store.papers) == 1
    # Verify caller JWT & publishable key are sent (never service-role)
    req = store.requests_seen[0]
    assert req["url"] == f"{PROJECT_URL}/rest/v1/rpc/resolve_or_create_paper"
    assert req["headers"]["Authorization"] == f"Bearer {TOKEN_A}"
    assert req["headers"]["apikey"] == "sb_publishable_fixture"


def test_adds_arxiv_and_openalex_aliases_to_existing_paper(monkeypatch):
    store = _configure_env(monkeypatch)
    doi = normalize_doi("10.48550/arXiv.1706.03762")
    arxiv = normalize_arxiv("arXiv:1706.03762v7")
    openalex = normalize_openalex("https://openalex.org/W2626778328")

    initial = resolve_or_create_paper(access_token=TOKEN_A, identifiers=[doi])
    added_arxiv = resolve_or_create_paper(access_token=TOKEN_A, identifiers=[doi, arxiv])
    added_oa = resolve_or_create_paper(access_token=TOKEN_A, identifiers=[arxiv, openalex])

    assert initial.created is True
    assert added_arxiv.created is False and added_arxiv.paper_id == initial.paper_id
    assert added_oa.created is False and added_oa.paper_id == initial.paper_id
    assert len(store.papers) == 1
    assert len(store.identifiers) == 3


def test_multiple_new_identifiers_create_single_paper_and_deduplicate_request(monkeypatch):
    store = _configure_env(monkeypatch)
    doi_1 = normalize_doi("10.1234/abc")
    doi_2 = normalize_doi("https://doi.org/10.1234/ABC")
    arxiv = normalize_arxiv("1706.03762v5")

    res = resolve_or_create_paper(access_token=TOKEN_A, identifiers=[doi_1, doi_2, arxiv])
    assert res.created is True
    assert len(res.identifiers) == 2
    assert len(store.requests_seen[0]["json"]["p_identifiers"]) == 2
    assert len(store.papers) == 1


def test_alias_conflict_raises_conflict_error_with_paper_ids(monkeypatch):
    store = _configure_env(monkeypatch)
    doi_a = normalize_doi("10.1000/paper-a")
    arxiv_b = normalize_arxiv("2301.00002v1")

    res_a = resolve_or_create_paper(access_token=TOKEN_A, identifiers=[doi_a])
    res_b = resolve_or_create_paper(access_token=TOKEN_A, identifiers=[arxiv_b])
    assert res_a.paper_id != res_b.paper_id

    with pytest.raises(AliasConflictError) as exc_info:
        resolve_or_create_paper(access_token=TOKEN_A, identifiers=[doi_a, arxiv_b])

    assert set(exc_info.value.conflicting_paper_ids) == {str(res_a.paper_id), str(res_b.paper_id)}
    assert len(store.papers) == 2


def test_concurrent_requests_for_same_doi_and_overlapping_aliases_converge(monkeypatch):
    store = _configure_env(monkeypatch)
    doi = normalize_doi("10.1000/race")
    arxiv = normalize_arxiv("2401.00001")

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [
            pool.submit(
                resolve_or_create_paper,
                access_token=TOKEN_A,
                identifiers=[doi] if idx % 2 == 0 else [doi, arxiv],
            )
            for idx in range(6)
        ]
        results: list[PaperResolutionResult] = [f.result() for f in futures]

    distinct_uuids = {r.paper_id for r in results}
    assert len(distinct_uuids) == 1
    assert sum(1 for r in results if r.created) == 1
    assert len(store.papers) == 1


def test_cross_user_isolation_creates_distinct_uuids_for_same_doi(monkeypatch):
    store = _configure_env(monkeypatch)
    doi = normalize_doi("10.1000/shared-doi")

    res_a = resolve_or_create_paper(access_token=TOKEN_A, identifiers=[doi])
    res_b = resolve_or_create_paper(access_token=TOKEN_B, identifiers=[doi])

    assert res_a.created is True and res_b.created is True
    assert res_a.paper_id != res_b.paper_id
    assert len(store.papers) == 2


def test_payload_never_transmits_owner_id_and_preserves_arxiv_original_version(monkeypatch):
    store = _configure_env(monkeypatch)
    arxiv = normalize_arxiv("arXiv:1706.03762v7")
    resolve_or_create_paper(
        access_token=TOKEN_A,
        identifiers=[arxiv],
        paper=PaperMetadataInput(
            title="Attention Is All You Need",
            source_provider="arxiv",
            metadata={"extra": "ok"},
        ),
    )

    payload = store.requests_seen[0]["json"]
    assert "owner_id" not in payload["p_paper"]
    assert all("owner_id" not in item for item in payload["p_identifiers"])
    assert payload["p_identifiers"][0]["original_value"] == "arXiv:1706.03762v7"
    assert payload["p_identifiers"][0]["normalized_value"] == "1706.03762"


def test_migration_enforces_security_invoker_advisory_lock_and_23505_recovery():
    from pathlib import Path

    sql = Path("supabase/migrations/20261126000001_resolve_or_create_paper_rpc.sql").read_text(encoding="utf-8").lower()
    assert "security invoker" in sql
    assert "security definer" not in sql
    assert "auth.uid()" in sql
    assert "pg_advisory_xact_lock" in sql
    assert "when unique_violation then" in sql
    assert "errcode = 'p0409'" in sql
    assert "revoke all on function public.resolve_or_create_paper(jsonb, jsonb) from public, anon;" in sql
    assert "grant execute on function public.resolve_or_create_paper(jsonb, jsonb) to authenticated;" in sql


def test_unauthenticated_and_invalid_inputs_are_rejected_before_or_by_rpc(monkeypatch):
    store = _configure_env(monkeypatch)
    doi = normalize_doi("10.1000/valid")

    with pytest.raises(IdentityAuthenticationError):
        resolve_or_create_paper(access_token="   ", identifiers=[doi])

    with pytest.raises(IdentityAuthenticationError):
        resolve_or_create_paper(access_token="invalid-token", identifiers=[doi])

    with pytest.raises(IdentityValidationError):
        resolve_or_create_paper(access_token=TOKEN_A, identifiers=[])

    with pytest.raises(IdentityValidationError):
        resolve_or_create_paper(
            access_token=TOKEN_A,
            identifiers=[NormalizedIdentifier("doi", "10.1000/abc", "FORGED-NORM")],
        )

    with pytest.raises(IdentityValidationError):
        resolve_or_create_paper(
            access_token=TOKEN_A,
            identifiers=[NormalizedIdentifier("bad_type", "x", "x")],  # type: ignore[arg-type]
        )

    with pytest.raises(IdentityValidationError):
        resolve_or_create_paper(
            access_token=TOKEN_A,
            identifiers=[doi],
            paper=PaperMetadataInput(publication_year=999),
        )

    # No papers created on any invalid call
    assert len(store.papers) == 0


def test_error_mappings_for_config_network_5xx_and_malformed_response(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_PUBLISHABLE_KEY", raising=False)
    doi = normalize_doi("10.1000/valid")

    with pytest.raises(IdentityConfigurationError):
        resolve_or_create_paper(access_token=TOKEN_A, identifiers=[doi])

    monkeypatch.setenv("SUPABASE_URL", PROJECT_URL)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_fixture")

    def raise_network(*_args, **_kwargs):
        raise requests.ConnectTimeout("timed out")

    monkeypatch.setattr(paper_identity.requests, "post", raise_network)
    with pytest.raises(IdentityServiceUnavailable):
        resolve_or_create_paper(access_token=TOKEN_A, identifiers=[doi])

    store = _configure_env(monkeypatch)
    store.inject_failure = (503, {"message": "service down"})
    with pytest.raises(IdentityServiceUnavailable):
        resolve_or_create_paper(access_token=TOKEN_A, identifiers=[doi])

    store.inject_failure = (400, {"code": "22023", "message": "RG_INVALID_IDENTIFIER: bad"})
    with pytest.raises(IdentityValidationError):
        resolve_or_create_paper(access_token=TOKEN_A, identifiers=[doi])

    store.inject_failure = (200, {"paper_id": "not-a-uuid", "created": True})
    with pytest.raises(PaperIdentityError):
        resolve_or_create_paper(access_token=TOKEN_A, identifiers=[doi])


def _live_supabase_env() -> tuple[str, str, str, str] | None:
    url = os.getenv("TEST_SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("TEST_SUPABASE_PUBLISHABLE_KEY", "").strip()
    jwt_a = os.getenv("TEST_SUPABASE_USER_A_JWT", "").strip()
    jwt_b = os.getenv("TEST_SUPABASE_USER_B_JWT", "").strip()
    if url and key and jwt_a and jwt_b:
        return url, key, jwt_a, jwt_b
    return None


def _strict_live_mode_enabled() -> bool:
    return os.getenv("REQUIRE_LIVE_IDENTITY_TESTS", "").strip() == "1"


def _require_live_supabase_env() -> tuple[str, str, str, str]:
    env = _live_supabase_env()
    if env is None:
        raise AssertionError(
            "REQUIRE_LIVE_IDENTITY_TESTS=1 is set, but TEST_SUPABASE_URL, "
            "TEST_SUPABASE_PUBLISHABLE_KEY, TEST_SUPABASE_USER_A_JWT, and TEST_SUPABASE_USER_B_JWT "
            "are not all configured."
        )
    return env


_STAGING_PROJECT_REF = "eeipjpnxbqjbgmqlxpxp"
_PRODUCTION_PROJECT_REF = "uhwsbovuzmwvbgrynfiy"
_LIBPQ_REDIRECT_ENV_VARS = ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE")
_LIBPQ_REDIRECT_KEYS = frozenset({"hostaddr", "service", "servicefile"})


def _validate_staging_harness_dsn(dsn: str) -> None:
    """Validate that TEST_POSTGRES_HARNESS_DSN targets the staging project without libpq redirection."""
    cleaned = (dsn or "").strip()
    if not cleaned:
        raise AssertionError(
            "TEST_POSTGRES_HARNESS_DSN must be configured for direct PostgreSQL 23505 tests "
            "(never falls back to TEST_POSTGRES_DSN)."
        )
    for var in _LIBPQ_REDIRECT_ENV_VARS:
        if os.getenv(var, "").strip():
            raise AssertionError(f"Refusing direct PostgreSQL test while libpq redirect env var {var} is set.")
    psycopg = _import_psycopg_for_dsn_test()
    try:
        params = psycopg.conninfo.conninfo_to_dict(cleaned)
    except Exception as exc:
        raise AssertionError("TEST_POSTGRES_HARNESS_DSN could not be parsed as a valid PostgreSQL DSN.") from exc
    if _LIBPQ_REDIRECT_KEYS & params.keys():
        raise AssertionError("TEST_POSTGRES_HARNESS_DSN must not contain hostaddr, service, or servicefile.")
    host = str(params.get("host") or "").lower()
    user = str(params.get("user") or "").lower()
    if _PRODUCTION_PROJECT_REF in host or _PRODUCTION_PROJECT_REF in user:
        raise AssertionError("Refusing to run direct PostgreSQL test against the production project.")
    is_direct_staging = host == f"db.{_STAGING_PROJECT_REF}.supabase.co"
    is_pooler_staging = bool(
        re.fullmatch(r"[a-z0-9-]+\.pooler\.supabase\.com", host)
        and user.endswith(f".{_STAGING_PROJECT_REF}")
    )
    if not (is_direct_staging or is_pooler_staging):
        raise AssertionError(
            f"TEST_POSTGRES_HARNESS_DSN does not identify the approved staging project ({_STAGING_PROJECT_REF})."
        )


def _verify_harness_role_safety(conn) -> None:
    """Ensure the harness login is NOSUPERUSER, NOBYPASSRLS, NOINHERIT, and can assume authenticated + read stats."""
    with conn.cursor() as cur:
        cur.execute(
            "select "
            "  r.rolsuper, "
            "  r.rolbypassrls, "
            "  r.rolinherit, "
            "  pg_has_role(current_user, 'authenticated', 'MEMBER'), "
            "  pg_has_role(current_user, 'pg_read_all_stats', 'MEMBER') "
            "from pg_roles r where r.rolname = current_user"
        )
        row = cur.fetchone()
    if row is None:
        raise AssertionError("Could not inspect current PostgreSQL harness role in pg_roles.")
    is_super, bypass_rls, is_inherit, is_auth_member, is_stats_member = row
    if is_super:
        raise AssertionError("TEST_POSTGRES_HARNESS_DSN role must NOT be a superuser.")
    if bypass_rls:
        raise AssertionError("TEST_POSTGRES_HARNESS_DSN role must have NOBYPASSRLS.")
    if is_inherit:
        raise AssertionError("TEST_POSTGRES_HARNESS_DSN role must have NOINHERIT.")
    if not is_auth_member:
        raise AssertionError("TEST_POSTGRES_HARNESS_DSN role must be a member of 'authenticated'.")
    if not is_stats_member:
        raise AssertionError("TEST_POSTGRES_HARNESS_DSN role must be a member of 'pg_read_all_stats'.")


def _require_live_postgres_env() -> tuple[str, str, str, str, str]:
    url, key, jwt_a, jwt_b = _require_live_supabase_env()
    harness_dsn = os.getenv("TEST_POSTGRES_HARNESS_DSN", "").strip()
    _validate_staging_harness_dsn(harness_dsn)
    return url, key, jwt_a, jwt_b, harness_dsn


_LIVE_ENV_MISSING = _live_supabase_env() is None and not _strict_live_mode_enabled()
_DIRECT_PG_ENV_MISSING = (
    (_live_supabase_env() is None or not os.getenv("TEST_POSTGRES_HARNESS_DSN", "").strip())
    and not _strict_live_mode_enabled()
)
_LIVE_SKIP_REASON = (
    "[SKIPPED - NOT LIVE VERIFIED] Requires TEST_SUPABASE_URL, TEST_SUPABASE_PUBLISHABLE_KEY, "
    "TEST_SUPABASE_USER_A_JWT, and TEST_SUPABASE_USER_B_JWT (set REQUIRE_LIVE_IDENTITY_TESTS=1 to fail instead of skip)."
)
_DIRECT_PG_SKIP_REASON = (
    "[SKIPPED - NOT LIVE VERIFIED] Requires TEST_POSTGRES_HARNESS_DSN and TEST_SUPABASE_* test user env vars "
    "(set REQUIRE_LIVE_IDENTITY_TESTS=1 to fail instead of skip)."
)


def _live_rest_headers(publishable_key: str, jwt_token: str) -> dict[str, str]:
    return {
        "apikey": publishable_key,
        "Authorization": f"Bearer {jwt_token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _verify_test_user_identity(url: str, publishable_key: str, jwt_token: str, label: str) -> str:
    """Resolve and verify a real authenticated Supabase user UUID without logging tokens."""
    res = requests.get(
        f"{url}/auth/v1/user",
        headers={
            "apikey": publishable_key,
            "Authorization": f"Bearer {jwt_token}",
            "Accept": "application/json",
        },
        timeout=10,
    )
    if res.status_code != 200:
        raise AssertionError(f"{label} JWT could not be verified via /auth/v1/user (HTTP {res.status_code}).")
    payload = res.json()
    if not isinstance(payload, dict) or payload.get("is_anonymous") is True:
        raise AssertionError(f"{label} must be a non-anonymous authenticated user.")
    try:
        return normalize_uuid(str(payload.get("id") or ""))
    except InvalidIdentifierError as exc:
        raise AssertionError(f"{label} returned an invalid user UUID from /auth/v1/user.") from exc


def _live_rest_get(url: str, publishable_key: str, jwt_token: str, table: str, params: dict[str, str]) -> list[dict]:
    res = requests.get(
        f"{url}/rest/v1/{table}",
        params=params,
        headers=_live_rest_headers(publishable_key, jwt_token),
        timeout=10,
    )
    res.raise_for_status()
    return res.json()


def _live_cleanup_papers(url: str, publishable_key: str, jwt_token: str, paper_ids: set[str]) -> None:
    if not paper_ids:
        return
    ids_filter = f"in.({','.join(sorted(paper_ids))})"
    res = requests.delete(
        f"{url}/rest/v1/papers",
        params={"id": ids_filter},
        headers=_live_rest_headers(publishable_key, jwt_token),
        timeout=10,
    )
    if res.status_code not in (200, 204):
        raise AssertionError(f"Test cleanup DELETE /rest/v1/papers failed with HTTP {res.status_code}.")


def _import_psycopg_for_dsn_test():
    try:
        return importlib.import_module("psycopg")
    except ImportError as exc:
        raise RuntimeError(
            "TEST_POSTGRES_HARNESS_DSN is configured, so psycopg must be installed (see requirements-dev.txt)."
        ) from exc


def _wait_until_racer_blocked(check_fn, *, timeout_seconds: float = 5.0, poll_interval: float = 0.05) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if check_fn():
            return
        time.sleep(poll_interval)
    raise TimeoutError("Timed out waiting for competing transaction to block on expected unique-index lock.")


@pytest.mark.skipif(_LIVE_ENV_MISSING, reason=_LIVE_SKIP_REASON)
def test_live_supabase_paper_creation_aliases_and_idempotency(monkeypatch):
    url, key, jwt_a, _jwt_b = _require_live_supabase_env()
    monkeypatch.setenv("SUPABASE_URL", url)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", key)

    run_tag = uuid.uuid4().hex[:12]
    created_ids: set[str] = set()
    try:
        doi = normalize_doi(f"10.99999/rg-live-{run_tag}")
        res_1 = resolve_or_create_paper(
            access_token=jwt_a,
            identifiers=[doi],
            paper=PaperMetadataInput(title=f"Live Test Paper {run_tag}", source_provider="openalex"),
        )
        created_ids.add(str(res_1.paper_id))
        assert res_1.created is True

        res_2 = resolve_or_create_paper(
            access_token=jwt_a,
            identifiers=[normalize_doi(f"https://doi.org/10.99999/RG-LIVE-{run_tag}")],
        )
        assert res_2.created is False
        assert res_2.paper_id == res_1.paper_id

        arxiv = normalize_arxiv(f"2501.{int(uuid.uuid4().int % 89999) + 10000:05d}v2")
        res_3 = resolve_or_create_paper(access_token=jwt_a, identifiers=[doi, arxiv])
        assert res_3.created is False and res_3.paper_id == res_1.paper_id

        openalex = normalize_openalex(f"W{9000000000 + (uuid.uuid4().int % 900000000)}")
        res_4 = resolve_or_create_paper(access_token=jwt_a, identifiers=[arxiv, openalex])
        assert res_4.created is False and res_4.paper_id == res_1.paper_id

        aliases = _live_rest_get(url, key, jwt_a, "paper_identifiers", {"paper_id": f"eq.{res_1.paper_id}"})
        assert len(aliases) == 3

        # Multiple previously unknown aliases create one paper row
        doi_multi = normalize_doi(f"10.99999/rg-multi-{run_tag}")
        arxiv_multi = normalize_arxiv(f"2502.{int(uuid.uuid4().int % 89999) + 10000:05d}")
        res_multi = resolve_or_create_paper(access_token=jwt_a, identifiers=[doi_multi, arxiv_multi])
        created_ids.add(str(res_multi.paper_id))
        assert res_multi.created is True
        multi_aliases = _live_rest_get(url, key, jwt_a, "paper_identifiers", {"paper_id": f"eq.{res_multi.paper_id}"})
        assert len(multi_aliases) == 2
    finally:
        _live_cleanup_papers(url, key, jwt_a, created_ids)


@pytest.mark.skipif(_LIVE_ENV_MISSING, reason=_LIVE_SKIP_REASON)
def test_live_supabase_alias_conflict_and_transaction_rollback(monkeypatch):
    url, key, jwt_a, _jwt_b = _require_live_supabase_env()
    monkeypatch.setenv("SUPABASE_URL", url)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", key)

    run_tag = uuid.uuid4().hex[:12]
    created_ids: set[str] = set()
    try:
        doi_a = normalize_doi(f"10.99999/rg-conflict-a-{run_tag}")
        arxiv_b = normalize_arxiv(f"2503.{int(uuid.uuid4().int % 89999) + 10000:05d}")
        oa_unregistered = normalize_openalex(f"W{8000000000 + (uuid.uuid4().int % 900000000)}")

        res_a = resolve_or_create_paper(access_token=jwt_a, identifiers=[doi_a])
        res_b = resolve_or_create_paper(access_token=jwt_a, identifiers=[arxiv_b])
        created_ids.update({str(res_a.paper_id), str(res_b.paper_id)})
        assert res_a.paper_id != res_b.paper_id

        with pytest.raises(AliasConflictError) as exc_info:
            resolve_or_create_paper(access_token=jwt_a, identifiers=[doi_a, arxiv_b, oa_unregistered])

        assert set(exc_info.value.conflicting_paper_ids) == {str(res_a.paper_id), str(res_b.paper_id)}

        # Ensure conflict rolled back completely and left no extra alias
        oa_rows = _live_rest_get(
            url,
            key,
            jwt_a,
            "paper_identifiers",
            {"identifier_type": "eq.openalex", "normalized_value": f"eq.{oa_unregistered.normalized_value}"},
        )
        assert oa_rows == []
        doi_rows = _live_rest_get(
            url, key, jwt_a, "paper_identifiers", {"normalized_value": f"eq.{doi_a.normalized_value}"}
        )
        arxiv_rows = _live_rest_get(
            url, key, jwt_a, "paper_identifiers", {"normalized_value": f"eq.{arxiv_b.normalized_value}"}
        )
        assert doi_rows[0]["paper_id"] == str(res_a.paper_id)
        assert arxiv_rows[0]["paper_id"] == str(res_b.paper_id)
    finally:
        _live_cleanup_papers(url, key, jwt_a, created_ids)


@pytest.mark.skipif(_LIVE_ENV_MISSING, reason=_LIVE_SKIP_REASON)
def test_live_supabase_concurrent_resolution_advisory_locks_and_conflicts(monkeypatch):
    url, key, jwt_a, _jwt_b = _require_live_supabase_env()
    monkeypatch.setenv("SUPABASE_URL", url)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", key)

    run_tag = uuid.uuid4().hex[:12]
    created_ids: set[str] = set()
    try:
        doi = normalize_doi(f"10.99999/rg-concurrent-{run_tag}")
        arxiv = normalize_arxiv(f"2504.{int(uuid.uuid4().int % 89999) + 10000:05d}")

        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [
                pool.submit(
                    resolve_or_create_paper,
                    access_token=jwt_a,
                    identifiers=[doi] if i % 2 == 0 else [doi, arxiv],
                )
                for i in range(8)
            ]
            results = [f.result() for f in futures]

        winning_ids = {str(r.paper_id) for r in results}
        created_ids.update(winning_ids)
        assert len(winning_ids) == 1
        assert sum(1 for r in results if r.created) == 1

        alias_rows = _live_rest_get(
            url, key, jwt_a, "paper_identifiers", {"normalized_value": f"in.({doi.normalized_value},{arxiv.normalized_value})"}
        )
        assert {row["paper_id"] for row in alias_rows} == winning_ids
        assert len(alias_rows) == 2
    finally:
        _live_cleanup_papers(url, key, jwt_a, created_ids)


@pytest.mark.skipif(_LIVE_ENV_MISSING, reason=_LIVE_SKIP_REASON)
def test_live_supabase_rls_user_isolation_and_unauthenticated_rejection(monkeypatch):
    url, key, jwt_a, jwt_b = _require_live_supabase_env()
    monkeypatch.setenv("SUPABASE_URL", url)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", key)

    user_a_id = _verify_test_user_identity(url, key, jwt_a, "TEST_SUPABASE_USER_A_JWT")
    user_b_id = _verify_test_user_identity(url, key, jwt_b, "TEST_SUPABASE_USER_B_JWT")
    assert user_a_id != user_b_id

    run_tag = uuid.uuid4().hex[:12]
    ids_a: set[str] = set()
    ids_b: set[str] = set()
    try:
        shared_doi = normalize_doi(f"10.99999/rg-rls-{run_tag}")
        res_a = resolve_or_create_paper(access_token=jwt_a, identifiers=[shared_doi])
        res_b = resolve_or_create_paper(access_token=jwt_b, identifiers=[shared_doi])
        ids_a.add(str(res_a.paper_id))
        ids_b.add(str(res_b.paper_id))

        assert res_a.paper_id != res_b.paper_id
        assert _live_rest_get(url, key, jwt_a, "papers", {"id": f"eq.{res_b.paper_id}"}) == []
        assert _live_rest_get(url, key, jwt_b, "papers", {"id": f"eq.{res_a.paper_id}"}) == []
        assert _live_rest_get(url, key, jwt_a, "paper_identifiers", {"paper_id": f"eq.{res_b.paper_id}"}) == []
        assert _live_rest_get(url, key, jwt_b, "paper_identifiers", {"paper_id": f"eq.{res_a.paper_id}"}) == []

        # Attempt to spoof owner_id in raw RPC p_paper JSON payload using verified User B UUID
        spoof_doi = normalize_doi(f"10.99999/rg-spoof-{run_tag}")
        spoof_res = requests.post(
            f"{url}/rest/v1/rpc/resolve_or_create_paper",
            json={
                "p_identifiers": [
                    {
                        "identifier_type": "doi",
                        "original_value": spoof_doi.original_value,
                        "normalized_value": spoof_doi.normalized_value,
                    }
                ],
                "p_paper": {"owner_id": user_b_id, "title": "Owner Spoof Attempt"},
            },
            headers=_live_rest_headers(key, jwt_a),
            timeout=10,
        )
        spoof_res.raise_for_status()
        spoof_paper_id = spoof_res.json()["paper_id"]
        ids_a.add(spoof_paper_id)
        assert _live_rest_get(url, key, jwt_b, "papers", {"id": f"eq.{spoof_paper_id}"}) == []
        assert len(_live_rest_get(url, key, jwt_a, "papers", {"id": f"eq.{spoof_paper_id}"})) == 1

        # Unauthenticated RPC call (anon key only, no Bearer JWT) must be rejected
        unauth_res = requests.post(
            f"{url}/rest/v1/rpc/resolve_or_create_paper",
            json={
                "p_identifiers": [
                    {
                        "identifier_type": "doi",
                        "original_value": shared_doi.original_value,
                        "normalized_value": shared_doi.normalized_value,
                    }
                ],
                "p_paper": {"title": "Unauthenticated Attempt"},
            },
            headers={"apikey": key, "Content-Type": "application/json"},
            timeout=10,
        )
        assert unauth_res.status_code in (401, 403)
    finally:
        cleanup_errors: list[Exception] = []
        for label, tok, p_ids in (("user_a", jwt_a, ids_a), ("user_b", jwt_b, ids_b)):
            try:
                _live_cleanup_papers(url, key, tok, p_ids)
            except Exception as exc:
                cleanup_errors.append(RuntimeError(f"{label}: {exc}"))
        if cleanup_errors:
            raise AssertionError("; ".join(str(err) for err in cleanup_errors)) from cleanup_errors[0]


@pytest.mark.skipif(_DIRECT_PG_ENV_MISSING, reason=_DIRECT_PG_SKIP_REASON)
def test_live_postgres_direct_23505_unique_violation_recovery():  # pragma: no cover
    url, key, jwt_a, _jwt_b, harness_dsn = _require_live_postgres_env()
    psycopg = _import_psycopg_for_dsn_test()
    user_a_id = _verify_test_user_identity(url, key, jwt_a, "TEST_SUPABASE_USER_A_JWT")
    test_doi = f"10.99999/rg-23505-{uuid.uuid4().hex[:12]}"
    winner_paper_id = str(uuid.uuid4())

    with psycopg.connect(harness_dsn, autocommit=False) as conn_winner:
        _verify_harness_role_safety(conn_winner)
        with conn_winner.cursor() as cur_w:
            cur_w.execute("select pg_backend_pid()")
            winner_pid = cur_w.fetchone()[0]

            # Explicitly assume authenticated role with verified owner identity under RLS.
            cur_w.execute("set local role authenticated")
            cur_w.execute("select set_config('request.jwt.claim.sub', %s, true)", (user_a_id,))
            cur_w.execute(
                "insert into public.papers (id, owner_id, title) values (%s, %s, 'Winner')",
                (winner_paper_id, user_a_id),
            )
            cur_w.execute(
                "insert into public.paper_identifiers (owner_id, paper_id, identifier_type, original_value, normalized_value) "
                "values (%s, %s, 'doi', %s, %s)",
                (user_a_id, winner_paper_id, test_doi, test_doi),
            )

        racer_pid_lock = threading.Lock()
        racer_pid_holder: dict[str, int | None] = {"pid": None}

        def run_racer():
            with psycopg.connect(harness_dsn, autocommit=False) as conn_racer:
                with conn_racer.cursor() as cur_r:
                    cur_r.execute("select pg_backend_pid()")
                    racer_pid = cur_r.fetchone()[0]
                    with racer_pid_lock:
                        racer_pid_holder["pid"] = racer_pid
                    cur_r.execute("set local role authenticated")
                    cur_r.execute("select set_config('request.jwt.claim.sub', %s, true)", (user_a_id,))
                    cur_r.execute(
                        "select public.resolve_or_create_paper(%s::jsonb, %s::jsonb)",
                        (
                            f'[{{"identifier_type":"doi","original_value":"{test_doi}","normalized_value":"{test_doi}"}}]',
                            '{"title":"Racer"}',
                        ),
                    )
                    res = cur_r.fetchone()[0]
                conn_racer.commit()
                return res

        def racer_is_blocked_on_winner() -> bool:
            with racer_pid_lock:
                racer_pid = racer_pid_holder["pid"]
            if racer_pid is None:
                return False
            with psycopg.connect(harness_dsn, autocommit=False) as conn_obs:
                with conn_obs.cursor() as cur_obs:
                    cur_obs.execute("set local role pg_read_all_stats")
                    cur_obs.execute(
                        "select state = 'active' and wait_event_type = 'Lock' "
                        "and %s = any(pg_blocking_pids(pid)) "
                        "from pg_stat_activity where pid = %s",
                        (winner_pid, racer_pid),
                    )
                    row = cur_obs.fetchone()
                conn_obs.commit()
                return bool(row and row[0])

        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(run_racer)
                _wait_until_racer_blocked(racer_is_blocked_on_winner, timeout_seconds=5.0)
                conn_winner.commit()
                rpc_result = future.result(timeout=10)

            assert rpc_result["paper_id"] == winner_paper_id
            assert rpc_result["created"] is False

            with conn_winner.cursor() as cur_chk:
                cur_chk.execute("set local role authenticated")
                cur_chk.execute("select set_config('request.jwt.claim.sub', %s, true)", (user_a_id,))
                cur_chk.execute(
                    "select count(*) from public.papers where owner_id = %s and title in ('Winner', 'Racer')",
                    (user_a_id,),
                )
                assert cur_chk.fetchone()[0] == 1
            conn_winner.commit()
        finally:
            try:
                conn_winner.rollback()
            except Exception:
                pass
            with conn_winner.cursor() as cur_del:
                cur_del.execute("set local role authenticated")
                cur_del.execute("select set_config('request.jwt.claim.sub', %s, true)", (user_a_id,))
                cur_del.execute(
                    "delete from public.papers where id = %s and owner_id = %s",
                    (winner_paper_id, user_a_id),
                )
                assert cur_del.rowcount == 1
            conn_winner.commit()


def test_harness_dsn_validation_and_role_safety_checks(monkeypatch):
    monkeypatch.setenv("TEST_SUPABASE_URL", "https://eeipjpnxbqjbgmqlxpxp.supabase.co")
    monkeypatch.setenv("TEST_SUPABASE_PUBLISHABLE_KEY", "sb_pub")
    monkeypatch.setenv("TEST_SUPABASE_USER_A_JWT", "jwt-a")
    monkeypatch.setenv("TEST_SUPABASE_USER_B_JWT", "jwt-b")
    for var in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"):
        monkeypatch.delenv(var, raising=False)

    # Never falls back to TEST_POSTGRES_DSN
    monkeypatch.delenv("TEST_POSTGRES_HARNESS_DSN", raising=False)
    monkeypatch.setenv("TEST_POSTGRES_DSN", "postgresql://runtime.eeipjpnxbqjbgmqlxpxp:pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres")
    with pytest.raises(AssertionError, match="TEST_POSTGRES_HARNESS_DSN must be configured"):
        _require_live_postgres_env()

    # Valid staging pooler DSN and direct DSN pass
    valid_pooler = "postgresql://rg_staging_harness.eeipjpnxbqjbgmqlxpxp:pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"
    monkeypatch.setenv("TEST_POSTGRES_HARNESS_DSN", valid_pooler)
    assert _require_live_postgres_env()[-1] == valid_pooler

    # Rejects production project
    with pytest.raises(AssertionError, match="production project"):
        _validate_staging_harness_dsn(
            "postgresql://u.uhwsbovuzmwvbgrynfiy:pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"
        )

    # Rejects wrong non-staging project
    with pytest.raises(AssertionError, match="approved staging project"):
        _validate_staging_harness_dsn(
            "postgresql://u.otherprojref00000:pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"
        )

    # Rejects libpq redirection in DSN params
    with pytest.raises(AssertionError, match="hostaddr"):
        _validate_staging_harness_dsn(valid_pooler + "?hostaddr=127.0.0.1")

    # Rejects libpq redirection env vars
    monkeypatch.setenv("PGHOSTADDR", "127.0.0.1")
    with pytest.raises(AssertionError, match="PGHOSTADDR"):
        _validate_staging_harness_dsn(valid_pooler)
    monkeypatch.delenv("PGHOSTADDR", raising=False)

    # Role safety verifier rejects superuser, BYPASSRLS, and missing memberships
    class _FakeCur:
        def __init__(self, row):
            self._row = row

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def execute(self, *_a, **_k):
            return None

        def fetchone(self):
            return self._row

    class _FakeConn:
        def __init__(self, row):
            self._row = row

        def cursor(self):
            return _FakeCur(self._row)

    _verify_harness_role_safety(_FakeConn((False, False, False, True, True)))
    with pytest.raises(AssertionError, match="superuser"):
        _verify_harness_role_safety(_FakeConn((True, False, False, True, True)))
    with pytest.raises(AssertionError, match="NOBYPASSRLS"):
        _verify_harness_role_safety(_FakeConn((False, True, False, True, True)))
    with pytest.raises(AssertionError, match="NOINHERIT"):
        _verify_harness_role_safety(_FakeConn((False, False, True, True, True)))
    with pytest.raises(AssertionError, match="authenticated"):
        _verify_harness_role_safety(_FakeConn((False, False, False, False, True)))
    with pytest.raises(AssertionError, match="pg_read_all_stats"):
        _verify_harness_role_safety(_FakeConn((False, False, False, True, False)))


def test_integration_helpers_validate_cleanup_identity_sync_and_strict_mode(monkeypatch):
    # 1. Cleanup verifies HTTP status loudly instead of silently ignoring failures
    class FakeDeleteResp:
        def __init__(self, status_code: int):
            self.status_code = status_code

    monkeypatch.setattr(requests, "delete", lambda *_args, **_kwargs: FakeDeleteResp(204))
    _live_cleanup_papers(PROJECT_URL, "sb_pub", "jwt", {USER_A})

    monkeypatch.setattr(requests, "delete", lambda *_args, **_kwargs: FakeDeleteResp(403))
    with pytest.raises(AssertionError, match="HTTP 403"):
        _live_cleanup_papers(PROJECT_URL, "sb_pub", "jwt", {USER_A})

    # 2. Test-user verifier fetches real UUID from /auth/v1/user without exposing tokens
    class FakeAuthResp:
        def __init__(self, status_code: int, body: dict):
            self.status_code = status_code
            self._body = body

        def json(self):
            return self._body

    monkeypatch.setattr(
        requests,
        "get",
        lambda *_args, **_kwargs: FakeAuthResp(200, {"id": USER_A.upper(), "is_anonymous": False}),
    )
    assert _verify_test_user_identity(PROJECT_URL, "sb_pub", "secret-jwt-value", "USER_A") == USER_A

    monkeypatch.setattr(requests, "get", lambda *_args, **_kwargs: FakeAuthResp(401, {}))
    with pytest.raises(AssertionError) as auth_exc:
        _verify_test_user_identity(PROJECT_URL, "sb_pub", "secret-jwt-value", "USER_A")
    assert "secret-jwt-value" not in str(auth_exc.value)

    monkeypatch.setattr(
        requests,
        "get",
        lambda *_args, **_kwargs: FakeAuthResp(200, {"id": USER_A, "is_anonymous": True}),
    )
    with pytest.raises(AssertionError, match="non-anonymous"):
        _verify_test_user_identity(PROJECT_URL, "sb_pub", "secret-jwt-value", "USER_A")

    # 3. Deterministic lock wait helper succeeds once condition turns true and fails on timeout
    attempts = 0

    def becomes_blocked() -> bool:
        nonlocal attempts
        attempts += 1
        return attempts >= 3

    _wait_until_racer_blocked(becomes_blocked, timeout_seconds=1.0, poll_interval=0.001)
    assert attempts == 3

    with pytest.raises(TimeoutError):
        _wait_until_racer_blocked(lambda: False, timeout_seconds=0.02, poll_interval=0.005)

    # 4. Missing psycopg fails loudly when invoked under TEST_POSTGRES_DSN
    monkeypatch.setattr(importlib, "import_module", lambda _name: (_ for _ in ()).throw(ImportError("no psycopg")))
    with pytest.raises(RuntimeError, match="psycopg must be installed"):
        _import_psycopg_for_dsn_test()

    # 5. Strict live acceptance mode cannot mistake missing credentials for passing tests
    for var in (
        "TEST_SUPABASE_URL",
        "TEST_SUPABASE_PUBLISHABLE_KEY",
        "TEST_SUPABASE_USER_A_JWT",
        "TEST_SUPABASE_USER_B_JWT",
        "TEST_POSTGRES_DSN",
    ):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(AssertionError, match="REQUIRE_LIVE_IDENTITY_TESTS=1"):
        _require_live_supabase_env()


def test_get_owned_paper_reads_owner_scoped_records_and_never_mutates_or_leaks(monkeypatch):
    store = _configure_env(monkeypatch)
    caller_a = AuthenticatedCaller(user_id=USER_A, access_token=TOKEN_A)
    caller_b = AuthenticatedCaller(user_id=USER_B, access_token=TOKEN_B)

    created = resolve_or_create_paper(
        access_token=TOKEN_A,
        identifiers=[normalize_doi("10.1234/owned-read")],
        paper=PaperMetadataInput(
            title="Owned Paper",
            abstract="Synthetic abstract",
            publication_year=2025,
            venue="NeurIPS",
            source_provider="openalex",
            source_url="https://openalex.org/W1",
            open_access=True,
            access_type="metadata_only",
            metadata={"arxiv_versions": ["1706.03762v7"]},
        ),
    )
    post_count_before = sum(1 for r in store.requests_seen if r["method"] == "POST")

    found = get_owned_paper(caller_a, created.paper_id)
    assert isinstance(found, StoredPaperRecord)
    assert found.paper_id == created.paper_id
    assert str(found.owner_id) == USER_A
    assert found.title == "Owned Paper"
    assert found.publication_year == 2025
    assert found.metadata == {"arxiv_versions": ["1706.03762v7"]}

    # Absent UUID and foreign-owned UUID both return None without revealing existence.
    assert get_owned_paper(caller_a, uuid.uuid4()) is None
    assert get_owned_paper(caller_b, created.paper_id) is None

    # Even if an upstream response leaks a cross-user row, defense-in-depth hides it.
    store.inject_foreign_leak = True
    assert get_owned_paper(caller_b, created.paper_id) is None
    store.inject_foreign_leak = False

    # Verify read-only GET headers/params and zero POST/RPC calls.
    get_reqs = [r for r in store.requests_seen if r["method"] == "GET"]
    assert len(get_reqs) == 4
    assert sum(1 for r in store.requests_seen if r["method"] == "POST") == post_count_before
    first_get = get_reqs[0]
    assert first_get["url"] == f"{PROJECT_URL}/rest/v1/papers"
    assert first_get["headers"]["Authorization"] == f"Bearer {TOKEN_A}"
    assert first_get["headers"]["apikey"] == "sb_publishable_fixture"
    assert first_get["params"]["owner_id"] == f"eq.{USER_A}"
    assert first_get["params"]["id"] == f"eq.{created.paper_id}"

    # Invalid UUID fails locally without issuing an HTTP request.
    reqs_before = len(store.requests_seen)
    with pytest.raises(IdentityValidationError):
        get_owned_paper(caller_a, "not-a-uuid")
    assert len(store.requests_seen) == reqs_before


def test_lookup_paper_ids_by_identifiers_resolves_aliases_conflicts_and_empty_inputs(monkeypatch):
    store = _configure_env(monkeypatch)
    caller_a = AuthenticatedCaller(user_id=USER_A, access_token=TOKEN_A)
    caller_b = AuthenticatedCaller(user_id=USER_B, access_token=TOKEN_B)

    # Empty identifiers must short-circuit with zero HTTP requests.
    assert lookup_paper_ids_by_identifiers(caller_a, []) is None
    assert store.requests_seen == []

    # Comma + parentheses in DOI verify PostgREST filter quoting.
    doi = normalize_doi("10.1002/(SICI)1097-0258(1998)17:1,2")
    openalex = normalize_openalex("https://openalex.org/W2626778328")
    arxiv = normalize_arxiv("arXiv:1706.03762v7")
    pmid = normalize_pmid("31452104")
    pmcid = normalize_pmcid("PMC6712345")

    paper_1 = resolve_or_create_paper(
        access_token=TOKEN_A,
        identifiers=[doi, openalex, arxiv, pmid, pmcid],
        paper=PaperMetadataInput(title="Paper One", source_provider="openalex"),
    )
    paper_2 = resolve_or_create_paper(
        access_token=TOKEN_A,
        identifiers=[normalize_doi("10.9999/other-paper")],
        paper=PaperMetadataInput(title="Paper Two", source_provider="openalex"),
    )
    post_count_before = sum(1 for r in store.requests_seen if r["method"] == "POST")

    # Individual lookup by DOI, OpenAlex ID, or arXiv ID returns paper_1.paper_id.
    res_doi = lookup_paper_ids_by_identifiers(caller_a, [doi])
    res_oa = lookup_paper_ids_by_identifiers(caller_a, [normalize_openalex("w2626778328")])
    res_arxiv = lookup_paper_ids_by_identifiers(caller_a, [normalize_arxiv("1706.03762")])
    assert isinstance(res_doi, PaperLookupResult)
    assert res_doi.paper_id == paper_1.paper_id
    assert res_oa is not None and res_oa.paper_id == paper_1.paper_id
    assert res_arxiv is not None and res_arxiv.paper_id == paper_1.paper_id

    # Duplicate/multiple aliases resolving to the same paper collapse deterministically.
    res_multi = lookup_paper_ids_by_identifiers(
        caller_a,
        [doi, normalize_doi(f"https://doi.org/{doi.normalized_value}"), arxiv, openalex, pmid, pmcid],
    )
    assert res_multi is not None
    assert res_multi.paper_id == paper_1.paper_id
    assert len(res_multi.identifiers) == 5

    # Foreign user and unowned aliases return None without creating any rows.
    assert lookup_paper_ids_by_identifiers(caller_b, [doi, openalex]) is None
    assert lookup_paper_ids_by_identifiers(caller_a, [normalize_doi("10.9999/missing")]) is None
    assert len(store.papers) == 2
    assert sum(1 for r in store.requests_seen if r["method"] == "POST") == post_count_before

    # Conflicting aliases pointing to two different owned papers raise AliasConflictError.
    with pytest.raises(AliasConflictError) as exc_info:
        lookup_paper_ids_by_identifiers(caller_a, [doi, normalize_doi("10.9999/other-paper")])
    assert set(exc_info.value.conflicting_paper_ids) == {str(paper_1.paper_id), str(paper_2.paper_id)}

    # Tampered normalized_value is rejected locally before HTTP.
    reqs_before = len(store.requests_seen)
    forged = NormalizedIdentifier("doi", "10.1234/real", "10.9999/forged")
    with pytest.raises(IdentityValidationError):
        lookup_paper_ids_by_identifiers(caller_a, [forged])
    assert len(store.requests_seen) == reqs_before


def test_read_helpers_map_auth_404_timeout_5xx_and_malformed_responses_safely(monkeypatch):
    store = _configure_env(monkeypatch)
    caller = AuthenticatedCaller(user_id=USER_A, access_token=TOKEN_A)
    doi = normalize_doi("10.1234/error-cases")

    # 401 / 403 -> IdentityAuthenticationError without leaking token
    for status_code in (401, 403):
        store.inject_get_failure = (status_code, {"message": "unauthorized"})
        for fn in (
            lambda: get_owned_paper(caller, USER_A),
            lambda: lookup_paper_ids_by_identifiers(caller, [doi]),
        ):
            with pytest.raises(IdentityAuthenticationError) as exc:
                fn()
            assert TOKEN_A not in str(exc.value)

    # PGRST116 returns None, whereas non-row 404 endpoint error raises PaperIdentityError
    store.inject_get_failure = (404, {"code": "PGRST116", "message": "not found"})
    assert get_owned_paper(caller, USER_A) is None
    assert lookup_paper_ids_by_identifiers(caller, [doi]) is None

    store.inject_get_failure = (404, {"message": "relation missing"})
    with pytest.raises(PaperIdentityError):
        get_owned_paper(caller, USER_A)

    # 5xx / 429 -> IdentityServiceUnavailable
    for status_code in (429, 503):
        store.inject_get_failure = (status_code, {"message": "unavailable"})
        with pytest.raises(IdentityServiceUnavailable):
            lookup_paper_ids_by_identifiers(caller, [doi])

    # Malformed JSON or non-list payload -> PaperIdentityError
    store.inject_get_failure = (200, ValueError("bad json"))
    with pytest.raises(PaperIdentityError):
        get_owned_paper(caller, USER_A)

    store.inject_get_failure = (200, {"unexpected": "object"})
    with pytest.raises(PaperIdentityError):
        lookup_paper_ids_by_identifiers(caller, [doi])

    # Network timeout -> IdentityServiceUnavailable
    def raise_timeout(*_args, **_kwargs):
        raise requests.ConnectTimeout("timed out")

    monkeypatch.setattr(paper_identity.requests, "get", raise_timeout)
    with pytest.raises(IdentityServiceUnavailable):
        get_owned_paper(caller, USER_A)
    with pytest.raises(IdentityServiceUnavailable):
        lookup_paper_ids_by_identifiers(caller, [doi])


def test_resolve_or_create_paper_preserves_caller_primary_order_over_duplicates(monkeypatch):
    store = _configure_env(monkeypatch)
    arxiv = normalize_arxiv("arXiv:1706.03762v7")
    doi = normalize_doi("10.48550/arXiv.1706.03762")
    openalex = normalize_openalex("https://openalex.org/W2626778328")
    arxiv_dup = normalize_arxiv("1706.03762v5")

    res = resolve_or_create_paper(
        access_token=TOKEN_A,
        identifiers=[arxiv, doi, openalex, arxiv_dup],
        paper=PaperMetadataInput(title="Attention Is All You Need", source_provider="openalex"),
    )
    assert res.created is True
    sent = store.requests_seen[0]["json"]["p_identifiers"]
    assert [(row["identifier_type"], row["normalized_value"], row["is_primary"]) for row in sent] == [
        ("arxiv", "1706.03762", True),
        ("doi", "10.48550/arxiv.1706.03762", False),
        ("openalex", "W2626778328", False),
    ]
    assert sum(1 for row in sent if row["is_primary"]) == 1


@pytest.mark.parametrize(
    "malformed_row",
    [
        {"owner_id": USER_A, "paper_id": USER_A, "identifier_type": ["doi"], "normalized_value": "10.1234/abc"},
        {"owner_id": USER_A, "paper_id": USER_A, "identifier_type": "doi", "normalized_value": {"nested": "value"}},
        {"owner_id": USER_A, "paper_id": USER_A, "normalized_value": "10.1234/abc"},
        {"owner_id": USER_A, "paper_id": USER_A, "identifier_type": "doi"},
        {"owner_id": USER_A, "paper_id": USER_A, "identifier_type": "doi", "normalized_value": "   "},
        {"owner_id": USER_A, "paper_id": USER_A, "identifier_type": "unsupported_type", "normalized_value": "10.1234/abc"},
    ],
)
def test_lookup_paper_ids_rejects_malformed_postgrest_identifier_rows(monkeypatch, malformed_row):
    store = _configure_env(monkeypatch)
    caller = AuthenticatedCaller(user_id=USER_A, access_token=TOKEN_A)
    doi = normalize_doi("10.1234/abc")

    store.inject_get_failure = (200, [malformed_row])
    with pytest.raises(PaperIdentityError) as exc_info:
        lookup_paper_ids_by_identifiers(caller, [doi])
    assert type(exc_info.value) is PaperIdentityError


def test_lookup_paper_ids_accepts_valid_multi_alias_rows_after_type_validation(monkeypatch):
    store = _configure_env(monkeypatch)
    caller = AuthenticatedCaller(user_id=USER_A, access_token=TOKEN_A)
    doi = normalize_doi("10.1234/multi-valid")
    openalex = normalize_openalex("W2626778328")
    arxiv = normalize_arxiv("1706.03762v7")

    created = resolve_or_create_paper(
        access_token=TOKEN_A,
        identifiers=[arxiv, doi, openalex],
        paper=PaperMetadataInput(title="Multi Alias Valid Paper", source_provider="openalex"),
    )
    post_count = sum(1 for req in store.requests_seen if req["method"] == "POST")

    result = lookup_paper_ids_by_identifiers(caller, [arxiv, doi, openalex])
    assert result is not None
    assert result.paper_id == created.paper_id
    assert result.matched_identifiers == (arxiv, doi, openalex)
    assert sum(1 for req in store.requests_seen if req["method"] == "POST") == post_count


def test_get_identifiers_for_paper_ordered_owner_scoped_and_validated(monkeypatch):
    store = _configure_env(monkeypatch)
    caller_a = AuthenticatedCaller(user_id=USER_A, access_token=TOKEN_A)
    caller_b = AuthenticatedCaller(user_id=USER_B, access_token=TOKEN_B)

    arxiv = normalize_arxiv("1706.03762v7")
    doi = normalize_doi("10.48550/arXiv.1706.03762")
    openalex = normalize_openalex("W2626778328")

    created = resolve_or_create_paper(
        access_token=TOKEN_A,
        identifiers=[arxiv, doi, openalex],
        paper=PaperMetadataInput(title="Ordered Aliases Paper", source_provider="arxiv"),
    )
    post_count = sum(1 for req in store.requests_seen if req["method"] == "POST")

    # Primary alias comes first, followed by remaining aliases ordered deterministically, read-only.
    fetched_a = get_identifiers_for_paper(caller_a, created.paper_id)
    assert fetched_a == (arxiv, doi, openalex)
    assert sum(1 for req in store.requests_seen if req["method"] == "POST") == post_count

    # Different owner cannot see aliases for user A's paper UUID.
    assert get_identifiers_for_paper(caller_b, created.paper_id) == ()

    # Invalid paper UUID fails fast cleanly before any network request.
    with pytest.raises(IdentityValidationError):
        get_identifiers_for_paper(caller_a, "not-a-uuid")

    # Fail closed on foreign row leaks (dropped) and corrupted rows (PaperIdentityError).
    store.inject_foreign_leak = True
    assert get_identifiers_for_paper(caller_b, created.paper_id) == ()
    store.inject_foreign_leak = False

    store.inject_get_failure = (
        200,
        [
            {
                "paper_id": str(created.paper_id),
                "owner_id": USER_A,
                "identifier_type": "doi",
                "original_value": "10.48550/arXiv.1706.03762",
                "normalized_value": "corrupted-value",
            }
        ],
    )
    with pytest.raises(PaperIdentityError):
        get_identifiers_for_paper(caller_a, created.paper_id)

    store.inject_get_failure = (
        200,
        [
            {
                "paper_id": str(uuid.uuid4()),
                "owner_id": USER_A,
                "identifier_type": "doi",
                "original_value": "10.48550/arXiv.1706.03762",
                "normalized_value": "10.48550/arxiv.1706.03762",
            }
        ],
    )
    with pytest.raises(PaperIdentityError):
        get_identifiers_for_paper(caller_a, created.paper_id)


def test_map_provider_metadata_to_input_allowlist_and_normalization():
    raw_meta = {
        "id": "https://openalex.org/W2626778328",
        "title": "  Attention Is All You Need  ",
        "authors": [{"name": "Ashish Vaswani", "id": "https://openalex.org/A1"}, "Noam Shazeer", {"name": "   "}],
        "abstract": "  Landmark transformer architecture.  ",
        "year": 2017,
        "doi": "10.48550/arXiv.1706.03762",
        "venue": " NeurIPS ",
        "source": "OpenAlex",
        "source_url": "https://openalex.org/W2626778328",
        "pdf_url": "https://arxiv.org/pdf/1706.03762v7.pdf",
        "open_access": True,
        "topics": ["Deep Learning", "   ", "NLP"],
        "ids": {"openalex": "https://openalex.org/W2626778328", "empty": "   "},
        "extra_unlisted_field": "should-never-enter-metadata",
        "bearer_token": "never-allowlisted",
    }
    mapped = map_provider_metadata_to_input(raw_meta)
    assert mapped.title == "Attention Is All You Need"
    assert mapped.abstract == "Landmark transformer architecture."
    assert mapped.publication_year == 2017
    assert mapped.venue == "NeurIPS"
    assert mapped.source_provider == "openalex"
    assert mapped.access_type == "open_access_pdf"
    assert mapped.open_access is True
    assert set(mapped.metadata.keys()) == {"authors", "topics", "doi", "ids", "external_id"}
    assert mapped.metadata["authors"] == [
        {"name": "Ashish Vaswani", "id": "https://openalex.org/A1"},
        {"name": "Noam Shazeer", "id": None},
    ]
    assert mapped.metadata["topics"] == ["Deep Learning", "NLP"]
    assert mapped.metadata["ids"] == {"openalex": "https://openalex.org/W2626778328"}
    assert mapped.metadata["external_id"] == "https://openalex.org/W2626778328"

    # Unknown provider & invalid years normalize safely; abstract-only vs metadata-only access types hold.
    abstract_only = map_provider_metadata_to_input(
        {"id": "x1", "title": "Abs", "abstract": "Only abstract.", "year": True, "source": "CustomDB"}
    )
    assert abstract_only.source_provider == "other"
    assert abstract_only.publication_year is None
    assert abstract_only.access_type == "abstract_only"

    metadata_only = map_provider_metadata_to_input(
        {"title": "", "publication_year": 999, "source": "arXiv"}
    )
    assert metadata_only.title == "Untitled paper"
    assert metadata_only.source_provider == "arxiv"
    assert metadata_only.publication_year is None
    assert metadata_only.access_type == "metadata_only"


def test_stored_paper_to_metadata_dict_preserves_fields_and_override():
    paper_id = uuid.UUID("12121212-1212-4121-8121-121212121212")
    owner_id = uuid.UUID(USER_A)
    doi = normalize_doi("10.48550/arXiv.1706.03762")
    arxiv = normalize_arxiv("arXiv:1706.03762v7")

    stored = StoredPaperRecord(
        paper_id=paper_id,
        owner_id=owner_id,
        title="Stored Paper Title",
        abstract="Stored summary.",
        publication_year=2024,
        venue="ICLR",
        source_provider="arxiv",
        source_url="https://arxiv.org/abs/1706.03762v7",
        pdf_url="https://arxiv.org/pdf/1706.03762v7.pdf",
        open_access=True,
        access_type="open_access_pdf",
        metadata={
            "authors": [{"name": "Ada Lovelace", "id": None}],
            "topics": ["Reasoning"],
            "ids": {"arxiv": "arXiv:1706.03762v7"},
            "external_id": "arxiv:1706.03762v7",
        },
    )

    reconstructed = stored_paper_to_metadata_dict(stored, (doi, arxiv))
    assert reconstructed["id"] == "arxiv:1706.03762v7"
    assert reconstructed["external_id"] == "arxiv:1706.03762v7"
    assert reconstructed["internal_paper_id"] == str(paper_id)
    assert reconstructed["title"] == "Stored Paper Title"
    assert reconstructed["source"] == "arXiv"
    assert reconstructed["doi"] == "10.48550/arXiv.1706.03762"
    assert reconstructed["ids"] == {
        "arxiv": "arXiv:1706.03762v7",
        "doi": "10.48550/arXiv.1706.03762",
    }
    assert len(reconstructed["identifiers"]) == 2
    assert reconstructed["identifiers"][0]["is_primary"] is True
    assert reconstructed["identifiers"][0]["identifier_type"] == "doi"

    overridden = stored_paper_to_metadata_dict(stored, (doi,), external_id_override="https://doi.org/10.48550/arXiv.1706.03762")
    assert overridden["id"] == "https://doi.org/10.48550/arXiv.1706.03762"
    assert overridden["external_id"] == "https://doi.org/10.48550/arXiv.1706.03762"
    assert overridden["internal_paper_id"] == str(paper_id)


def test_stored_paper_to_metadata_dict_external_id_aliases_and_no_uuid_fallback():
    from backend.identifiers import normalize_isbn, normalize_other

    paper_id = uuid.UUID("34343434-3434-4343-8343-343434343434")
    owner_id = uuid.UUID(USER_A)

    def _stored(*, metadata=None, source_url=None, source_provider="other"):
        return StoredPaperRecord(
            paper_id=paper_id,
            owner_id=owner_id,
            title="Alias Paper",
            source_provider=source_provider,
            source_url=source_url,
            metadata=metadata or {},
        )

    pmid_only = stored_paper_to_metadata_dict(_stored(), (normalize_pmid("31452104"),))
    assert pmid_only["id"] == "pmid:31452104"
    assert pmid_only["external_id"] == "pmid:31452104"
    assert pmid_only["internal_paper_id"] == str(paper_id)

    pmcid_only = stored_paper_to_metadata_dict(_stored(), (normalize_pmcid("PMC6712345"),))
    assert pmcid_only["id"] == "pmcid:PMC6712345"

    isbn_only = stored_paper_to_metadata_dict(_stored(), (normalize_isbn("978-0-306-40615-7"),))
    assert isbn_only["id"] == "isbn:9780306406157"

    other_only = stored_paper_to_metadata_dict(_stored(), (normalize_other("custom:slug-42"),))
    assert other_only["id"] == "custom:slug-42"

    # Deterministic alias precedence when metadata.external_id is absent.
    multi = stored_paper_to_metadata_dict(
        _stored(),
        (
            normalize_pmid("31452104"),
            normalize_arxiv("1706.03762v7"),
            normalize_openalex("W2626778328"),
        ),
    )
    assert multi["id"] == "https://openalex.org/W2626778328"

    # Poisoned UUID strings in external_id or source_url are ignored in favor of valid aliases,
    # and if no external identifier exists at all, conversion fails explicitly rather than emitting UUID.
    poisoned_with_alias = stored_paper_to_metadata_dict(
        _stored(metadata={"external_id": str(paper_id)}, source_url=str(paper_id)),
        (normalize_pmid("31452104"),),
    )
    assert poisoned_with_alias["id"] == "pmid:31452104"

    with pytest.raises(IdentityValidationError):
        stored_paper_to_metadata_dict(_stored(), ())

    with pytest.raises(IdentityValidationError):
        stored_paper_to_metadata_dict(
            _stored(metadata={"external_id": str(paper_id)}, source_url=str(paper_id)),
            (normalize_other(str(paper_id)),),
        )

    with pytest.raises(IdentityValidationError):
        stored_paper_to_metadata_dict(_stored(), (normalize_pmid("31452104"),), external_id_override=str(paper_id))


def test_workspace_organizer_helpers_rls_isolation_and_crud(monkeypatch):
    """Verify cloud workspace organizer CRUD, idempotent default folders, safe folder delete, and user/workspace isolation."""
    monkeypatch.setenv("SUPABASE_URL", "https://demo-project.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")

    class _FakeResp:
        def __init__(self, status_code: int, data):
            self.status_code = status_code
            self._data = data
            self.text = str(data)
            self.headers = {}

        def json(self):
            return self._data

    store: dict[str, list[dict]] = {
        "workspaces": [],
        "papers": [
            {"id": str(uuid.UUID("aaaaaaaa-1111-4111-8111-111111111111")), "owner_id": USER_A, "title": "Paper A1"},
            {"id": str(uuid.UUID("bbbbbbbb-2222-4222-8222-222222222222")), "owner_id": USER_B, "title": "Paper B1"},
        ],
        "workspace_folders": [],
        "workspace_papers": [],
        "workspace_milestones": [],
        "workspace_chat_sessions": [],
        "workspace_chat_messages": [],
    }

    def _caller_from_headers(headers: dict) -> str:
        auth = headers.get("Authorization", "")
        token = auth.replace("Bearer ", "").strip()
        return USER_B if token == "token-b" else USER_A

    def _matches(row: dict, params: dict, owner_id: str) -> bool:
        if "owner_id" in row and row["owner_id"] != owner_id:
            return False
        for key, expr in (params or {}).items():
            if key in {"select", "order", "limit"}:
                continue
            val = str(expr)
            if val.startswith("eq."):
                expected = val[3:]
                if str(row.get(key)) != expected:
                    return False
            elif val == "is.null":
                if row.get(key) is not None:
                    return False
        return True

    def _filter_rows(table: str, params: dict, owner_id: str) -> list[dict]:
        rows = [dict(r) for r in store[table] if _matches(r, params, owner_id)]
        order = (params or {}).get("order")
        if order:
            field = order.split(".")[0]
            desc = ".desc" in order
            rows.sort(key=lambda r: (str(r.get(field) or "")), reverse=desc)
        return rows

    def _fake_get(url: str, headers=None, params=None, **_kwargs):
        table = url.rstrip("/").split("/")[-1]
        owner_id = _caller_from_headers(headers or {})
        return _FakeResp(200, _filter_rows(table, params or {}, owner_id))

    def _fake_post(url: str, headers=None, params=None, json=None, **_kwargs):
        table = url.rstrip("/").split("/")[-1]
        owner_id = _caller_from_headers(headers or {})
        now = "2026-12-06T00:00:00Z"
        if table == "workspace_folders":
            items = list(json) if isinstance(json, list) else [dict(json or {})]
            created_rows = []
            for raw_item in items:
                payload = dict(raw_item)
                payload["owner_id"] = owner_id
                dup = any(
                    existing["owner_id"] == owner_id
                    and existing["workspace_id"] == payload["workspace_id"]
                    and existing["name"].lower() == payload["name"].lower()
                    for existing in store["workspace_folders"]
                )
                if dup:
                    if "ignore-duplicates" in (headers or {}).get("Prefer", ""):
                        continue
                    return _FakeResp(409, {"message": "duplicate folder"})
                payload.setdefault("id", str(uuid.uuid4()))
                payload.setdefault("created_at", now)
                payload.setdefault("updated_at", now)
                store["workspace_folders"].append(payload)
                created_rows.append(dict(payload))
            return _FakeResp(201, created_rows)
        payload = dict(json or {})
        payload["owner_id"] = owner_id
        if table == "workspaces":
            payload.setdefault("id", str(uuid.uuid4()))
            payload.setdefault("created_at", now)
            payload.setdefault("updated_at", now)
            store["workspaces"].append(payload)
            return _FakeResp(201, [dict(payload)])
        if table == "workspace_papers":
            if payload.get("folder_id"):
                folder_match = [
                    f
                    for f in store["workspace_folders"]
                    if f["id"] == payload["folder_id"]
                    and f["workspace_id"] == payload["workspace_id"]
                    and f["owner_id"] == owner_id
                ]
                if not folder_match:
                    return _FakeResp(400, {"message": "cross-workspace folder violation"})
            prefer = (headers or {}).get("Prefer", "")
            for existing in store["workspace_papers"]:
                if (
                    existing["workspace_id"] == payload["workspace_id"]
                    and existing["paper_id"] == payload["paper_id"]
                ):
                    if "merge-duplicates" in prefer:
                        existing.update(payload)
                        existing["updated_at"] = now
                        return _FakeResp(200, [dict(existing)])
                    return _FakeResp(409, {"message": "duplicate workspace_paper"})
            payload.setdefault("added_at", now)
            payload.setdefault("updated_at", now)
            payload.setdefault("reading_status", "to_read")
            payload.setdefault("notes", "")
            store["workspace_papers"].append(payload)
            return _FakeResp(201, [dict(payload)])
        if table in {"workspace_milestones", "workspace_chat_sessions", "workspace_chat_messages"}:
            if table in {"workspace_milestones", "workspace_chat_sessions"}:
                ws_ok = [w for w in store["workspaces"] if w["id"] == payload["workspace_id"] and w["owner_id"] == owner_id]
                if not ws_ok:
                    return _FakeResp(403, {"message": "rls violation"})
            payload.setdefault("id", str(uuid.uuid4()))
            payload.setdefault("created_at", now)
            payload.setdefault("updated_at", now)
            store[table].append(payload)
            return _FakeResp(201, [dict(payload)])
        return _FakeResp(404, {"message": "unknown table"})

    def _fake_delete(url: str, headers=None, params=None, **_kwargs):
        table = url.rstrip("/").split("/")[-1]
        owner_id = _caller_from_headers(headers or {})
        to_delete = _filter_rows(table, params or {}, owner_id)
        del_ids = {r.get("id") for r in to_delete}
        if table == "workspace_folders":
            for wp in store["workspace_papers"]:
                if wp.get("folder_id") in del_ids and wp.get("owner_id") == owner_id:
                    wp["folder_id"] = None
        remaining = [r for r in store[table] if not _matches(r, params or {}, owner_id)]
        store[table] = remaining
        return _FakeResp(200, to_delete)

    def _fake_request(method: str, url: str, headers=None, params=None, json=None, **_kwargs):
        assert method == "PATCH"
        table = url.rstrip("/").split("/")[-1]
        owner_id = _caller_from_headers(headers or {})
        updated = []
        for row in store[table]:
            if _matches(row, params or {}, owner_id):
                if table == "workspace_papers" and json and json.get("folder_id"):
                    folder_ok = [
                        f
                        for f in store["workspace_folders"]
                        if f["id"] == json["folder_id"]
                        and f["workspace_id"] == row["workspace_id"]
                        and f["owner_id"] == owner_id
                    ]
                    if not folder_ok:
                        return _FakeResp(400, {"message": "cross-workspace folder mismatch"})
                if table == "workspace_folders" and json and "name" in json:
                    for other in store["workspace_folders"]:
                        if (
                            other["id"] != row["id"]
                            and other["owner_id"] == owner_id
                            and other["workspace_id"] == row["workspace_id"]
                            and other["name"].lower() == json["name"].lower()
                        ):
                            return _FakeResp(409, {"message": "duplicate folder rename"})
                row.update(json or {})
                row["updated_at"] = "2026-12-06T00:01:00Z"
                updated.append(dict(row))
        return _FakeResp(200, updated)

    monkeypatch.setattr(paper_identity.requests, "get", _fake_get)
    monkeypatch.setattr(paper_identity.requests, "post", _fake_post)
    monkeypatch.setattr(paper_identity.requests, "delete", _fake_delete)
    monkeypatch.setattr(paper_identity.requests, "request", _fake_request)

    caller_a = AuthenticatedCaller(user_id=USER_A, access_token="token-a")
    caller_b = AuthenticatedCaller(user_id=USER_B, access_token="token-b")
    paper_a1 = uuid.UUID("aaaaaaaa-1111-4111-8111-111111111111")

    ws_a1 = create_owned_workspace(caller_a, name="Workspace Alpha", notes="Alpha private note")
    ws_a2 = create_owned_workspace(caller_a, name="Workspace Beta", notes="Beta independent note")
    ws_b1 = create_owned_workspace(caller_b, name="User B Workspace", notes="B secret note")

    # Default folders seed once idempotently via ensure_default_workspace_folders
    defaults_1 = ensure_default_workspace_folders(caller_a, ws_a1.workspace_id)
    assert [f.name for f in defaults_1] == ["Core Literature", "Methods & Baselines", "Datasets & Evaluation"]
    # Even if a user deletes one default folder later, re-calling ensure does not re-seed it
    delete_workspace_folder(caller_a, ws_a1.workspace_id, defaults_1[2].folder_id)
    defaults_2 = ensure_default_workspace_folders(caller_a, ws_a1.workspace_id)
    assert len(defaults_2) == 2

    # Reserved & duplicate folder validation
    with pytest.raises(IdentityValidationError):
        create_workspace_folder(caller_a, ws_a1.workspace_id, name="All Papers")
    with pytest.raises(IdentityValidationError):
        create_workspace_folder(caller_a, ws_a1.workspace_id, name="unfiled")
    with pytest.raises(WorkspaceConflictError):
        create_workspace_folder(caller_a, ws_a1.workspace_id, name="core literature")

    custom = create_workspace_folder(caller_a, ws_a1.workspace_id, name="Transformers")
    # Add paper to custom folder, rename folder -> paper stays assigned by folder_id
    added_pid = add_paper_to_workspace(
        caller_a,
        workspace_id=ws_a1.workspace_id,
        paper_id=paper_a1,
        folder_id=custom.folder_id,
        reading_status="reading",
    )
    assert added_pid == str(paper_a1)
    bundle_before_rename = get_workspace_organizer_bundle(caller_a, ws_a1.workspace_id)
    assert bundle_before_rename["paper_states"][0].folder_id == custom.folder_id
    assert bundle_before_rename["paper_states"][0].reading_status == "reading"

    renamed = rename_workspace_folder(caller_a, ws_a1.workspace_id, custom.folder_id, name="LLM Architectures")
    assert renamed.name == "LLM Architectures"

    # Cross-workspace folder isolation: cannot assign ws_a1 folder to paper in ws_a2
    with pytest.raises(WorkspaceResourceNotFoundError):
        add_paper_to_workspace(
            caller_a,
            workspace_id=ws_a2.workspace_id,
            paper_id=paper_a1,
            folder_id=custom.folder_id,
        )

    # Safe delete moves paper to Unfiled (folder_id=None) without deleting paper link
    delete_workspace_folder(caller_a, ws_a1.workspace_id, custom.folder_id)
    bundle_after_del = get_workspace_organizer_bundle(caller_a, ws_a1.workspace_id)
    assert bundle_after_del["paper_states"][0].folder_id is None
    assert bundle_after_del["paper_states"][0].reading_status == "reading"

    # Reading status & paper notes update + workspace notes isolation
    updated_state = update_workspace_paper_state(
        caller_a,
        ws_a1.workspace_id,
        paper_a1,
        reading_status="completed",
        notes="Finished reading Section 4",
    )
    assert updated_state.reading_status == "completed"
    assert updated_state.notes == "Finished reading Section 4"

    update_owned_workspace(caller_a, ws_a1.workspace_id, notes="Updated Alpha note", pinned=True, color="emerald")
    assert [w for w in store["workspaces"] if w["id"] == str(ws_a2.workspace_id)][0]["notes"] == "Beta independent note"

    # Milestones & persistent chat history
    ms = create_workspace_milestone(caller_a, ws_a1.workspace_id, title="Draft lit review", description="Outline 5 themes", target_date="2026-12-20")
    ms_done = update_workspace_milestone(caller_a, ws_a1.workspace_id, ms.milestone_id, completed=True)
    assert ms_done.completed is True

    session = create_workspace_chat_session(caller_a, ws_a1.workspace_id, title="RAG Chat", scoped_paper_ids=[str(paper_a1)])
    msg_u = append_workspace_chat_message(caller_a, ws_a1.workspace_id, session.session_id, role="user", content="Compare methods")
    msg_a = append_workspace_chat_message(
        caller_a,
        ws_a1.workspace_id,
        session.session_id,
        role="assistant",
        content="Paper A1 uses hybrid retrieval.",
        citations=[{"paper_id": str(paper_a1), "snippet": "hybrid"}],
        related_concepts=["Hybrid RAG"],
        scoped_paper_ids=[str(paper_a1)],
    )
    assert msg_u.role == "user" and len(msg_a.citations) == 1 and msg_a.related_concepts == ["Hybrid RAG"]
    assert len(list_workspace_chat_messages(caller_a, ws_a1.workspace_id, session.session_id)) == 2

    # Cross-user isolation: User B cannot read/mutate User A's workspace resources, and A cannot touch B's
    for fn in (
        lambda: get_workspace_organizer_bundle(caller_b, ws_a1.workspace_id),
        lambda: list_workspace_folders(caller_b, ws_a1.workspace_id),
        lambda: create_workspace_milestone(caller_b, ws_a1.workspace_id, title="Hijack"),
        lambda: update_owned_workspace(caller_b, ws_a1.workspace_id, notes="Tamper"),
        lambda: list_workspace_chat_sessions(caller_b, ws_a1.workspace_id),
        lambda: list_workspace_chat_messages(caller_b, ws_a1.workspace_id, session.session_id),
        lambda: append_workspace_chat_message(caller_b, ws_a1.workspace_id, session.session_id, role="user", content="Hijack"),
        lambda: delete_owned_workspace(caller_b, ws_a1.workspace_id),
        lambda: get_workspace_organizer_bundle(caller_a, ws_b1.workspace_id),
    ):
        with pytest.raises((WorkspaceNotFoundError, WorkspaceResourceNotFoundError)):
            fn()

    # Cross-workspace isolation: ws_a2 sees none of ws_a1's milestones, folders, or chat sessions
    assert list_workspace_milestones(caller_a, ws_a2.workspace_id) == []
    assert list_workspace_chat_sessions(caller_a, ws_a2.workspace_id) == []
    rename_session = update_workspace_chat_session(caller_a, ws_a1.workspace_id, session.session_id, title="Renamed Chat")
    assert rename_session.title == "Renamed Chat"
    delete_workspace_milestone(caller_a, ws_a1.workspace_id, ms.milestone_id)
    delete_workspace_chat_session(caller_a, ws_a1.workspace_id, session.session_id)
    delete_owned_workspace(caller_a, ws_a2.workspace_id)
