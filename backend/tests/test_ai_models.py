"""Focused unit tests for owner-scoped AI model settings endpoints."""
from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from backend import ai_models, main
from backend.auth import AuthenticatedCaller

USER_A = "00000000-0000-4000-8000-0000000000a1"


def _caller(user_id: str = USER_A) -> AuthenticatedCaller:
    return AuthenticatedCaller(user_id=user_id, access_token=f"jwt-{user_id}")


def test_ai_settings_endpoints_require_auth() -> None:
    client = TestClient(main.app)
    assert client.get("/api/ai/settings").status_code == 401
    assert client.patch("/api/ai/settings", json={"model": None, "fallback": True}).status_code == 401
    assert client.get("/api/ai/health").status_code == 401


def test_ai_settings_patch_validates_models_and_persists_owner_preference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_TEXT_MODELS", "gemini-2.5-flash,gemini-2.5-pro")
    monkeypatch.setenv("SUPABASE_URL", "https://exampleproj.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_pub123")

    calls: list[dict] = []

    def fake_request(method, url, *, headers=None, json=None, timeout=None, allow_redirects=None):
        calls.append({"method": method, "url": url, "json": json, "auth": (headers or {}).get("Authorization")})
        meta = (json or {}).get("data") or {"researchgraph_ai": {"model": "unknown-old-model", "fallback": False}}
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {"id": USER_A, "user_metadata": meta},
            close=lambda: None,
        )

    monkeypatch.setattr(ai_models.requests, "request", fake_request)
    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: _caller(USER_A)
    client = TestClient(main.app)
    try:
        # Unknown model rejected with 422
        bad = client.patch("/api/ai/settings", json={"model": "unconfigured-model", "fallback": True})
        assert bad.status_code == 422

        # GET revalidates stale metadata back to Auto (None)
        got = client.get("/api/ai/settings")
        assert got.status_code == 200
        assert got.headers["cache-control"] == "private, no-store"
        assert got.json()["models"] == ["gemini-2.5-flash", "gemini-2.5-pro"]
        assert got.json()["preference"] == {"model": None, "fallback": False}

        # PATCH persists configured model and uses CORS-allowed PATCH method
        saved = client.patch("/api/ai/settings", json={"model": "gemini-2.5-pro", "fallback": True})
        assert saved.status_code == 200
        assert saved.json()["preference"] == {"model": "gemini-2.5-pro", "fallback": True}
        assert calls[-1]["auth"] == f"Bearer jwt-{USER_A}"
    finally:
        main.app.dependency_overrides.clear()


def test_ai_settings_uses_cors_allowed_patch_method() -> None:
    main_py = (main.__file__)
    with open(main_py, encoding="utf-8") as fh:
        content = fh.read()
    assert 'allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"]' in content
    assert '@app.patch("/api/ai/settings")' in content
    assert '@app.put("/api/ai/settings")' not in content
