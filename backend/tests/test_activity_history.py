"""Comprehensive tests for research activity tracking, modern auth keys, summary, backfill, and isolation."""
from __future__ import annotations

import base64
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import pytest

from backend import main, paper_identity, pipeline
from backend.auth import AuthenticatedCaller

USER_A = "00000000-0000-4000-8000-0000000000a1"
USER_B = "00000000-0000-4000-8000-0000000000b2"
WS_A = "11111111-1111-4111-8111-1111111111a1"
PAPER_A = "22222222-2222-4222-8222-2222222222a1"
SESSION_A = "33333333-3333-4333-8333-3333333333a1"


def _make_jwt(role: str) -> str:
    hdr = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).rstrip(b"=").decode()
    pld = base64.urlsafe_b64encode(json.dumps({"role": role, "iss": "supabase"}).encode()).rstrip(b"=").decode()
    return f"{hdr}.{pld}.signature123"


def _caller(user_id: str = USER_A) -> AuthenticatedCaller:
    return AuthenticatedCaller(user_id=user_id, access_token=f"tok-{user_id}")


def test_modern_secret_key_and_legacy_jwt_validation(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://exampleproj.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_pub123")

    # 1. Modern sb_secret_... via SUPABASE_SECRET_KEY -> apikey only, NO Bearer header
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_super_secret_abc")
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    api_key, bearer = paper_identity._resolve_server_activity_credentials("sb_publishable_pub123")
    assert api_key == "sb_secret_super_secret_abc"
    assert bearer is None

    # 2. Modern sb_secret_... via SUPABASE_SERVICE_ROLE_KEY compatibility path
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "sb_secret_compat_xyz")
    api_key, bearer = paper_identity._resolve_server_activity_credentials("sb_publishable_pub123")
    assert api_key == "sb_secret_compat_xyz"
    assert bearer is None

    # 3. Valid legacy service_role JWT -> publishable key + Bearer JWT
    sr_jwt = _make_jwt("service_role")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", sr_jwt)
    api_key, bearer = paper_identity._resolve_server_activity_credentials("sb_publishable_pub123")
    assert api_key == "sb_publishable_pub123"
    assert bearer == sr_jwt

    # 4. Reject anon, authenticated, malformed, missing without leaking secret text
    for bad_val in (_make_jwt("anon"), _make_jwt("authenticated"), "a.!!!invalid!!!.c", "not-a-key", ""):
        monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", bad_val)
        with pytest.raises(paper_identity.IdentityConfigurationError) as exc_info:
            paper_identity._resolve_server_activity_credentials("sb_publishable_pub123")
        if bad_val:
            assert bad_val not in str(exc_info.value)


