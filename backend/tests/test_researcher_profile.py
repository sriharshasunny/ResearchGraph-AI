"""Unit tests for owner-scoped researcher profile database sync."""
from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from backend import main, paper_identity
from backend.auth import AuthenticatedCaller

USER_A = "00000000-0000-4000-8000-0000000000a1"
USER_B = "00000000-0000-4000-8000-0000000000b2"


def _caller(user_id: str = USER_A) -> AuthenticatedCaller:
    return AuthenticatedCaller(user_id=user_id, access_token=f"jwt-{user_id}")


def test_profile_get_defaults_without_fake_data_and_requires_auth(monkeypatch):
    client = TestClient(main.app)
    assert client.get("/api/profile").status_code == 401
    assert client.patch("/api/profile", json={"full_name": "Test"}).status_code == 401

    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: _caller(USER_A)
    monkeypatch.setattr(main, "get_researcher_profile", lambda _c: None)
    try:
        res = client.get("/api/profile")
        assert res.status_code == 200
        data = res.json()
        assert data["owner_id"] == USER_A
        assert data["persisted"] is False
        assert data["full_name"] == ""
        assert "Jane Doe" not in str(data)
        assert data["visibility"] == "private"
        assert data["research_fields"] == []
    finally:
        main.app.dependency_overrides.clear()


def test_profile_upsert_validates_normalizes_and_scopes_to_owner(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://exampleproj.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_pub123")

    captured: list[dict] = []

    def _fake_post(url, *, params=None, json=None, headers=None, timeout=None):
        captured.append({"url": url, "params": dict(params or {}), "json": dict(json or {}), "headers": dict(headers or {})})
        return SimpleNamespace(
            status_code=201,
            text="[{}]",
            json=lambda: [{**json, "created_at": "2027-01-02T00:00:00Z", "updated_at": "2027-01-02T00:00:00Z"}],
        )

    monkeypatch.setattr(paper_identity.requests, "post", _fake_post)

    saved = paper_identity.upsert_researcher_profile(
        _caller(USER_A),
        full_name="  Sriharsha Sunny  ",
        role_title="Research Engineer",
        affiliation="ResearchGraph Lab",
        bio="Graph RAG and scientific discovery.",
        orcid="https://orcid.org/0000-0002-1825-0097",
        scholar_url="scholar.google.com/citations?user=abc",
        visibility="public",
        research_fields=["Graph RAG", "graph rag", "Vision Transformers", "  "],
    )
    assert saved.owner_id.hex == USER_A.replace("-", "")
    assert saved.full_name == "Sriharsha Sunny"
    assert saved.orcid == "0000-0002-1825-0097"
    assert saved.scholar_url == "https://scholar.google.com/citations?user=abc"
    assert saved.research_fields == ("Graph RAG", "Vision Transformers")
    assert saved.visibility == "public"

    req = captured[0]
    assert req["headers"]["Authorization"] == f"Bearer jwt-{USER_A}"
    assert req["params"]["on_conflict"] == "owner_id"
    assert "resolution=merge-duplicates" in req["headers"]["Prefer"]
    assert req["json"]["owner_id"] == USER_A


def test_profile_rejects_invalid_orcid_and_unsafe_urls(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://exampleproj.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_pub123")

    with pytest.raises(paper_identity.IdentityValidationError, match="ORCID"):
        paper_identity.upsert_researcher_profile(_caller(USER_A), full_name="A", orcid="not-an-orcid")

    for bad_url in ("javascript:alert(1)", "http://scholar.google.com/x", "https://user:pass@scholar.google.com/x"):
        with pytest.raises(paper_identity.IdentityValidationError, match="https://"):
            paper_identity.upsert_researcher_profile(_caller(USER_A), full_name="A", scholar_url=bad_url)


def test_profile_get_filters_strictly_by_caller_owner(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://exampleproj.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_pub123")

    seen: list[dict] = []

    def _fake_get(url, *, params=None, headers=None, timeout=None):
        seen.append({"params": dict(params or {}), "auth": (headers or {}).get("Authorization")})
        return SimpleNamespace(status_code=200, text="[]", json=lambda: [])

    monkeypatch.setattr(paper_identity.requests, "get", _fake_get)
    assert paper_identity.get_researcher_profile(_caller(USER_B)) is None
    assert seen[0]["params"]["owner_id"] == f"eq.{USER_B}"
    assert seen[0]["auth"] == f"Bearer jwt-{USER_B}"