def test_record_activity_uses_apikey_only_for_sb_secret_and_sanitizes_metadata(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://exampleproj.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_pub123")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_modern_key_999")

    captured: list[dict] = []

    def _fake_post(url, *, params=None, json=None, headers=None, timeout=None):
        captured.append({"url": url, "headers": dict(headers or {}), "json": dict(json or {})})
        return SimpleNamespace(status_code=201, text='[{"id":"evt-1"}]', json=lambda: [{"id": "evt-1"}])

    monkeypatch.setattr(paper_identity.requests, "post", _fake_post)

    row = paper_identity.record_research_activity(
        _caller(USER_A),
        {
            "event_type": "paper_search_performed",
            "category": "search",
            "title": "Searched research papers",
            "metadata": {
                "query": "GraphRAG",
                "access_token": "SECRET_TOKEN",
                "api_key": "SECRET_KEY",
                "signed_url": "https://private.example/signed",
                "content": "private pdf body",
            },
        },
    )
    assert row == {"id": "evt-1"}
    req = captured[0]
    assert req["headers"]["apikey"] == "sb_secret_modern_key_999"
    assert "Authorization" not in req["headers"]
    assert req["json"]["owner_id"] == USER_A
    assert req["json"]["metadata"] == {"query": "GraphRAG"}


def test_record_activity_handles_idempotency_conflict_cleanly(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://exampleproj.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_pub123")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_modern_key_999")

    monkeypatch.setattr(
        paper_identity.requests,
        "post",
        lambda *_a, **_kw: SimpleNamespace(
            status_code=409,
            text='{"code":"23505","message":"duplicate key"}',
            json=lambda: {"code": "23505", "message": "duplicate key"},
        ),
    )

    result = paper_identity.record_research_activity(
        _caller(USER_A),
        {
            "event_type": "paper_imported",
            "category": "paper",
            "title": "Imported paper",
            "idempotency_key": "paper_imported:abc",
        },
    )
    assert result is None


def test_activity_summary_and_isolation_via_exact_counts(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://exampleproj.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_pub123")

    seen_calls: list[tuple[str, dict]] = []

    def _fake_head(url, *, params=None, headers=None, timeout=None):
        resource = url.rsplit("/", 1)[-1]
        seen_calls.append((resource, dict(params or {})))
        owner = (params or {}).get("owner_id")
        if owner == f"eq.{USER_B}":
            return SimpleNamespace(status_code=200, headers={"Content-Range": "*/0"}, json=lambda: {})
        counts = {
            "papers": 12,
            "workspaces": 3,
            "research_chat_sessions": 5,
        }
        if resource in counts:
            total = counts[resource]
        elif (params or {}).get("category") == "eq.paper":
            total = 40
        elif (params or {}).get("category") == "eq.workspace":
            total = 10
        elif (params or {}).get("category"):
            total = 5
        else:
            total = 75
        return SimpleNamespace(status_code=200, headers={"Content-Range": f"0-0/{total}"}, json=lambda: {})

    monkeypatch.setattr(paper_identity.requests, "head", _fake_head)

    summary_a = paper_identity.get_research_activity_summary(_caller(USER_A))
    assert summary_a["total_activities"] == 75
    assert summary_a["paper_count"] == 12
    assert summary_a["workspace_count"] == 3
    assert summary_a["session_count"] == 5
    assert summary_a["by_category"]["paper"] == 40
    assert summary_a["by_category"]["workspace"] == 10

    summary_b = paper_identity.get_research_activity_summary(_caller(USER_B))
    assert summary_b["total_activities"] == 0
    assert summary_b["paper_count"] == 0
    assert summary_b["workspace_count"] == 0
    assert summary_b["session_count"] == 0
    assert all(p.get("owner_id") in (f"eq.{USER_A}", f"eq.{USER_B}") for _, p in seen_calls)


def test_backfill_is_idempotent_and_labels_snapshots(monkeypatch):
    seen_keys: set[str] = set()
    recorded: list[dict] = []

    monkeypatch.setattr(
        paper_identity,
        "list_owned_workspaces",
        lambda _c: [SimpleNamespace(workspace_id=WS_A, name="ML Lab", description="Research", created_at="2026-10-01T10:00:00Z")],
    )
    monkeypatch.setattr(
        paper_identity,
        "list_owned_papers",
        lambda _c, **_kw: [SimpleNamespace(paper_id=PAPER_A, title="Attention", source_provider="arxiv", created_at="2026-10-02T11:00:00Z")],
    )
    monkeypatch.setattr(
        paper_identity,
        "list_research_chat_sessions",
        lambda _c: [{"id": SESSION_A, "title": "Init Session", "workspace_id": WS_A, "created_at": "2026-10-03T12:00:00Z"}],
    )

    def _fake_record(_caller, values):
        key = values["idempotency_key"]
        if key in seen_keys:
            return None
        seen_keys.add(key)
        recorded.append(values)
        return {"id": f"evt-{len(recorded)}"}

    monkeypatch.setattr(paper_identity, "record_research_activity", _fake_record)

    first = paper_identity.backfill_research_activity_snapshots(_caller(USER_A))
    assert first == {"workspaces": 1, "papers": 1, "sessions": 1}
    assert all(r["metadata"]["source"] == "backfill" and r["metadata"]["snapshot"] is True for r in recorded)
    assert [r["created_at"] for r in recorded] == [
        "2026-10-01T10:00:00Z",
        "2026-10-02T11:00:00Z",
        "2026-10-03T12:00:00Z",
    ]

    # Running again must create zero duplicates.
    second = paper_identity.backfill_research_activity_snapshots(_caller(USER_A))
    assert second == {"workspaces": 0, "papers": 0, "sessions": 0}


def test_api_activity_endpoints_instrumentation_and_failure_resilience(monkeypatch, caplog):
    events: list[dict] = []
    app_caller = _caller(USER_A)
    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: app_caller

    monkeypatch.setattr(main, "record_research_activity", lambda _c, values: events.append(values) or {"id": f"e-{len(events)}"})
    monkeypatch.setattr(
        main,
        "get_owned_workspace",
        lambda _c, _ws: SimpleNamespace(
            workspace_id=WS_A, name="Old Name", description="", color="blue",
            pinned=False, notes="", preferences={}, created_at="2026-10-01T00:00:00Z", updated_at="2026-10-01T00:00:00Z",
        ),
    )
    monkeypatch.setattr(
        main,
        "update_owned_workspace",
        lambda _c, _ws, **kw: SimpleNamespace(
            workspace_id=WS_A,
            name=kw.get("name") or "Old Name",
            description=kw.get("description") or "",
            color=kw.get("color") or "blue",
            pinned=bool(kw.get("pinned")) if kw.get("pinned") is not None else False,
            notes=kw.get("notes") or "",
            preferences=kw.get("preferences") or {},
            created_at="2026-10-01T00:00:00Z",
            updated_at="2026-10-02T00:00:00Z",
        ),
    )
    monkeypatch.setattr(main, "get_graph_search", lambda *_a, **_kw: [{"id": "n1", "label": "BERT"}])
    monkeypatch.setattr(main, "_resolve_scope_paper_ids_for_caller", lambda *_a, **_kw: [PAPER_A])
    monkeypatch.setattr(main, "_resolve_compare_paper_ids_for_caller", lambda *_a, **_kw: [PAPER_A])
    monkeypatch.setattr(main, "get_owned_paper", lambda _caller, pid: (
        SimpleNamespace(access_type="open_access_pdf") if pid == PAPER_A else None
    ))
    monkeypatch.setattr(main, "run_compare_papers", lambda *_a, **_kw: {"rows": [], "columns": []})
    monkeypatch.setattr(main, "generate_literature_review", lambda *_a, **_kw: {"sections": []})
    monkeypatch.setattr(
        main,
        "get_research_activity_summary",
        lambda *_a, **_kw: {
            "total_activities": 10,
            "filtered_activities": 10,
            "paper_count": 4,
            "workspace_count": 2,
            "session_count": 1,
            "by_category": {"paper": 4},
        },
    )

    try:
        client = TestClient(main.app)

        # 1. Pin workspace emits workspace_pinned accurately (fixing old inverted check)
        r_pin = client.patch(f"/api/workspaces/{WS_A}", json={"pinned": True})
        assert r_pin.status_code == 200
        assert events[-1]["event_type"] == "workspace_pinned"

        # 2. Rename workspace emits workspace_renamed
        r_ren = client.patch(f"/api/workspaces/{WS_A}", json={"name": "New Name"})
        assert r_ren.status_code == 200
        assert events[-1]["event_type"] == "workspace_renamed"

        # 3. Graph search logs graph_search_performed with category=research
        r_gs = client.get("/api/graph/search", params={"q": "BERT"})
        assert r_gs.status_code == 200
        assert events[-1]["event_type"] == "graph_search_performed"
        assert events[-1]["category"] == "research"

        # 4. Compare papers logs paper_comparison_completed
        r_cmp = client.post("/api/compare", json={"paper_ids": [PAPER_A]})
        assert r_cmp.status_code == 200
        assert events[-1]["event_type"] == "paper_comparison_completed"

        # 5. Literature review logs literature_review_created
        r_rev = client.post("/api/literature-review", json={"paper_ids": [PAPER_A], "topic": "SSL"})
        assert r_rev.status_code == 200
        assert events[-1]["event_type"] == "literature_review_created"

        # 6. Summary endpoint returns aggregated counts
        r_sum = client.get("/api/activity/summary")
        assert r_sum.status_code == 200
        assert r_sum.json()["paper_count"] == 4

        # 7. Activity POST accepts graph_opened & literature_review_exported with research category
        r_evt = client.post(
            "/api/activity/events",
            json={"event_type": "graph_opened", "title": "Opened graph", "metadata": {"view": "workspace"}},
        )
        assert r_evt.status_code == 201
        assert events[-1]["category"] == "research"

        r_exp = client.post(
            "/api/activity/events",
            json={"event_type": "literature_review_exported", "title": "Exported review", "metadata": {"format": "markdown"}},
        )
        assert r_exp.status_code == 201
        assert events[-1]["category"] == "research"

        # 8. Activity persistence failure logs warning and MUST NOT break primary endpoint!
        def _boom(_c, _v):
            raise paper_identity.IdentityAuthenticationError("bad key")

        monkeypatch.setattr(main, "record_research_activity", _boom)
        with caplog.at_level("WARNING", logger="researchgraph.api"):
            r_resilient = client.post("/api/compare", json={"paper_ids": [PAPER_A]})
        assert r_resilient.status_code == 200
        assert "activity_persist_failed" in caplog.text
    finally:
        main.app.dependency_overrides.clear()


def test_ingest_paper_emits_recovery_and_indexed_activity_callbacks(monkeypatch, tmp_path):
    emitted: list[dict] = []
    pdf_path = tmp_path / "rec.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n%%EOF\n")

    monkeypatch.setattr(pipeline, "_save_status", lambda _o, _p, **f: f)
    monkeypatch.setattr(pipeline, "get_ingestion_status", lambda _o, _p: {})
    monkeypatch.setattr(
        pipeline,
        "_extract_pdf",
        lambda _p: [{
            "page": 1,
            "section": "Body",
            "text": "Recovered full text evidence describing transformer architecture, self-attention layers, multi-head projection, and evaluation benchmarks.",
        }],
    )
    monkeypatch.setattr(pipeline, "_index_chunks", lambda _o, _c: None)
    monkeypatch.setattr(pipeline, "_extract_graph", lambda _m, _c: ([], []))
    monkeypatch.setattr(pipeline, "_write_graph", lambda _o, _m, _e, _r: None)
    monkeypatch.setattr(
        pipeline.pdf_retrieval,
        "retrieve_open_access_pdf",
        lambda *_a, **_kw: pipeline.pdf_retrieval.PdfRetrievalResult(
            ok=True,
            path=pdf_path,
            retrieval_status="recovered_alternate",
            recovered_from_alternate=True,
            winning_url="https://arxiv.org/pdf/2512.09492",
            winning_provider="arXiv",
            winning_source_kind="direct_pdf",
            user_message="Recovered",
        ),
    )

    pipeline.ingest_paper(
        USER_A,
        PAPER_A,
        provider_metadata={"id": PAPER_A, "title": "Recovered Paper", "pdf_url": "https://broken.example.org/p.pdf", "source": "OpenAlex"},
        on_activity_event=emitted.append,
    )
    assert [e["event_type"] for e in emitted] == ["pdf_recovered_alternate", "paper_indexed"]
