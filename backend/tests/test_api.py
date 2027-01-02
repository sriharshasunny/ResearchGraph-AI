"""FastAPI security and contract checks; external services are mocked."""
import asyncio
import types
import pytest
from fastapi.testclient import TestClient

from backend import auth, main, pipeline


TEST_USER_ID = "00000000-0000-4000-8000-000000000001"
SPOOFED_USER_ID = "99999999-9999-4999-8999-999999999999"
client = TestClient(main.app, raise_server_exceptions=False)

PRIVATE_ENDPOINTS = [
    ("GET", "/api/paper?id=fixture:synthetic", None),
    ("GET", "/api/paper-status?paper_id=fixture:synthetic", None),
    ("POST", "/api/papers/ingest", {"paper_id": "fixture:synthetic"}),
    ("GET", "/api/papers/fixture:synthetic/status", None),
    ("GET", "/api/papers/fixture:synthetic/chunks", None),
    ("POST", "/api/papers/fixture:synthetic/summary", {"mode": "simple"}),
    ("POST", "/api/papers/fixture:synthetic/graph/rebuild", None),
    ("GET", "/api/graph/paper/fixture:synthetic", None),
    ("GET", "/api/graph/search?q=method", None),
    ("GET", "/api/graph", None),
    ("GET", "/api/graph/paper?paper_id=fixture:synthetic", None),
    ("POST", "/api/rag/query", {"question": "Describe the method", "paper_ids": ["fixture:synthetic"]}),
    ("GET", "/api/papers/fixture:synthetic", None),
    ("POST", "/api/chat?query=Describe%20the%20method", None),
    ("POST", "/api/literature-review", {}),
    ("POST", "/api/compare", {}),
]


@pytest.fixture
def signed_in_user():
    caller = main.AuthenticatedCaller(user_id=TEST_USER_ID, access_token="fixture-test-token")
    main.app.dependency_overrides[main.get_current_user] = lambda: TEST_USER_ID
    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: caller
    yield TEST_USER_ID
    main.app.dependency_overrides.pop(main.get_authenticated_caller, None)
    main.app.dependency_overrides.pop(main.get_current_user, None)


def test_ingestion_alias_conflict_maps_to_http_409():
    exc = pipeline.IngestionAliasConflictError(
        "identifier:fixture",
        "12345678-1234-4234-8234-123456789012",
        "22345678-1234-4234-8234-123456789012",
    )
    response = asyncio.run(main.ingestion_alias_conflict_exception_handler(None, exc))
    assert response.status_code == 409
    assert response.body == b'{"detail":"This paper identifier is already associated with a different canonical paper."}'


def test_public_ingestion_claim_alias_conflict_returns_http_409(monkeypatch, signed_in_user):
    import types

    canonical_id = "12345678-1234-4234-8234-123456789012"
    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda _paper_id: {"id": "doi:claim-conflict", "title": "Conflict fixture", "ids": {}},
    )
    monkeypatch.setattr(main, "extract_paper_identifiers", lambda _metadata: [])
    monkeypatch.setattr(
        main,
        "resolve_or_create_paper",
        lambda **_kwargs: types.SimpleNamespace(paper_id=canonical_id),
    )
    monkeypatch.setattr(
        main,
        "claim_ingestion_status",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            pipeline.IngestionAliasConflictError(
                "doi:claim-conflict", "22345678-1234-4234-8234-123456789012", canonical_id
            )
        ),
    )

    response = client.post("/api/papers/ingest", json={"paper_id": "https://openalex.org/W123456"})
    assert response.status_code == 409
    assert "already associated" in response.json()["detail"]


def test_private_asset_claim_alias_conflict_returns_http_409(monkeypatch, signed_in_user):
    from fastapi import BackgroundTasks, HTTPException

    monkeypatch.setattr(
        main,
        "claim_ingestion_status",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            pipeline.IngestionAliasConflictError(
                "doi:private-conflict", "32345678-1234-4234-8234-123456789012", "42345678-1234-4234-8234-123456789012"
            )
        ),
    )
    caller = main.AuthenticatedCaller(user_id=signed_in_user, access_token="fixture-test-token")
    with pytest.raises(HTTPException) as raised:
        main._enqueue_private_asset_ingestion(
            caller,
            BackgroundTasks(),
            paper_uuid="42345678-1234-4234-8234-123456789012",
            worker_metadata={"id": "doi:private-conflict"},
            legacy_keys=("doi:private-conflict",),
            asset=None,
        )
    assert raised.value.status_code == 409


def test_public_endpoints_remain_accessible_without_authentication(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("CHROMA_API_KEY", raising=False)
    monkeypatch.delenv("CHROMA_HOST", raising=False)

    root_res = client.get("/")
    assert root_res.status_code == 200
    assert root_res.json()["health"] == "/api/health"

    health_res = client.get("/api/health")
    assert health_res.status_code == 200
    assert health_res.json()["private_uploads"] is False
    assert health_res.json()["services"]["private_uploads"]["available"] is False
    assert "pgvector" in health_res.json()["services"]
    assert health_res.json()["services"]["pgvector"]["available"] is False
    assert "neo4j" in health_res.json()["services"]

    monkeypatch.setattr(main, "search_openalex", lambda query, limit: [{"id": "fixture:synthetic"}])
    search_res = client.get("/api/search?q=synthetic")
    assert search_res.status_code == 200
    assert search_res.json()["papers"][0]["id"] == "fixture:synthetic"


def test_every_private_endpoint_rejects_requests_without_bearer_token():
    for method, path, body in PRIVATE_ENDPOINTS:
        response = client.request(method, path, json=body)
        assert response.status_code == 401, (method, path, response.text)
        assert response.headers.get("www-authenticate") == "Bearer"


def test_every_private_endpoint_rejects_invalid_or_malformed_bearer_token(monkeypatch):
    monkeypatch.setattr(
        main,
        "verify_access_token",
        lambda _token: (_ for _ in ()).throw(auth.InvalidAccessToken("expired or invalid")),
    )
    for method, path, body in PRIVATE_ENDPOINTS:
        response = client.request(
            method,
            path,
            json=body,
            headers={"Authorization": "Bearer synthetic-invalid-token"},
        )
        assert response.status_code == 401, (method, path, response.text)
        assert response.headers.get("www-authenticate") == "Bearer"


def test_get_current_user_maps_configuration_and_unavailable_errors_to_503(monkeypatch):
    monkeypatch.setattr(
        main,
        "verify_access_token",
        lambda _token: (_ for _ in ()).throw(auth.AuthConfigurationError("missing supabase url")),
    )
    config_res = client.get("/api/graph", headers={"Authorization": "Bearer synthetic-token"})
    assert config_res.status_code == 503

    monkeypatch.setattr(
        main,
        "verify_access_token",
        lambda _token: (_ for _ in ()).throw(auth.AuthVerificationUnavailable("jwks offline")),
    )
    unavailable_res = client.get("/api/graph", headers={"Authorization": "Bearer synthetic-token"})
    assert unavailable_res.status_code == 503


def test_authenticated_access_reaches_all_private_handlers_and_placeholders(monkeypatch, signed_in_user):
    import types
    import uuid

    synthetic_uuid = uuid.UUID("11111111-1111-4111-8111-111111111111")
    monkeypatch.setattr(main, "get_paper_metadata", lambda paper_id: {"id": paper_id, "title": "Synthetic Paper", "authors": [], "topics": [], "ids": {}})
    monkeypatch.setattr(main, "lookup_paper_ids_by_identifiers", lambda caller, identifiers: None)
    monkeypatch.setattr(main, "get_ingestion_status", lambda owner_id, paper_id: None)
    monkeypatch.setattr(main, "get_ingestion_status_for_caller", lambda owner_id, **kwargs: None)
    monkeypatch.setattr(
        main,
        "resolve_or_create_paper",
        lambda **_kwargs: types.SimpleNamespace(paper_id=synthetic_uuid, created=True, identifier_count=1),
    )
    monkeypatch.setattr(
        main,
        "claim_ingestion_status",
        lambda owner_id, paper_uuid, **_kwargs: (
            {
                "paper_id": paper_uuid,
                "canonical_paper_id": paper_uuid,
                "stage": "queued",
                "job_id": "job-auth-test",
            },
            True,
        ),
    )
    monkeypatch.setattr(main, "ingest_paper", lambda owner_id, paper_id, **_kwargs: None)
    monkeypatch.setattr(main, "get_paper_chunks", lambda owner_id, paper_id, limit: [{"chunk_id": "c1"}])
    monkeypatch.setattr(main, "get_graph_for_paper", lambda owner_id, paper_id: {"paper_id": paper_id, "nodes": [], "edges": [], "indexed": True})
    monkeypatch.setattr(main, "get_graph_search", lambda owner_id, q, limit: [{"id": "n1", "label": q}])
    monkeypatch.setattr(main, "get_graph", lambda owner_id, limit: {"nodes": [], "edges": [], "indexed": True})
    monkeypatch.setattr(main, "query_research", lambda owner_id, question, paper_ids: {"answer": "ok", "answer_type": "insufficient_context", "citations": [], "graph_evidence": []})

    monkeypatch.setattr(
        main,
        "run_compare_papers",
        lambda owner_id, paper_ids, **_kwargs: {
            "answer_type": "retrieval_only",
            "paper_ids": paper_ids,
            "papers": [],
            "matrix": {},
            "summary": {"recommendation": "ok", "key_conflicts": "", "connections_narrative": ""},
            "shared_connections": [],
            "connections_graph": {"nodes": [], "edges": [], "indexed": False, "graph_consistent": False},
            "citations": [],
            "graph_evidence": [],
        },
    )
    monkeypatch.setattr(
        main,
        "generate_literature_review",
        lambda owner_id, paper_ids, **_kwargs: {
            "answer_type": "retrieval_only",
            "topic": "Synthesis",
            "sections": [{"title": "Intro", "content": "Grounded review."}],
            "citations": [],
            "shared_connections": [],
        },
    )

    assert client.get("/api/paper?id=https://openalex.org/W2741809807").status_code == 200
    assert client.get("/api/paper-status?paper_id=arXiv:1706.03762").status_code == 200
    assert client.post("/api/papers/ingest", json={"paper_id": "10.48550/arXiv.1706.03762"}).status_code == 202
    assert client.get("/api/papers/fixture:synthetic/status").status_code == 200
    assert client.get("/api/papers/fixture:synthetic/chunks").status_code == 200
    assert client.get("/api/graph/paper/fixture:synthetic").status_code == 200
    assert client.get("/api/graph/search?q=attention").status_code == 200
    assert client.get("/api/graph").status_code == 200
    assert client.get("/api/graph/paper?paper_id=fixture:synthetic").status_code == 200
    assert client.post("/api/rag/query", json={"question": "Summarize attention", "paper_ids": []}).status_code == 200
    assert client.get("/api/papers/https://openalex.org/W2741809807").status_code == 200
    assert client.post("/api/chat?query=Summarize%20attention").status_code == 200

    lit_res = client.post("/api/literature-review", json={"paper_ids": ["fixture:synthetic"], "topic": "Transformers"})
    assert lit_res.status_code == 200
    assert lit_res.json()["sections"][0]["title"] == "Intro"

    compare_res = client.post("/api/compare", json={"paper_ids": ["fixture:a", "fixture:b"]})
    assert compare_res.status_code == 200
    assert compare_res.json()["paper_ids"] == ["fixture:a", "fixture:b"]


def test_identity_spoofing_in_query_body_and_headers_is_ignored(monkeypatch, signed_in_user):
    recorded_owners: list[tuple[str, str]] = []
    forged_headers = {"X-User-Id": SPOOFED_USER_ID, "X-Owner-Id": SPOOFED_USER_ID}

    monkeypatch.setattr(
        main,
        "lookup_paper_ids_by_identifiers",
        lambda caller, identifiers: None,
    )
    monkeypatch.setattr(
        main,
        "get_ingestion_status",
        lambda owner_id, paper_id: recorded_owners.append(("status", owner_id)) or None,
    )
    monkeypatch.setattr(
        main,
        "get_ingestion_status_for_caller",
        lambda owner_id, **_kwargs: recorded_owners.append(("status", owner_id)) or None,
    )
    monkeypatch.setattr(
        main,
        "get_paper_chunks",
        lambda owner_id, paper_id, limit: recorded_owners.append(("chunks", owner_id)) or [],
    )
    monkeypatch.setattr(
        main,
        "get_graph",
        lambda owner_id, limit: recorded_owners.append(("graph", owner_id)) or {"nodes": [], "edges": [], "indexed": False},
    )
    monkeypatch.setattr(
        main,
        "get_graph_for_paper",
        lambda owner_id, paper_id: recorded_owners.append(("graph_paper", owner_id)) or {"nodes": [], "edges": [], "indexed": False},
    )
    monkeypatch.setattr(
        main,
        "get_graph_search",
        lambda owner_id, q, limit: recorded_owners.append(("graph_search", owner_id)) or [],
    )
    monkeypatch.setattr(
        main,
        "query_research",
        lambda owner_id, question, paper_ids: recorded_owners.append(("rag", owner_id)) or {"answer": "", "answer_type": "insufficient_context", "citations": [], "graph_evidence": []},
    )

    assert client.get(f"/api/paper-status?paper_id=p1&user_id={SPOOFED_USER_ID}", headers=forged_headers).status_code == 200
    assert client.get(f"/api/papers/p1/status?user_id={SPOOFED_USER_ID}", headers=forged_headers).status_code == 200
    assert client.get(f"/api/papers/p1/chunks?user_id={SPOOFED_USER_ID}", headers=forged_headers).status_code == 200
    assert client.get(f"/api/graph?user_id={SPOOFED_USER_ID}", headers=forged_headers).status_code == 200
    assert client.get(f"/api/graph/paper?paper_id=p1&user_id={SPOOFED_USER_ID}", headers=forged_headers).status_code == 200
    assert client.get(f"/api/graph/paper/p1?user_id={SPOOFED_USER_ID}", headers=forged_headers).status_code == 200
    assert client.get(f"/api/graph/search?q=graph&user_id={SPOOFED_USER_ID}", headers=forged_headers).status_code == 200
    assert client.post(
        f"/api/rag/query?user_id={SPOOFED_USER_ID}",
        json={"question": "What does it show?", "paper_ids": ["p1"], "owner_id": SPOOFED_USER_ID, "user_id": SPOOFED_USER_ID},
        headers=forged_headers,
    ).status_code == 200
    assert client.post(
        f"/api/chat?query=What%20does%20it%20show&user_id={SPOOFED_USER_ID}",
        headers=forged_headers,
    ).status_code == 200

    assert len(recorded_owners) == 9
    assert all(owner == signed_in_user for _op, owner in recorded_owners)


def test_background_ingestion_uses_verified_user_id_and_ignores_spoofing(monkeypatch, signed_in_user):
    import types
    import uuid

    start_calls: list[tuple[str, str]] = []
    bg_calls: list[tuple[str, str]] = []
    bg_kwargs: list[dict[str, object]] = []
    resolved_uuid = uuid.UUID("22222222-2222-4222-8222-222222222222")

    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda paper_id: {
            "id": "https://doi.org/10.48550/arXiv.1706.03762",
            "title": "Synthetic Spoof Guard Paper",
            "doi": "10.48550/arXiv.1706.03762",
            "ids": {"doi": "10.48550/arXiv.1706.03762"},
            "authors": [],
            "topics": [],
        },
    )
    monkeypatch.setattr(
        main,
        "resolve_or_create_paper",
        lambda **_kwargs: types.SimpleNamespace(paper_id=resolved_uuid, created=True, identifier_count=1),
    )
    monkeypatch.setattr(
        main,
        "claim_ingestion_status",
        lambda owner_id, paper_uuid, **_kwargs: (
            start_calls.append((owner_id, paper_uuid))
            or {
                "paper_id": paper_uuid,
                "canonical_paper_id": paper_uuid,
                "stage": "queued",
                "job_id": "job-spoof-check",
            },
            True,
        ),
    )
    monkeypatch.setattr(
        main,
        "ingest_paper",
        lambda owner_id, paper_id, **kwargs: (
            bg_calls.append((owner_id, paper_id)),
            bg_kwargs.append(kwargs),
        ),
    )

    response = client.post(
        f"/api/papers/ingest?user_id={SPOOFED_USER_ID}",
        json={"paper_id": "10.48550/arXiv.1706.03762", "owner_id": SPOOFED_USER_ID, "user_id": SPOOFED_USER_ID},
        headers={"X-User-Id": SPOOFED_USER_ID, "X-Owner-Id": SPOOFED_USER_ID},
    )
    assert response.status_code == 202
    assert start_calls == [(TEST_USER_ID, str(resolved_uuid))]
    assert bg_calls == [(TEST_USER_ID, str(resolved_uuid))]
    assert "fixture-test-token" not in str(bg_kwargs)


def test_rag_empty_scope_never_runs_an_unfiltered_vector_query(monkeypatch, signed_in_user):
    def forbidden_query(*_args, **_kwargs):
        raise AssertionError("An empty paper selection must not query ChromaDB.")

    monkeypatch.setattr(pipeline, "_query_chunks", forbidden_query)
    response = client.post(
        "/api/rag/query",
        json={"question": "What does the selected research say?", "paper_ids": []},
    )
    assert response.status_code == 200
    assert response.json()["answer_type"] == "insufficient_context"
    assert response.json()["citations"] == []


def test_library_scope_is_resolved_server_side_for_all_owned_papers(monkeypatch, signed_in_user):
    import types

    records = [
        types.SimpleNamespace(paper_id="11111111-1111-4111-8111-111111111111"),
        types.SimpleNamespace(paper_id="22222222-2222-4222-8222-222222222222"),
    ]
    calls = []
    monkeypatch.setattr(main, "list_owned_papers", lambda caller, limit, offset=0: records if offset == 0 else [])
    monkeypatch.setattr(main, "_load_authorized_paper_metadata", lambda caller, ids: [
        {"paper_id": str(record.paper_id), "owner_id": signed_in_user, "title": "Paper", "authors": [],
         "year": None, "doi": None, "external_id": None, "identifiers": {}, "abstract": "", "source_url": None,
         "pdf_available": False, "access_type": "metadata_only", "status": "discovered", "status_label": "Not indexed yet",
         "processing_status": "pending", "vector_ready": False, "graph_ready": False}
        for record in records if str(record.paper_id) in ids
    ])
    monkeypatch.setattr(main, "query_research", lambda owner, question, ids: calls.append(ids) or {
        "answer": "Scoped", "answer_type": "retrieval_only", "citations": [], "graph_evidence": []})
    response = client.post("/api/rag/query", json={"question":"What is graph retrieval?", "scope_mode":"library"})
    assert response.status_code == 200
    assert calls == [[str(record.paper_id) for record in records]]
    assert response.json()["scope_metadata"]["authorized_paper_count"] == 2


def test_general_scope_never_returns_corpus_citations(monkeypatch, signed_in_user):
    class FakeProvider:
        def complete(self, messages):
            assert "Do not claim" in messages[0]["content"]
            return "A general explanation."

    monkeypatch.setattr(main, "_has_gemini_api_key", lambda: True)
    monkeypatch.setattr(main, "GeminiProvider", FakeProvider)
    response = client.post("/api/rag/query", json={"question":"Explain graph retrieval", "scope_mode":"general"})
    assert response.status_code == 200
    assert response.json()["answer_type"] == "general_knowledge"
    assert response.json()["citations"] == []
    assert response.json()["graph_evidence"] == []


def test_workspace_scope_passes_all_five_authorized_relationships_to_rag(monkeypatch, signed_in_user):
    import uuid
    from backend import paper_identity

    workspace_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    paper_ids = tuple(str(uuid.UUID(int=100 + i, version=4)) for i in range(5))
    monkeypatch.setattr(paper_identity, "list_workspace_paper_uuids", lambda caller, workspace_id: paper_ids)
    monkeypatch.setattr(paper_identity, "list_owned_papers", lambda caller, **kwargs: [
        type("OwnedPaper", (), {"paper_id": uuid.UUID(paper_id)})() for paper_id in paper_ids
    ] if kwargs.get("offset", 0) == 0 else [])
    monkeypatch.setattr(main, "list_owned_papers", lambda caller, limit=100, offset=0: [
        type("OwnedPaper", (), {"paper_id": uuid.UUID(pid), "owner_id": uuid.UUID(signed_in_user), "title": f"Paper {i}", "metadata": {}, "abstract": None, "publication_year": None, "venue": None, "source_provider": "other", "source_url": None, "pdf_url": None, "access_type": "metadata_only"})()
        for i, pid in enumerate(paper_ids)
    ] if offset == 0 else [])
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda *_args: ())
    monkeypatch.setattr(main, "get_ingestion_status", lambda *_args: None)
    calls = []
    monkeypatch.setattr(main, "query_research", lambda owner, question, ids: calls.append((owner, ids)) or {
        "answer": "Five sources inspected.", "answer_type": "retrieval_only", "citations": [], "graph_evidence": []})

    response = client.post("/api/rag/query", json={
        "question": "Compare the papers in this workspace.",
        "workspace_id": workspace_id,
        "scope_mode": "workspace",
    })
    assert response.status_code == 200
    assert calls == [(signed_in_user, list(paper_ids))]
    assert response.json()["scope_metadata"]["authorized_paper_count"] == 5


def test_workspace_relationship_to_another_owners_paper_is_excluded(monkeypatch, signed_in_user):
    import uuid
    from backend import paper_identity

    workspace_ids = tuple(str(uuid.UUID(int=200 + i, version=4)) for i in range(2))
    own_id = workspace_ids[0]
    monkeypatch.setattr(paper_identity, "list_workspace_paper_uuids", lambda *_args: workspace_ids)
    monkeypatch.setattr(paper_identity, "list_owned_papers", lambda *_args, **_kwargs: [
        type("OwnedPaper", (), {"paper_id": uuid.UUID(own_id)})()
    ])
    monkeypatch.setattr(main, "list_owned_papers", lambda caller, limit=100, offset=0: [
        type("OwnedPaper", (), {"paper_id": uuid.UUID(own_id), "owner_id": uuid.UUID(signed_in_user), "title": "Owned", "metadata": {}, "abstract": None, "publication_year": None, "venue": None, "source_provider": "other", "source_url": None, "pdf_url": None, "access_type": "metadata_only"})()
    ] if offset == 0 else [])
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda *_args: ())
    monkeypatch.setattr(main, "get_ingestion_status", lambda *_args: None)
    calls = []
    monkeypatch.setattr(main, "query_research", lambda owner, question, ids: calls.append(ids) or {
        "answer": "Owner's paper only.", "answer_type": "retrieval_only", "citations": [], "graph_evidence": []})

    response = client.post("/api/rag/query", json={
        "question": "Summarize this workspace.", "workspace_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "scope_mode": "workspace",
    })
    assert response.status_code == 200
    assert calls == [[own_id]]
    assert response.json()["scope_metadata"]["authorized_paper_count"] == 1


def test_empty_workspace_relationships_reach_rag_as_empty_and_are_reported(monkeypatch, signed_in_user):
    import uuid
    from backend import paper_identity

    monkeypatch.setattr(paper_identity, "list_workspace_paper_uuids", lambda *_args: ())
    calls = []
    monkeypatch.setattr(main, "query_research", lambda owner, question, ids: calls.append(ids) or {
        "answer": "No indexed workspace papers are attached yet.", "answer_type": "insufficient_context",
        "citations": [], "graph_evidence": []})
    response = client.post("/api/rag/query", json={
        "question": "Summarize this workspace.",
        "workspace_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "scope_mode": "workspace",
    })
    assert response.status_code == 200
    assert calls == []
    assert response.json()["answer_type"] == "insufficient_context"
    assert response.json()["scope_metadata"]["authorized_paper_count"] == 0
    assert "does not contain any papers" in response.json()["answer"]


def test_folder_scope_resolves_only_server_authorized_folder_relationships(monkeypatch, signed_in_user):
    import uuid
    from types import SimpleNamespace

    workspace_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    folder_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    in_folder = str(uuid.UUID(int=101, version=4))
    elsewhere = str(uuid.UUID(int=102, version=4))
    monkeypatch.setattr(main, "get_workspace_folder", lambda caller, ws, folder: object())
    monkeypatch.setattr(main, "resolve_authorized_paper_uuids", lambda caller, **kwargs: (in_folder, elsewhere))
    monkeypatch.setattr(main, "list_workspace_paper_states", lambda caller, ws: [
        SimpleNamespace(paper_id=in_folder, folder_id=uuid.UUID(folder_id)),
        SimpleNamespace(paper_id=elsewhere, folder_id=None),
    ])
    monkeypatch.setattr(main, "list_owned_papers", lambda caller, limit=100, offset=0: [
        SimpleNamespace(paper_id=uuid.UUID(pid), owner_id=uuid.UUID(signed_in_user), title=f"Paper {index}", metadata={}, abstract=None,
                        publication_year=None, venue=None, source_provider="other", source_url=None, pdf_url=None, access_type="metadata_only")
        for index, pid in enumerate((in_folder, elsewhere))
    ] if offset == 0 else [])
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda *_args: ())
    monkeypatch.setattr(main, "get_ingestion_status", lambda *_args: None)
    calls = []
    monkeypatch.setattr(main, "query_research", lambda owner, question, ids: calls.append(ids) or {
        "answer": "Folder source only.", "answer_type": "retrieval_only", "citations": [], "graph_evidence": []})

    response = client.post("/api/rag/query", json={
        "question": "Summarize this folder.", "scope_mode": "folder",
        "workspace_id": workspace_id, "folder_id": folder_id,
    })
    assert response.status_code == 200
    assert calls == [[in_folder]]
    assert response.json()["scope_metadata"]["authorized_paper_count"] == 1


def test_selected_scope_cannot_escape_workspace(monkeypatch, signed_in_user):
    ws = "11111111-1111-4111-8111-111111111111"
    paper = "99999999-9999-4999-8999-999999999999"
    def resolve(caller, *, workspace_id, paper_ids):
        assert workspace_id == ws and paper_ids == [paper]
        return ()
    monkeypatch.setattr(main, "resolve_authorized_paper_uuids", resolve)
    monkeypatch.setattr(main, "query_research", lambda *a, **kw: pytest.fail("unauthorized retrieval"))
    assert client.post("/api/rag/query", json={
        "question": "Use these selected sources.", "scope_mode": "selected",
        "workspace_id": ws, "paper_ids": [paper],
    }).status_code == 403


def test_selected_scope_rejects_unowned_and_noncanonical_ids(monkeypatch, signed_in_user):
    monkeypatch.setattr(main, "get_owned_paper", lambda *_args: None)
    calls = []
    monkeypatch.setattr(main, "query_research", lambda *_args: calls.append(True) or {})
    response = client.post("/api/rag/query", json={
        "question": "Use these selected sources.", "scope_mode": "selected",
        "paper_ids": ["99999999-9999-4999-8999-999999999999", "W123-invalid"],
    })
    assert response.status_code == 403
    assert calls == []


def _authorized_metadata_fixture(monkeypatch, owner_id, count=5, *, abstract=True):
    import uuid
    from types import SimpleNamespace

    paper_ids = [str(uuid.UUID(int=300 + index, version=4)) for index in range(count)]
    records = [SimpleNamespace(
        paper_id=uuid.UUID(paper_id), owner_id=uuid.UUID(owner_id), title=f"Study {index + 1}",
        abstract=f"Study {index + 1} investigates crop disease classification using a transformer.",
        publication_year=2020 + index, venue="Journal", source_url=f"https://example.org/{index}",
        pdf_url=None, access_type="open_access_pdf", metadata={"authors": [{"name": f"Author {index + 1}"}], "doi": f"10.1234/study{index + 1}", "external_id": f"W{index + 1}"},
    ) for index, paper_id in enumerate(paper_ids)]
    if not abstract:
        for record in records:
            record.abstract = None
    monkeypatch.setattr(main, "resolve_authorized_paper_uuids", lambda *_args, **_kwargs: tuple(paper_ids))
    monkeypatch.setattr(main, "list_owned_papers", lambda caller, limit=100, offset=0: records[offset:offset + limit])
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda *_args: ())
    monkeypatch.setattr(main, "get_owned_paper", lambda caller, pid: next((record for record in records if str(record.paper_id) == str(pid)), None))
    monkeypatch.setattr(main, "get_ingestion_status", lambda _owner, paper_id: {
        "status": "ready" if paper_id == paper_ids[0] else "processing" if paper_id == paper_ids[1] else "abstract_only" if paper_id == paper_ids[2] else "discovered",
        "vector_ready": paper_id == paper_ids[0], "graph_ready": False,
    })
    return paper_ids, records


def test_workspace_metadata_count_uses_authorized_database_records_without_rag(monkeypatch, signed_in_user):
    paper_ids, _records = _authorized_metadata_fixture(monkeypatch, signed_in_user)
    monkeypatch.setattr(main, "query_research", lambda *_args: (_ for _ in ()).throw(AssertionError("metadata must not query RAG")))
    response = client.post("/api/rag/query", json={
        "question": "How many papers are in this workspace?", "scope_mode": "workspace",
        "workspace_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    })
    assert response.status_code == 200
    assert "contains 5 papers" in response.json()["answer"]
    assert "1 indexed" in response.json()["answer"]
    assert "1 processing" in response.json()["answer"]
    assert response.json()["scope_metadata"]["intent"] == "workspace_metadata"
    assert response.json()["scope_metadata"]["authorized_paper_count"] == len(paper_ids)


def test_workspace_metadata_lists_every_author_and_canonical_id(monkeypatch, signed_in_user):
    paper_ids, records = _authorized_metadata_fixture(monkeypatch, signed_in_user)
    response = client.post("/api/rag/query", json={
        "question": "List authors for papers in this workspace", "scope_mode": "workspace",
        "workspace_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    })
    assert response.status_code == 200
    for index, paper_id in enumerate(paper_ids):
        assert records[index].title in response.json()["answer"]
        assert f"Author {index + 1}" in response.json()["answer"]
        assert paper_id in response.json()["answer"]


def test_original_abstract_is_returned_exactly_without_rag_or_llm(monkeypatch, signed_in_user):
    paper_ids, records = _authorized_metadata_fixture(monkeypatch, signed_in_user, count=1)
    original = records[0].abstract
    monkeypatch.setattr(main, "query_research", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("abstract extraction must bypass RAG")))
    monkeypatch.setattr(main, "_has_gemini_api_key", lambda: False)
    response = client.post("/api/rag/query", json={
        "question": "Show me the original abstract", "scope_mode": "selected", "paper_ids": paper_ids,
    })
    assert response.status_code == 200
    body = response.json()
    assert original in body["answer"]
    assert body["answer"].split("\n\n")[-2] == original
    assert body["answer"].endswith("[A1]")
    assert body["citations"][0]["source_type"] == "abstract"
    assert body["citations"][0]["source_id"] == "A1"
    assert body["citations"][0]["supporting_passage"] == original


def test_abstract_explanation_uses_original_question_and_validates_abstract_reference(monkeypatch, signed_in_user):
    import json
    paper_ids, records = _authorized_metadata_fixture(monkeypatch, signed_in_user, count=1)
    monkeypatch.setattr(main, "query_research", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("abstract explanation should use the stored abstract")))
    monkeypatch.setattr(main, "_has_gemini_api_key", lambda: True)
    class FakeProvider:
        def complete(self, messages):
            payload = json.loads(messages[-1]["content"])
            assert payload["question"] == "Explain this abstract in simple English"
            assert payload["original_abstract"] == records[0].abstract
            return "Problem: crop disease is hard to classify. The paper uses a transformer approach. [A1]"
    monkeypatch.setattr(main, "GeminiProvider", FakeProvider)
    response = client.post("/api/rag/query", json={
        "question": "Explain this abstract in simple English", "scope_mode": "selected", "paper_ids": paper_ids,
    })
    assert response.status_code == 200
    assert response.json()["answer_type"] == "grounded_generation"
    assert response.json()["citations"][0]["source_id"] == "A1"
    assert response.json()["answer_plan"]["response_style"] == "beginner_friendly"


def test_missing_abstract_is_reported_without_fabrication(monkeypatch, signed_in_user):
    paper_ids, _records = _authorized_metadata_fixture(monkeypatch, signed_in_user, count=1, abstract=False)
    response = client.post("/api/rag/query", json={
        "question": "Show me the abstract", "scope_mode": "selected", "paper_ids": paper_ids,
    })
    assert response.status_code == 200
    assert "not available" in response.json()["answer"].lower()
    assert response.json()["citations"] == []


def test_metadata_answers_include_typed_verified_record_citations(monkeypatch, signed_in_user):
    paper_ids, _records = _authorized_metadata_fixture(monkeypatch, signed_in_user, count=2)
    response = client.post("/api/rag/query", json={"question": "List canonical paper IDs", "scope_mode": "selected", "paper_ids": paper_ids})
    assert response.status_code == 200
    body = response.json()
    assert all(paper_id in body["answer"] for paper_id in paper_ids)
    assert [source["source_id"] for source in body["citations"]] == ["M1", "M2"]
    assert all(source["source_type"] == "metadata" for source in body["citations"])


def test_complete_paper_information_combines_metadata_abstract_and_rag_evidence(monkeypatch, signed_in_user):
    paper_ids, records = _authorized_metadata_fixture(monkeypatch, signed_in_user, count=1)
    monkeypatch.setattr(main, "query_research", lambda _owner, _question, ids: {
        "answer": "Method: The study uses a transformer architecture [S1].", "answer_type": "grounded_generation",
        "citations": [{"index": 1, "source_id": "S1", "source_type": "full_text", "paper_id": ids[0],
                       "title": records[0].title, "chunk_id": "method-1", "section": "Methodology",
                       "supporting_passage": "The study uses a transformer architecture."}],
        "graph_evidence": [], "scope_metadata": {"retrieved_paper_count": 1},
    })
    response = client.post("/api/rag/query", json={
        "question": "Give me the complete paper information", "scope_mode": "selected", "paper_ids": paper_ids,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["answer_plan"]["intent"] == "structured_paper_information"
    assert records[0].title in body["answer"]
    assert records[0].abstract in body["answer"]
    assert "Not reported in the available source" in body["answer"]
    assert [citation["source_id"] for citation in body["citations"]] == ["M1", "A1", "S1"]


def test_all_papers_summary_retrieves_and_returns_each_authorized_paper(monkeypatch, signed_in_user):
    import json
    paper_ids, records = _authorized_metadata_fixture(monkeypatch, signed_in_user)
    retrieval_calls = []
    def retrieve(owner_id, question, selected_ids, limit=8):
        retrieval_calls.append(list(selected_ids))
        pid = selected_ids[0]
        paper = records[paper_ids.index(pid)]
        return [{"chunk_id": f"chunk-{pid}", "text": f"Full text for {paper.title} reports improved classification.",
                 "metadata": {"owner_id": owner_id, "paper_id": pid, "paper_uuid": pid, "title": paper.title,
                              "source_url": paper.source_url, "section": "Results", "page": 2}}]
    monkeypatch.setattr(main, "_query_chunks", retrieve)
    monkeypatch.setattr(main, "_has_gemini_api_key", lambda: True)
    class FakeProvider:
        def complete(self, messages, **kwargs):
            payload = json.loads(messages[-1]["content"])
            return json.dumps({"papers": [{"paper_id": paper["paper_id"],
                "summary": f"Problem and finding for {paper['title']} are supported. {paper['evidence'][0]['citation']}"}
                for paper in payload["papers"]]})
    monkeypatch.setattr(main, "GeminiProvider", FakeProvider)
    response = client.post("/api/rag/query", json={
        "question": "Explain every paper in two lines with its author and problem statement.",
        "scope_mode": "workspace", "workspace_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    })
    assert response.status_code == 200
    body = response.json()
    assert body["scope_metadata"]["covered_paper_count"] == 5
    assert len(retrieval_calls) == 5
    assert len(body["citations"]) == 5
    for index, paper_id in enumerate(paper_ids):
        assert paper_id in body["answer"]
        assert records[index].title in body["answer"]
        assert f"Author {index + 1}" in body["answer"]
        paper_block = next(block for block in body["answer"].split("\n\n") if block.startswith(f"### {records[index].title}"))
        assert len(paper_block.splitlines()) == 3


def test_all_papers_summary_handles_gemini_failure_and_abstract_only_evidence(monkeypatch, signed_in_user):
    paper_ids, records = _authorized_metadata_fixture(monkeypatch, signed_in_user, count=1)
    record = records[0]
    record.access_type = "abstract_only"
    monkeypatch.setattr(main, "_query_chunks", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(main, "_has_gemini_api_key", lambda: True)
    class FailedProvider:
        def complete(self, *_args, **_kwargs):
            raise main.PipelineError("internal provider details must not be shown")
    monkeypatch.setattr(main, "GeminiProvider", FailedProvider)
    response = client.post("/api/rag/query", json={
        "question": "Summarize every paper", "scope_mode": "selected", "paper_ids": paper_ids,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["answer_type"] == "retrieval_only"
    assert "abstract-level evidence" in body["answer"]
    assert "full-text findings are unavailable" in body["answer"]
    assert "internal provider details" not in body["answer"]
    assert len(body["citations"]) == 1


def test_external_paper_attachment_uses_canonical_owned_id_before_relationship_write(monkeypatch, signed_in_user):
    canonical = "11111111-1111-4111-8111-111111111111"
    written = []
    monkeypatch.setattr(main, "_resolve_single_paper_for_caller", lambda caller, raw: canonical)
    monkeypatch.setattr(main, "add_paper_to_workspace", lambda caller, **kwargs: written.append(kwargs) or canonical)
    response = client.post(
        "/api/workspaces/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/papers",
        json={"paper_id": "https://openalex.org/W123"},
    )
    assert response.status_code == 201
    assert response.json()["paper_id"] == canonical
    assert written[0]["paper_id"] == canonical


def test_external_attachment_then_workspace_query_uses_the_persisted_canonical_relationship(monkeypatch, signed_in_user):
    import uuid
    from types import SimpleNamespace

    workspace_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    canonical_id = "11111111-1111-4111-8111-111111111111"
    relationships = set()
    monkeypatch.setattr(main, "_resolve_single_paper_for_caller", lambda caller, raw: canonical_id)
    monkeypatch.setattr(main, "add_paper_to_workspace", lambda caller, **kwargs: relationships.add((str(kwargs["workspace_id"]), str(kwargs["paper_id"]))) or canonical_id)
    attached = client.post(f"/api/workspaces/{workspace_id}/papers", json={"paper_id": "https://openalex.org/W123"})
    assert attached.status_code == 201
    assert relationships == {(workspace_id, canonical_id)}

    monkeypatch.setattr(main, "resolve_authorized_paper_uuids", lambda caller, **kwargs: tuple(
        paper_id for ws, paper_id in relationships if ws == kwargs.get("workspace_id")
    ))
    record = SimpleNamespace(
        paper_id=uuid.UUID(canonical_id), owner_id=uuid.UUID(signed_in_user), title="Canonical Paper",
        abstract="An abstract grounded in the owner-authorized paper record.", publication_year=2024,
        venue=None, source_provider="openalex", source_url="https://example.org/paper", pdf_url=None,
        access_type="metadata_only", metadata={"authors": ["Owner Author"], "doi": "10.1234/canonical"},
    )
    monkeypatch.setattr(main, "list_owned_papers", lambda caller, limit=100, offset=0: [record] if offset == 0 else [])
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda *_args: ())
    monkeypatch.setattr(main, "get_ingestion_status", lambda *_args: {"status": "ready", "vector_ready": True})
    calls = []
    monkeypatch.setattr(main, "query_research", lambda owner, question, pids: calls.append(pids) or {
        "answer": "Canonical evidence was queried.", "answer_type": "retrieval_only", "citations": [], "graph_evidence": []})
    response = client.post("/api/rag/query", json={
        "question": "What does this paper investigate?", "scope_mode": "workspace", "workspace_id": workspace_id,
    })
    assert response.status_code == 200
    assert calls == [[canonical_id]]


def test_all_papers_summary_rejects_invalid_generated_citation_and_preserves_full_coverage(monkeypatch, signed_in_user):
    import json
    paper_ids, _records = _authorized_metadata_fixture(monkeypatch, signed_in_user, count=2)
    monkeypatch.setattr(main, "_query_chunks", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(main, "_has_gemini_api_key", lambda: True)
    class InvalidCitationProvider:
        def complete(self, messages, **kwargs):
            payload = json.loads(messages[-1]["content"])
            return json.dumps({"papers": [{"paper_id": paper["paper_id"], "summary": "Unsupported claim [S999]."} for paper in payload["papers"]]})
    monkeypatch.setattr(main, "GeminiProvider", InvalidCitationProvider)
    response = client.post("/api/rag/query", json={
        "question": "Explain every paper", "scope_mode": "selected", "paper_ids": paper_ids,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["scope_metadata"]["covered_paper_count"] == 2
    assert "Unsupported claim" not in body["answer"]
    assert "Study 1" in body["answer"] and "Study 2" in body["answer"]
    assert all(citation["paper_id"] in paper_ids for citation in body["citations"])


def test_rag_api_returns_insufficient_context_instead_of_fabricating(monkeypatch, signed_in_user):
    monkeypatch.setattr(pipeline, "_query_chunks", lambda *_args, **_kwargs: [])
    response = client.post(
        "/api/rag/query",
        json={"question": "What does this synthetic fixture say?", "paper_ids": ["fixture:synthetic"]},
    )
    assert response.status_code == 200
    assert response.json()["answer_type"] == "insufficient_context"
    assert response.json()["citations"] == []


def test_rag_api_returns_citations_with_retrieved_passage_when_llm_is_unconfigured(monkeypatch, signed_in_user):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(pipeline, "_query_chunks", lambda *_args, **_kwargs: [{
        "chunk_id": "synthetic-chunk-1",
        "text": "Synthetic test passage: the fixture describes a sample method.",
        "metadata": {"owner_id": signed_in_user, "paper_id": "fixture:synthetic", "title": "Synthetic fixture paper", "source_url": "https://example.org/fixture", "page": 1, "section": "Test", "doi": ""},
        "distance": 0.1,
    }])
    monkeypatch.setattr(pipeline, "_query_graph", lambda *_args, **_kwargs: [])
    response = client.post(
        "/api/rag/query",
        json={"question": "Describe the fixture method", "paper_ids": ["fixture:synthetic"]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["answer_type"] == "retrieval_only"
    assert body["citations"][0]["paper_id"] == "fixture:synthetic"
    assert body["citations"][0]["supporting_passage"].startswith("Synthetic test passage")


def test_request_validation_rejects_blank_or_oversized_inputs(signed_in_user):
    assert client.post("/api/rag/query", json={"question": "x", "paper_ids": ["fixture:synthetic"]}).status_code == 422
    assert client.post("/api/rag/query", json={"question": "   ", "paper_ids": ["fixture:synthetic"]}).status_code == 422
    assert client.post(
        "/api/rag/query",
        json={"question": "Valid question?", "paper_ids": [f"p{i}" for i in range(51)]},
    ).status_code == 422
    assert client.post("/api/rag/query", json={"question": "Valid question?", "paper_ids": ["   "]}).status_code == 422
    assert client.post("/api/papers/ingest", json={"paper_id": "   "}).status_code == 422
    assert client.post("/api/papers/ingest", json={"paper_id": "p" * 501}).status_code == 422
    assert client.get("/api/paper?id=%20%20").status_code == 422
    assert client.get(f"/api/papers/{'p' * 501}/status").status_code == 422
    assert client.get(f"/api/graph/search?q={'q' * 201}").status_code == 422
    assert client.get("/api/graph?limit=2001").status_code == 422
    assert client.post("/api/chat?query=%20%20%20").status_code == 422
    assert client.post(f"/api/chat?query={'q' * 4001}").status_code == 422


def test_unexpected_internal_errors_do_not_expose_stack_traces_or_details(monkeypatch, signed_in_user):
    monkeypatch.setattr(
        main,
        "get_graph",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("sensitive-internal-neo4j-trace")),
    )
    response = client.get("/api/graph")
    assert response.status_code == 500
    assert response.json() == {"detail": "An internal server error occurred."}
    assert "sensitive-internal-neo4j-trace" not in response.text


def test_knowledge_graph_api_returns_only_the_current_users_graph(monkeypatch, signed_in_user):
    graph = {"nodes": [{"id": "fixture-paper", "label": "Synthetic fixture", "type": "Paper"}], "edges": [], "indexed": True}
    calls = []
    monkeypatch.setattr(main, "get_graph", lambda owner_id, _limit: calls.append(owner_id) or graph)
    response = client.get("/api/graph")
    assert response.status_code == 200
    assert response.json() == graph
    assert calls == [signed_in_user]


def test_resolve_endpoint_is_not_exposed_in_phase_8c2(signed_in_user):
    response = client.post("/api/papers/resolve", json={"paper_id": "arXiv:1706.03762"})
    assert response.status_code in {404, 405}


def test_ingest_branch_b_resolves_transactional_identity_and_never_leaks_jwt(monkeypatch, signed_in_user, tmp_path, caplog):
    import sqlite3
    import types
    import uuid
    from backend import identifiers, paper_identity

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    resolved_uuid = uuid.UUID("33333333-3333-4333-8333-333333333333")
    resolve_calls: list[dict[str, object]] = []
    bg_calls: list[tuple[str, str, dict[str, object]]] = []

    provider_meta = {
        "id": "https://openalex.org/W2626778328",
        "title": "Attention Is All You Need",
        "authors": [{"name": "Ashish Vaswani", "id": "https://openalex.org/A1"}],
        "abstract": "Synthetic abstract not stored in metadata allowlist.",
        "year": 2017,
        "doi": "10.48550/arXiv.1706.03762",
        "venue": "NeurIPS",
        "source": "OpenAlex",
        "source_url": "https://openalex.org/W2626778328",
        "pdf_url": "https://arxiv.org/pdf/1706.03762v7.pdf",
        "open_access": True,
        "topics": ["Transformers"],
        "ids": {
            "openalex": "https://openalex.org/W2626778328",
            "doi": "10.48550/arXiv.1706.03762",
        },
        "secret_extra": "must-not-be-allowlisted",
    }

    monkeypatch.setattr(main, "get_paper_metadata", lambda paper_id: dict(provider_meta))
    monkeypatch.setattr(
        main,
        "extract_paper_identifiers",
        lambda meta: [
            identifiers.normalize_identifier("openalex", "W2626778328"),
            identifiers.normalize_identifier("doi", "10.48550/arXiv.1706.03762"),
        ],
    )
    monkeypatch.setattr(
        main,
        "resolve_or_create_paper",
        lambda *, access_token, identifiers, paper: (
            resolve_calls.append(
                {"access_token": access_token, "identifiers": identifiers, "paper": paper}
            )
            or paper_identity.PaperResolutionResult(
                paper_id=resolved_uuid,
                created=True,
                identifiers=tuple(identifiers),
            )
        ),
    )
    monkeypatch.setattr(
        main,
        "ingest_paper",
        lambda owner_id, paper_id, **kwargs: bg_calls.append((owner_id, paper_id, kwargs)),
    )

    response = client.post("/api/papers/ingest", json={"paper_id": "10.48550/ARXIV.1706.03762"})
    assert response.status_code == 202
    payload = response.json()
    assert payload["paper_id"] == str(resolved_uuid)
    assert payload["canonical_paper_id"] == str(resolved_uuid)
    assert payload["status"] == "metadata_available"
    assert payload["stage"] == "queued"
    assert payload["job_id"]
    assert payload["attempt"] == 1
    assert payload["lease_expires_at"]

    assert len(resolve_calls) == 1
    assert resolve_calls[0]["access_token"] == "fixture-test-token"
    paper_arg = resolve_calls[0]["paper"]
    assert set(paper_arg.metadata.keys()).issubset({"authors", "topics", "doi", "ids", "external_id"})
    assert "secret_extra" not in paper_arg.metadata

    assert len(bg_calls) == 1
    bg_owner, bg_paper_id, bg_kwargs = bg_calls[0]
    assert bg_owner == TEST_USER_ID
    assert bg_paper_id == str(resolved_uuid)
    assert bg_kwargs["job_id"] == payload["job_id"]
    assert bg_kwargs["provider_metadata"]["id"] == "https://openalex.org/W2626778328"

    # Never pass or store the caller JWT in responses, SQLite, worker inputs, or logs.
    assert "fixture-test-token" not in response.text
    assert "fixture-test-token" not in repr(bg_calls)
    assert "fixture-test-token" not in caplog.text
    db_path = tmp_path / "status.sqlite3"
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute("SELECT owner_id, paper_id, data FROM paper_statuses").fetchall()
    assert len(rows) == 1
    assert rows[0][0] == TEST_USER_ID
    assert rows[0][1] == str(resolved_uuid)
    assert "fixture-test-token" not in rows[0][2]


def test_ingest_branch_a_registered_pmid_uses_owned_record_without_resolve_rpc(monkeypatch, signed_in_user, tmp_path):
    import uuid
    from backend import identifiers, paper_identity

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    owned_uuid = uuid.UUID("44444444-4444-4444-8444-444444444444")
    stored = paper_identity.StoredPaperRecord(
        paper_id=owned_uuid,
        owner_id=uuid.UUID(TEST_USER_ID),
        title="Stored PMID Paper",
        abstract="Stored abstract.",
        publication_year=2023,
        venue="PubMed Venue",
        source_provider="pubmed",
        source_url="https://pubmed.ncbi.nlm.nih.gov/31452104/",
        pdf_url=None,
        open_access=False,
        access_type="metadata_only",
        metadata={"authors": [{"name": "Jane Doe", "id": None}], "topics": ["Biomedicine"], "ids": {"pmid": "31452104"}, "external_id": "pmid:31452104"},
    )
    pmid_id = identifiers.normalize_identifier("pmid", "31452104")
    doi_id = identifiers.normalize_identifier("doi", "10.1000/pmid-linked")

    monkeypatch.setattr(
        main,
        "lookup_paper_ids_by_identifiers",
        lambda caller, ids: paper_identity.PaperLookupResult(
            paper_id=owned_uuid,
            identifiers=(pmid_id,),
            matched_identifiers=(pmid_id,),
        ),
    )
    monkeypatch.setattr(main, "get_owned_paper", lambda caller, paper_id: stored)
    monkeypatch.setattr(
        main,
        "resolve_or_create_paper",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("resolve_or_create_paper must not run in Branch A")),
    )

    # Case A1: stored paper also has a supported DOI alias -> refresh using DOI, never raw PMID.
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda caller, paper_id: (pmid_id, doi_id))
    metadata_calls: list[str] = []
    bg_calls: list[tuple[str, str, dict[str, object]]] = []
    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda ext_id: metadata_calls.append(ext_id)
        or {
            "id": "https://doi.org/10.1000/pmid-linked",
            "title": "Refreshed Via DOI",
            "doi": "10.1000/pmid-linked",
            "ids": {"doi": "10.1000/pmid-linked", "pmid": "31452104"},
            "authors": [],
            "topics": [],
        },
    )
    monkeypatch.setattr(main, "ingest_paper", lambda owner_id, paper_id, **kwargs: bg_calls.append((owner_id, paper_id, kwargs)))

    resp_with_alias = client.post("/api/papers/ingest", json={"paper_id": "pmid:31452104"})
    assert resp_with_alias.status_code == 202
    assert metadata_calls == ["10.1000/pmid-linked"]
    assert bg_calls[0][1] == str(owned_uuid)

    # Active lease prevents duplicate enqueue while queued.
    dup_resp = client.post("/api/papers/ingest", json={"paper_id": "pmid:31452104"})
    assert dup_resp.status_code == 202
    assert len(bg_calls) == 1

    # Case A2: separate owned paper with ONLY PMID alias -> falls back to stored paper without external lookup.
    pmid_only_uuid = uuid.UUID("44444444-4444-4444-8444-444444444445")
    pmid_only_id = identifiers.normalize_identifier("pmid", "31452105")
    stored_pmid_only = paper_identity.StoredPaperRecord(
        paper_id=pmid_only_uuid,
        owner_id=uuid.UUID(TEST_USER_ID),
        title="Stored PMID-Only Paper",
        abstract="Stored abstract.",
        publication_year=2023,
        venue="PubMed Venue",
        source_provider="pubmed",
        source_url="https://pubmed.ncbi.nlm.nih.gov/31452105/",
        pdf_url=None,
        open_access=False,
        access_type="metadata_only",
        metadata={"authors": [{"name": "Jane Doe", "id": None}], "topics": ["Biomedicine"], "ids": {"pmid": "31452105"}, "external_id": "pmid:31452105"},
    )
    monkeypatch.setattr(
        main,
        "lookup_paper_ids_by_identifiers",
        lambda caller, ids: paper_identity.PaperLookupResult(
            paper_id=pmid_only_uuid,
            identifiers=(pmid_only_id,),
            matched_identifiers=(pmid_only_id,),
        ),
    )
    monkeypatch.setattr(main, "get_owned_paper", lambda caller, paper_id: stored_pmid_only)
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda caller, paper_id: (pmid_only_id,))
    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda ext_id: (_ for _ in ()).throw(AssertionError("unsupported alias must not query OpenAlex/arXiv")),
    )
    resp_stored_only = client.post("/api/papers/ingest", json={"paper_id": "pmid:31452105"})
    assert resp_stored_only.status_code == 202
    assert resp_stored_only.json()["canonical_paper_id"] == str(pmid_only_uuid)
    assert bg_calls[1][1] == str(pmid_only_uuid)
    assert bg_calls[1][2]["provider_metadata"]["id"] == "pmid:31452105"


def test_ingest_branch_c_rejects_unknown_and_ambiguous_without_side_effects(monkeypatch, signed_in_user, tmp_path):
    from backend import pipeline

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main, "lookup_paper_ids_by_identifiers", lambda caller, ids: None)
    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda paper_id: (_ for _ in ()).throw(pipeline.PaperNotFound("Paper not found.")),
    )
    monkeypatch.setattr(
        main,
        "resolve_or_create_paper",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("resolve_or_create_paper must not run in Branch C")),
    )
    monkeypatch.setattr(
        main,
        "claim_ingestion_status",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("claim_ingestion_status must not run in Branch C")),
    )

    assert client.post("/api/papers/ingest", json={"paper_id": "pmid:99999999"}).status_code == 404
    assert client.post("/api/papers/ingest", json={"paper_id": "10.9999/nonexistent"}).status_code == 404
    assert client.post("/api/papers/ingest", json={"paper_id": "31452104"}).status_code == 422
    assert not (tmp_path / "status.sqlite3").exists()


def test_ingest_branch_d_uuid_resolves_owned_paper_and_rejects_foreign_uuid(monkeypatch, signed_in_user, tmp_path):
    import uuid
    from backend import identifiers, paper_identity

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    owned_uuid = uuid.UUID("55555555-5555-4555-8555-555555555555")
    foreign_uuid = uuid.UUID("66666666-6666-4666-8666-666666666666")
    stored = paper_identity.StoredPaperRecord(
        paper_id=owned_uuid,
        owner_id=uuid.UUID(TEST_USER_ID),
        title="Owned UUID Paper",
        abstract="Owned abstract.",
        publication_year=2024,
        venue="OpenAlex",
        source_provider="openalex",
        source_url="https://openalex.org/W5555",
        pdf_url="https://example.org/5555.pdf",
        open_access=True,
        access_type="open_access",
        metadata={"authors": [], "topics": [], "ids": {"openalex": "https://openalex.org/W5555"}},
    )
    oa_id = identifiers.normalize_identifier("openalex", "W5555")

    monkeypatch.setattr(
        main,
        "get_owned_paper",
        lambda caller, paper_id: stored if str(paper_id) == str(owned_uuid) else None,
    )
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda caller, paper_id: (oa_id,))
    metadata_calls: list[str] = []
    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda ext_id: metadata_calls.append(ext_id)
        or {"id": "https://openalex.org/W5555", "title": "Owned UUID Paper", "authors": [], "topics": [], "ids": {}},
    )
    monkeypatch.setattr(
        main,
        "resolve_or_create_paper",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("Branch D must not call resolve_or_create_paper")),
    )
    bg_calls: list[tuple[str, str]] = []
    monkeypatch.setattr(main, "ingest_paper", lambda owner_id, paper_id, **_kwargs: bg_calls.append((owner_id, paper_id)))

    # Foreign or missing UUID is rejected with 404 before any metadata or SQLite write.
    assert client.post("/api/papers/ingest", json={"paper_id": str(foreign_uuid)}).status_code == 404
    assert metadata_calls == []
    assert not (tmp_path / "status.sqlite3").exists()

    # Owned UUID refreshes via stored OpenAlex alias, never sending UUID to provider.
    ok = client.post("/api/papers/ingest", json={"paper_id": str(owned_uuid)})
    assert ok.status_code == 202
    assert ok.json()["paper_id"] == str(owned_uuid)
    assert ok.json()["canonical_paper_id"] == str(owned_uuid)
    assert metadata_calls == ["https://openalex.org/W5555"]
    assert bg_calls == [(TEST_USER_ID, str(owned_uuid))]


def test_alias_conflict_maps_to_http_409_across_endpoints(monkeypatch, signed_in_user):
    from backend import paper_identity

    conflict = paper_identity.AliasConflictError(
        "Multiple owned papers match the supplied identifiers.",
        conflicting_paper_ids=("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",),
    )
    monkeypatch.setattr(main, "get_paper_metadata", lambda paper_id: {"id": paper_id, "title": "Conflict", "ids": {"doi": "10.48550/arXiv.1706.03762"}})
    monkeypatch.setattr(main, "resolve_or_create_paper", lambda **_kwargs: (_ for _ in ()).throw(conflict))
    monkeypatch.setattr(main, "lookup_paper_ids_by_identifiers", lambda *_args, **_kwargs: (_ for _ in ()).throw(conflict))

    ingest_resp = client.post("/api/papers/ingest", json={"paper_id": "10.48550/arXiv.1706.03762"})
    status_resp = client.get("/api/paper-status?paper_id=10.48550/arXiv.1706.03762")
    details_resp = client.get("/api/paper?id=10.48550/arXiv.1706.03762")

    assert ingest_resp.status_code == 409
    assert status_resp.status_code == 409
    assert details_resp.status_code == 409


def test_ingest_scheduling_failure_rolls_back_claim_and_allows_retry(monkeypatch, signed_in_user, tmp_path):
    import uuid
    from fastapi import BackgroundTasks
    from backend import paper_identity, pipeline

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    resolved_uuid = uuid.UUID("77777777-7777-4777-8777-777777777777")
    provider_meta = {
        "id": "https://openalex.org/W7777",
        "title": "Queue Failure Retry Paper",
        "authors": [],
        "topics": [],
        "ids": {"openalex": "https://openalex.org/W7777"},
    }
    monkeypatch.setattr(main, "get_paper_metadata", lambda paper_id: dict(provider_meta))
    monkeypatch.setattr(
        main,
        "resolve_or_create_paper",
        lambda *, access_token, identifiers, paper: paper_identity.PaperResolutionResult(
            paper_id=resolved_uuid,
            created=True,
            identifiers=tuple(identifiers),
        ),
    )

    monkeypatch.setattr(BackgroundTasks, "add_task", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("queue saturated")))
    failed_resp = client.post("/api/papers/ingest", json={"paper_id": "https://openalex.org/W7777"})
    assert failed_resp.status_code == 503

    after_rollback = pipeline.get_ingestion_status(TEST_USER_ID, str(resolved_uuid))
    assert after_rollback is not None
    assert after_rollback["status"] == "failed"
    assert after_rollback["stage"] == "queued"
    assert after_rollback["retryable"] is True
    assert after_rollback["lease_expires_at"] is None
    first_job_id = after_rollback["job_id"]

    # Immediate retry succeeds cleanly because rollback cleared the active lease.
    monkeypatch.undo()
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main, "get_paper_metadata", lambda paper_id: dict(provider_meta))
    monkeypatch.setattr(
        main,
        "resolve_or_create_paper",
        lambda *, access_token, identifiers, paper: paper_identity.PaperResolutionResult(
            paper_id=resolved_uuid,
            created=False,
            identifiers=tuple(identifiers),
        ),
    )
    bg_calls: list[tuple[str, str, str | None]] = []
    monkeypatch.setattr(
        main,
        "ingest_paper",
        lambda owner_id, paper_id, **kwargs: bg_calls.append((owner_id, paper_id, kwargs.get("job_id"))),
    )

    retry_resp = client.post("/api/papers/ingest", json={"paper_id": "https://openalex.org/W7777"})
    assert retry_resp.status_code == 202
    retry_body = retry_resp.json()
    assert retry_body["job_id"] != first_job_id
    assert retry_body["attempt"] == 2
    assert bg_calls == [(TEST_USER_ID, str(resolved_uuid), retry_body["job_id"])]


def test_status_and_paper_details_get_routes_are_read_only_and_isolated(monkeypatch, signed_in_user, tmp_path):
    import sqlite3
    import uuid
    from backend import identifiers, paper_identity, pipeline

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    owned_uuid = uuid.UUID("88888888-8888-4888-8888-888888888888")
    foreign_uuid = uuid.UUID("99999999-9999-4999-8999-999999999998")
    stored = paper_identity.StoredPaperRecord(
        paper_id=owned_uuid,
        owner_id=uuid.UUID(TEST_USER_ID),
        title="Stored UUID Read Paper",
        abstract="Stored abstract.",
        publication_year=2025,
        venue="ICML",
        source_provider="arxiv",
        source_url="https://arxiv.org/abs/2501.00001",
        pdf_url="https://arxiv.org/pdf/2501.00001.pdf",
        open_access=True,
        access_type="open_access",
        metadata={"authors": [{"name": "Ada", "id": None}], "topics": ["ML"], "ids": {"arxiv": "2501.00001"}},
    )
    arxiv_alias = identifiers.normalize_identifier("arxiv", "2501.00001")

    monkeypatch.setattr(
        main,
        "get_owned_paper",
        lambda caller, paper_id: stored if str(paper_id) == str(owned_uuid) else None,
    )
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda caller, paper_id: (arxiv_alias,))
    monkeypatch.setattr(
        main,
        "lookup_paper_ids_by_identifiers",
        lambda caller, ids: None,
    )
    monkeypatch.setattr(
        main,
        "resolve_or_create_paper",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("GET endpoints must not write Supabase")),
    )

    # 1. Unknown external ID and owned UUID without SQLite row both return 200 discovered without creating pipeline.db.
    unknown_ext_status = client.get("/api/paper-status?paper_id=10.48550/arXiv.1706.03762")
    assert unknown_ext_status.status_code == 200
    assert unknown_ext_status.json()["status"] == "discovered"

    owned_no_row_status = client.get(f"/api/papers/{owned_uuid}/status")
    assert owned_no_row_status.status_code == 200
    assert owned_no_row_status.json()["status"] == "discovered"
    assert owned_no_row_status.json()["paper_id"] == str(owned_uuid)
    assert owned_no_row_status.json()["canonical_paper_id"] == str(owned_uuid)

    assert not (tmp_path / "status.sqlite3").exists()

    # 2. Foreign or missing UUID returns 404 even if another owner has SQLite rows.
    pipeline._save_status(SPOOFED_USER_ID, str(foreign_uuid), status="ready", stage="complete", canonical_paper_id=str(foreign_uuid))
    assert client.get(f"/api/paper-status?paper_id={foreign_uuid}").status_code == 404
    assert client.get(f"/api/papers/{foreign_uuid}/status").status_code == 404
    assert client.get(f"/api/paper?id={foreign_uuid}").status_code == 404

    # 3. Owned UUID with SQLite row returns actual status and does not mutate SQLite on GET.
    pipeline._save_status(TEST_USER_ID, str(owned_uuid), status="ready", stage="complete", canonical_paper_id=str(owned_uuid))
    with sqlite3.connect(tmp_path / "status.sqlite3") as conn:
        before_rows = conn.execute("SELECT owner_id, paper_id, data, updated_at FROM paper_statuses ORDER BY owner_id, paper_id").fetchall()

    owned_ready = client.get(f"/api/paper-status?paper_id={owned_uuid}")
    assert owned_ready.status_code == 200
    assert owned_ready.json()["status"] == "ready"
    with sqlite3.connect(tmp_path / "status.sqlite3") as conn:
        after_rows = conn.execute("SELECT owner_id, paper_id, data, updated_at FROM paper_statuses ORDER BY owner_id, paper_id").fetchall()
    assert after_rows == before_rows

    # 4. GET /api/paper with owned UUID uses Supabase stored paper without calling external provider.
    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda _ext: (_ for _ in ()).throw(AssertionError("UUID lookup must not query external provider")),
    )
    details_uuid = client.get(f"/api/paper?id={owned_uuid}")
    assert details_uuid.status_code == 200
    assert details_uuid.json()["internal_paper_id"] == str(owned_uuid)
    assert details_uuid.json()["title"] == "Stored UUID Read Paper"

    # 5. GET /api/paper with external ID sets internal_paper_id when owned without calling resolve_or_create_paper.
    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda _ext: {"id": "arxiv:2501.00001", "title": "External Lookup", "authors": [], "topics": [], "ids": {"arxiv": "2501.00001"}},
    )
    monkeypatch.setattr(
        main,
        "lookup_paper_ids_by_identifiers",
        lambda caller, ids: paper_identity.PaperLookupResult(
            paper_id=owned_uuid,
            identifiers=(arxiv_alias,),
            matched_identifiers=(arxiv_alias,),
        ),
    )
    details_ext = client.get("/api/paper?id=arXiv:2501.00001")
    assert details_ext.status_code == 200
    assert details_ext.json()["internal_paper_id"] == str(owned_uuid)


def test_paper_details_get_resolves_registered_non_provider_aliases_read_only(monkeypatch, signed_in_user, tmp_path):
    import uuid
    from backend import identifiers, paper_identity

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    owned_uuid = uuid.UUID("a1a1a1a1-a1a1-4a1a-8a1a-a1a1a1a1a1a1")
    foreign_uuid = uuid.UUID("b2b2b2b2-b2b2-4b2b-8b2b-b2b2b2b2b2b2")

    pmid_id = identifiers.normalize_identifier("pmid", "31452104")
    pmcid_id = identifiers.normalize_identifier("pmcid", "PMC6712345")
    isbn_id = identifiers.normalize_identifier("isbn", "978-0-306-40615-7")

    stored_by_uuid = {
        str(owned_uuid): paper_identity.StoredPaperRecord(
            paper_id=owned_uuid,
            owner_id=uuid.UUID(TEST_USER_ID),
            title="Owned Non-Provider Paper",
            abstract="Stored biomedical abstract.",
            publication_year=2023,
            venue="Nature Medicine",
            source_provider="other",
            source_url="https://pubmed.ncbi.nlm.nih.gov/31452104/",
            pdf_url=None,
            open_access=False,
            access_type="abstract_only",
            metadata={
                "authors": [{"name": "Ada Lovelace", "id": None}],
                "topics": ["Medicine"],
                "ids": {"pmid": "31452104", "pmcid": "PMC6712345", "isbn": "9780306406157"},
                "external_id": "pmid:31452104",
            },
        ),
    }
    aliases_by_key = {
        ("pmid", "31452104"): (owned_uuid, (pmid_id,)),
        ("pmcid", "PMC6712345"): (owned_uuid, (pmcid_id,)),
        ("isbn", "9780306406157"): (owned_uuid, (isbn_id,)),
        ("pmid", "77777777"): (foreign_uuid, (identifiers.normalize_identifier("pmid", "77777777"),)),
    }

    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda _ext: (_ for _ in ()).throw(AssertionError("registered non-provider aliases must not query OpenAlex/arXiv")),
    )
    monkeypatch.setattr(
        main,
        "resolve_or_create_paper",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("GET endpoints must not invoke resolve_or_create_paper")),
    )
    monkeypatch.setattr(
        main,
        "lookup_paper_ids_by_identifiers",
        lambda caller, ids: (
            paper_identity.PaperLookupResult(
                paper_id=aliases_by_key[(ids[0].identifier_type, ids[0].normalized_value)][0],
                identifiers=tuple(ids),
                matched_identifiers=tuple(ids),
            )
            if (ids[0].identifier_type, ids[0].normalized_value) in aliases_by_key
            and (ids[0].identifier_type, ids[0].normalized_value) != ("pmid", "77777777")
            else None
        ),
    )
    monkeypatch.setattr(main, "get_owned_paper", lambda caller, paper_id: stored_by_uuid.get(str(paper_id)))
    monkeypatch.setattr(
        main,
        "get_identifiers_for_paper",
        lambda caller, paper_id: (pmid_id, pmcid_id, isbn_id) if str(paper_id) == str(owned_uuid) else (),
    )

    for query_id in ("pmid:31452104", "PMC6712345", "isbn:978-0-306-40615-7"):
        r_query = client.get(f"/api/paper?id={query_id}")
        r_path = client.get(f"/api/papers/{query_id}")
        assert r_query.status_code == 200
        assert r_path.status_code == 200
        body = r_query.json()
        assert body["internal_paper_id"] == str(owned_uuid)
        assert body["id"] == "pmid:31452104"
        assert body["external_id"] == "pmid:31452104"
        assert body["title"] == "Owned Non-Provider Paper"

    # Unknown and foreign aliases return 404 without writes.
    assert client.get("/api/paper?id=pmid:99999999").status_code == 404
    assert client.get("/api/paper?id=pmcid:PMC9999999").status_code == 404
    assert client.get("/api/paper?id=isbn:9780131103627").status_code == 404
    assert client.get("/api/paper?id=pmid:77777777").status_code == 404
    assert client.get("/api/papers/pmid:77777777").status_code == 404

    # Defense-in-depth: even if lookup returns a foreign UUID, get_owned_paper returning None yields 404.
    monkeypatch.setattr(
        main,
        "lookup_paper_ids_by_identifiers",
        lambda caller, ids: paper_identity.PaperLookupResult(
            paper_id=foreign_uuid, identifiers=tuple(ids), matched_identifiers=tuple(ids)
        ),
    )
    assert client.get("/api/paper?id=pmid:77777777").status_code == 404
    assert not (tmp_path / "status.sqlite3").exists()


def test_ingest_prepare_owned_metadata_preserves_503_vs_usable_fallback(monkeypatch, signed_in_user, tmp_path):
    import uuid
    from backend import identifiers, paper_identity, pipeline

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    doi_id = identifiers.normalize_identifier("doi", "10.1000/owned-refresh")

    # 1. No PDF and no abstract + provider 503 (PipelineError) -> 503, NO SQLite claim, NO background job, NO abstract_only.
    empty_uuid = uuid.UUID("c1c1c1c1-c1c1-4c1c-8c1c-c1c1c1c1c1c1")
    stored_empty = paper_identity.StoredPaperRecord(
        paper_id=empty_uuid,
        owner_id=uuid.UUID(TEST_USER_ID),
        title="Empty Metadata Only",
        abstract=None,
        source_provider="crossref",
        source_url="https://doi.org/10.1000/owned-refresh",
        pdf_url=None,
        access_type="metadata_only",
        metadata={"external_id": "https://doi.org/10.1000/owned-refresh", "ids": {"doi": "10.1000/owned-refresh"}},
    )
    monkeypatch.setattr(main, "get_owned_paper", lambda caller, paper_id: stored_empty)
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda caller, paper_id: (doi_id,))
    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda _ext: (_ for _ in ()).throw(pipeline.PipelineError("Upstream OpenAlex 503")),
    )
    bg_calls: list[tuple[str, str, dict[str, object]]] = []
    monkeypatch.setattr(main, "ingest_paper", lambda owner_id, paper_id, **kwargs: bg_calls.append((owner_id, paper_id, kwargs)))

    resp_503 = client.post("/api/papers/ingest", json={"paper_id": str(empty_uuid)})
    assert resp_503.status_code == 503
    assert bg_calls == []
    assert pipeline.get_ingestion_status(TEST_USER_ID, str(empty_uuid)) is None
    assert not (tmp_path / "status.sqlite3").exists()

    # 1b. No PDF and no abstract + provider 404 (PaperNotFound) -> preserves 404 without claim.
    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda _ext: (_ for _ in ()).throw(pipeline.PaperNotFound("Record absent")),
    )
    assert client.post("/api/papers/ingest", json={"paper_id": str(empty_uuid)}).status_code == 404
    assert not (tmp_path / "status.sqlite3").exists()

    # 2. Usable abstract present + provider 503 -> falls back safely to stored abstract, claims lease, enqueues.
    abs_uuid = uuid.UUID("c2c2c2c2-c2c2-4c2c-8c2c-c2c2c2c2c2c2")
    stored_abs = paper_identity.StoredPaperRecord(
        paper_id=abs_uuid,
        owner_id=uuid.UUID(TEST_USER_ID),
        title="Stored Abstract Paper",
        abstract="Fallback stored abstract content.",
        source_provider="crossref",
        source_url="https://doi.org/10.1000/owned-refresh",
        pdf_url=None,
        access_type="abstract_only",
        metadata={"external_id": "https://doi.org/10.1000/owned-refresh", "ids": {"doi": "10.1000/owned-refresh"}},
    )
    monkeypatch.setattr(main, "get_owned_paper", lambda caller, paper_id: stored_abs)
    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda _ext: (_ for _ in ()).throw(pipeline.PipelineError("Upstream 503")),
    )
    resp_abs = client.post("/api/papers/ingest", json={"paper_id": str(abs_uuid)})
    assert resp_abs.status_code == 202
    assert bg_calls[0][1] == str(abs_uuid)
    assert bg_calls[0][2]["provider_metadata"]["abstract"] == "Fallback stored abstract content."
    assert bg_calls[0][2]["provider_metadata"]["id"] == "https://doi.org/10.1000/owned-refresh"

    # 3. Usable PDF present (even with stale access_type / missing external_id) + provider 503 -> falls back with external id.
    pdf_uuid = uuid.UUID("c3c3c3c3-c3c3-4c3c-8c3c-c3c3c3c3c3c3")
    stored_pdf = paper_identity.StoredPaperRecord(
        paper_id=pdf_uuid,
        owner_id=uuid.UUID(TEST_USER_ID),
        title="Stored PDF Paper",
        abstract=None,
        source_provider="crossref",
        source_url=None,
        pdf_url="https://example.org/stored.pdf",
        access_type="metadata_only",
        metadata={},
    )
    monkeypatch.setattr(main, "get_owned_paper", lambda caller, paper_id: stored_pdf)
    pdf_doi_id = identifiers.normalize_identifier("doi", "10.1000/owned-refresh-pdf")
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda caller, paper_id: (pdf_doi_id,))
    resp_pdf = client.post("/api/papers/ingest", json={"paper_id": str(pdf_uuid)})
    assert resp_pdf.status_code == 202
    assert bg_calls[1][2]["provider_metadata"]["pdf_url"] == "https://example.org/stored.pdf"
    assert bg_calls[1][2]["provider_metadata"]["id"] == "https://doi.org/10.1000/owned-refresh-pdf"

    # 4. Provider succeeds with richer record -> refreshed metadata forwarded.
    rich_uuid = uuid.UUID("c4c4c4c4-c4c4-4c4c-8c4c-c4c4c4c4c4c4")
    stored_rich_base = paper_identity.StoredPaperRecord(
        paper_id=rich_uuid,
        owner_id=uuid.UUID(TEST_USER_ID),
        title="Upgradeable Paper",
        abstract=None,
        source_provider="openalex",
        source_url="https://openalex.org/W9999",
        pdf_url=None,
        access_type="metadata_only",
        metadata={"external_id": "https://openalex.org/W9999"},
    )
    monkeypatch.setattr(main, "get_owned_paper", lambda caller, paper_id: stored_rich_base)
    rich_openalex_id = identifiers.normalize_identifier("openalex", "https://openalex.org/W9999")
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda caller, paper_id: (rich_openalex_id,))
    monkeypatch.setattr(
        main,
        "get_paper_metadata",
        lambda _ext: {
            "id": "https://openalex.org/W9999",
            "title": "Richer Refreshed Title",
            "abstract": "Richer abstract.",
            "pdf_url": "https://example.org/rich.pdf",
            "authors": [],
            "topics": [],
            "ids": {"openalex": "https://openalex.org/W9999"},
        },
    )
    resp_rich = client.post("/api/papers/ingest", json={"paper_id": str(rich_uuid)})
    assert resp_rich.status_code == 202
    assert bg_calls[2][2]["provider_metadata"]["pdf_url"] == "https://example.org/rich.pdf"

    # 5. Stored record lacking any valid external ID (L2) -> fails cleanly with 422 before SQLite claim.
    no_ext_uuid = uuid.UUID("c5c5c5c5-c5c5-4c5c-8c5c-c5c5c5c5c5c5")
    stored_no_ext = paper_identity.StoredPaperRecord(
        paper_id=no_ext_uuid,
        owner_id=uuid.UUID(TEST_USER_ID),
        title="Alias-Less Paper",
        source_provider="manual_upload",
        source_url=None,
        metadata={},
    )
    monkeypatch.setattr(main, "get_owned_paper", lambda caller, paper_id: stored_no_ext)
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda caller, paper_id: ())
    assert client.post("/api/papers/ingest", json={"paper_id": str(no_ext_uuid)}).status_code == 422
    assert pipeline.get_ingestion_status(TEST_USER_ID, str(no_ext_uuid)) is None


def test_uuid_status_get_falls_back_to_legacy_aliases_read_only(monkeypatch, signed_in_user, tmp_path):
    import sqlite3
    import uuid
    from backend import identifiers, paper_identity, pipeline

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    owned_uuid = uuid.UUID("d1d1d1d1-d1d1-4d1d-8d1d-d1d1d1d1d1d1")
    oa_alias = identifiers.normalize_identifier("openalex", "W8888")
    stored = paper_identity.StoredPaperRecord(
        paper_id=owned_uuid,
        owner_id=uuid.UUID(TEST_USER_ID),
        title="Pre-8C.2 Legacy Indexed Paper",
        source_provider="openalex",
        source_url="https://openalex.org/W8888",
        metadata={"external_id": "https://openalex.org/W8888"},
    )

    with pipeline._status_write_tx() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS papers (paper_id TEXT PRIMARY KEY, data TEXT NOT NULL)")
        conn.execute(
            "INSERT INTO papers(paper_id, data) VALUES(?, ?)",
            ("https://openalex.org/W8888", '{"status":"failed","error":"ownerless bogus"}'),
        )
    pipeline._save_status(
        TEST_USER_ID,
        "https://openalex.org/W8888",
        status="ready",
        stage="complete",
        vector_ready=True,
        graph_ready=True,
    )

    with sqlite3.connect(tmp_path / "status.sqlite3") as conn:
        before_rows = conn.execute(
            "SELECT owner_id, paper_id, data, updated_at FROM paper_statuses ORDER BY owner_id, paper_id"
        ).fetchall()

    monkeypatch.setattr(main, "get_owned_paper", lambda caller, paper_id: stored if str(paper_id) == str(owned_uuid) else None)
    monkeypatch.setattr(main, "get_identifiers_for_paper", lambda caller, paper_id: (oa_alias,))

    r1 = client.get(f"/api/paper-status?paper_id={owned_uuid}")
    r2 = client.get(f"/api/papers/{owned_uuid}/status")
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["status"] == "ready"
    assert r1.json()["paper_id"] == str(owned_uuid)
    assert r1.json()["canonical_paper_id"] == str(owned_uuid)
    assert r2.json()["vector_ready"] is True
    assert r2.json()["graph_ready"] is True

    with sqlite3.connect(tmp_path / "status.sqlite3") as conn:
        after_rows = conn.execute(
            "SELECT owner_id, paper_id, data, updated_at FROM paper_statuses ORDER BY owner_id, paper_id"
        ).fetchall()
    assert after_rows == before_rows


def test_workspace_authorization_and_rag_graph_compare_endpoints(monkeypatch, signed_in_user, tmp_path):
    import uuid
    from backend import paper_identity, pipeline

    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    ws_uuid = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
    foreign_ws_uuid = uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
    p1_uuid = uuid.UUID("11111111-1111-4111-8111-111111111111")
    p2_uuid = uuid.UUID("22222222-2222-4222-8222-222222222222")
    foreign_paper_uuid = uuid.UUID("99999999-9999-4999-8999-999999999999")

    ws_rec = paper_identity.WorkspaceRecord(
        workspace_id=ws_uuid, owner_id=uuid.UUID(TEST_USER_ID), name="Vision RAG", description="Active"
    )
    monkeypatch.setattr(main, "list_owned_workspaces", lambda caller: [ws_rec])
    monkeypatch.setattr(main, "create_owned_workspace", lambda caller, **_kwargs: ws_rec)
    monkeypatch.setattr(
        main,
        "resolve_authorized_paper_uuids",
        lambda caller, *, workspace_id=None, paper_ids=None: (
            (_ for _ in ()).throw(paper_identity.WorkspaceNotFoundError("Workspace not found."))
            if str(workspace_id) == str(foreign_ws_uuid)
            else (str(p1_uuid), str(p2_uuid))
        ),
    )
    monkeypatch.setattr(
        main,
        "get_owned_paper",
        lambda caller, pid: None if str(pid) == str(foreign_paper_uuid) else paper_identity.StoredPaperRecord(
            paper_id=uuid.UUID(str(pid)), owner_id=uuid.UUID(TEST_USER_ID), title="Owned Paper"
        ),
    )

    assert client.get("/api/workspaces").status_code == 200
    assert client.post("/api/workspaces", json={"name": "Vision RAG"}).json()["id"] == str(ws_uuid)

    # Foreign workspace and foreign paper UUIDs fail closed with 404
    assert client.post("/api/rag/query", json={"question": "What connects these?", "workspace_id": str(foreign_ws_uuid)}).status_code == 404
    assert client.get(f"/api/graph?workspace_id={foreign_ws_uuid}").status_code == 404
    assert client.get(f"/api/papers/{foreign_paper_uuid}/chunks").status_code == 404
    assert client.get(f"/api/graph/paper/{foreign_paper_uuid}").status_code == 404

    # Compare validates >= 2 papers
    assert client.post("/api/compare", json={"paper_ids": [str(p1_uuid)]}).status_code == 422

    # Compare succeeds with workspace_id resolving authorized papers
    monkeypatch.setattr(
        main,
        "run_compare_papers",
        lambda owner_id, pids, focus_question=None, include_synthesis=True: {
            "answer_type": "retrieval_only",
            "paper_ids": list(pids),
            "papers": [],
            "matrix": {},
            "summary": {"recommendation": "ok", "key_conflicts": "", "connections_narrative": "Shared Method"},
            "shared_connections": [{"entity": "GraphRAG", "entity_type": "Method", "paper_ids": list(pids)}],
            "connections_graph": {"nodes": [], "edges": [], "indexed": False, "graph_consistent": True},
            "citations": [],
            "graph_evidence": [],
        },
    )
    monkeypatch.setattr(
        main,
        "get_owned_workspace",
        lambda caller, wid: None if str(wid) == str(foreign_ws_uuid) else ws_rec,
    )
    monkeypatch.setattr(
        main,
        "list_workspace_paper_uuids",
        lambda caller, wid: (str(p1_uuid), str(p2_uuid)),
    )
    # Empty paper_ids must NOT silently substitute all workspace papers
    assert client.post("/api/compare", json={"workspace_id": str(ws_uuid)}).status_code == 422

    cmp_res = client.post(
        "/api/compare",
        json={"workspace_id": str(ws_uuid), "paper_ids": [str(p1_uuid), str(p2_uuid)]},
    )
    assert cmp_res.status_code == 200
    assert cmp_res.json()["paper_ids"] == [str(p1_uuid), str(p2_uuid)]
    assert cmp_res.json()["shared_connections"][0]["entity"] == "GraphRAG"

    # Literature review respects workspace scoping, foreign workspace 404, and empty corpora 200 insufficient_context
    assert client.post("/api/literature-review", json={"workspace_id": str(foreign_ws_uuid), "topic": "RAG"}).status_code == 404
    monkeypatch.setattr(
        main,
        "generate_literature_review",
        lambda owner_id, pids, **_kwargs: {
            "answer_type": "insufficient_context" if not pids else "retrieval_only",
            "topic": _kwargs.get("topic") or "RAG",
            "sections": [{"title": "Introduction to the research topic", "content": "Scoped", "citation_indices": []}],
            "themes": [],
            "gaps": [],
            "citations": [],
            "shared_connections": [],
            "paper_ids": list(pids),
        },
    )
    lit_ok = client.post("/api/literature-review", json={"workspace_id": str(ws_uuid), "topic": "GraphRAG"})
    assert lit_ok.status_code == 200
    assert lit_ok.json()["paper_ids"] == [str(p1_uuid), str(p2_uuid)]

    # Empty corpus / unauthorized foreign UUID set without workspace resolves to empty authorized scope -> insufficient_context
    lit_empty = client.post("/api/literature-review", json={"paper_ids": [str(foreign_paper_uuid)], "topic": "Foreign Scope"})
    assert lit_empty.status_code == 200
    assert lit_empty.json()["answer_type"] == "insufficient_context"
    assert lit_empty.json()["paper_ids"] == []

    # Health check returns reconciler telemetry
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: (_ for _ in ()).throw(pipeline.PipelineError("offline")))
    h = client.get("/api/health")
    assert h.status_code == 200 and "reconciler" in h.json()


def test_workspace_organizer_api_endpoints_and_authorization(monkeypatch, signed_in_user):
    import uuid as _uuid
    from backend import paper_identity

    ws1_id = _uuid.UUID("11111111-1111-4111-8111-111111111111")
    ws2_id = _uuid.UUID("22222222-2222-4222-8222-222222222222")
    foreign_ws_id = _uuid.UUID("99999999-9999-4999-8999-999999999999")
    paper_id = _uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
    folder_id = _uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
    ms_id = _uuid.UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc")
    session_id = _uuid.UUID("dddddddd-dddd-4ddd-8ddd-dddddddddddd")
    owner_uuid = _uuid.UUID(TEST_USER_ID)
    now = "2026-12-06T00:00:00Z"

    workspaces = {
        ws1_id: paper_identity.WorkspaceRecord(
            workspace_id=ws1_id,
            owner_id=owner_uuid,
            name="Workspace 1",
            description="Primary workspace",
            color="blue",
            pinned=False,
            notes="Initial note",
            preferences={"folders_initialized": True, "view_mode": "cards"},
            created_at=now,
            updated_at=now,
        ),
        ws2_id: paper_identity.WorkspaceRecord(
            workspace_id=ws2_id,
            owner_id=owner_uuid,
            name="Workspace 2",
            description="Secondary",
            color="purple",
            pinned=False,
            notes="Independent ws2 note",
            preferences={"folders_initialized": True},
            created_at=now,
            updated_at=now,
        ),
    }
    folders = {
        folder_id: paper_identity.WorkspaceFolderRecord(
            folder_id=folder_id,
            owner_id=owner_uuid,
            workspace_id=ws1_id,
            name="Core Literature",
            sort_order=0,
            is_default=True,
            created_at=now,
            updated_at=now,
        )
    }
    paper_states: dict[tuple[_uuid.UUID, _uuid.UUID], paper_identity.WorkspacePaperStateRecord] = {
        (ws1_id, paper_id): paper_identity.WorkspacePaperStateRecord(
            workspace_id=ws1_id,
            owner_id=owner_uuid,
            paper_id=paper_id,
            folder_id=folder_id,
            reading_status="to_read",
            notes="",
            added_at=now,
            updated_at=now,
        )
    }
    milestones: dict[_uuid.UUID, paper_identity.WorkspaceMilestoneRecord] = {}
    chat_sessions: dict[_uuid.UUID, paper_identity.WorkspaceChatSessionRecord] = {}
    chat_messages: dict[_uuid.UUID, list[paper_identity.WorkspaceChatMessageRecord]] = {}

    def _require_ws(caller, ws_raw: str | _uuid.UUID) -> paper_identity.WorkspaceRecord:
        assert caller.user_id == TEST_USER_ID
        ws_uuid = ws_raw if isinstance(ws_raw, _uuid.UUID) else _uuid.UUID(str(ws_raw))
        ws = workspaces.get(ws_uuid)
        if ws is None:
            raise paper_identity.WorkspaceResourceNotFoundError("Workspace not found")
        return ws

    def _update_ws(caller, ws_raw, **kwargs):
        ws = _require_ws(caller, ws_raw)
        updated = paper_identity.WorkspaceRecord(
            workspace_id=ws.workspace_id,
            owner_id=ws.owner_id,
            name=kwargs.get("name") or ws.name,
            description=kwargs["description"] if kwargs.get("description") is not None else ws.description,
            color=kwargs.get("color") or ws.color,
            pinned=kwargs["pinned"] if kwargs.get("pinned") is not None else ws.pinned,
            notes=kwargs["notes"] if kwargs.get("notes") is not None else ws.notes,
            preferences=kwargs["preferences"] if kwargs.get("preferences") is not None else ws.preferences,
            created_at=ws.created_at,
            updated_at=now,
        )
        workspaces[ws.workspace_id] = updated
        return updated

    def _delete_ws(caller, ws_raw):
        ws = _require_ws(caller, ws_raw)
        workspaces.pop(ws.workspace_id)

    def _create_folder(caller, ws_raw, *, name):
        ws = _require_ws(caller, ws_raw)
        cleaned = name.strip()
        if cleaned.lower() in {"all papers", "unfiled"}:
            raise paper_identity.IdentityValidationError("Reserved folder name")
        for existing in folders.values():
            if existing.workspace_id == ws.workspace_id and existing.name.lower() == cleaned.lower():
                raise paper_identity.WorkspaceConflictError("Duplicate folder")
        fid = _uuid.uuid4()
        rec = paper_identity.WorkspaceFolderRecord(
            folder_id=fid,
            owner_id=owner_uuid,
            workspace_id=ws.workspace_id,
            name=cleaned,
            sort_order=len(folders),
            is_default=False,
            created_at=now,
            updated_at=now,
        )
        folders[fid] = rec
        return rec

    def _rename_folder(caller, ws_raw, fid_raw, *, name):
        ws = _require_ws(caller, ws_raw)
        fid = fid_raw if isinstance(fid_raw, _uuid.UUID) else _uuid.UUID(str(fid_raw))
        rec = folders.get(fid)
        if rec is None or rec.workspace_id != ws.workspace_id:
            raise paper_identity.WorkspaceResourceNotFoundError("Folder not found")
        updated = paper_identity.WorkspaceFolderRecord(
            folder_id=fid,
            owner_id=owner_uuid,
            workspace_id=ws.workspace_id,
            name=name.strip(),
            sort_order=rec.sort_order,
            is_default=rec.is_default,
            created_at=rec.created_at,
            updated_at=now,
        )
        folders[fid] = updated
        return updated

    def _delete_folder(caller, ws_raw, fid_raw):
        ws = _require_ws(caller, ws_raw)
        fid = fid_raw if isinstance(fid_raw, _uuid.UUID) else _uuid.UUID(str(fid_raw))
        rec = folders.get(fid)
        if rec is None or rec.workspace_id != ws.workspace_id:
            raise paper_identity.WorkspaceResourceNotFoundError("Folder not found")
        folders.pop(fid)
        for key, ps in list(paper_states.items()):
            if ps.workspace_id == ws.workspace_id and ps.folder_id == fid:
                paper_states[key] = paper_identity.WorkspacePaperStateRecord(
                    workspace_id=ps.workspace_id,
                    owner_id=ps.owner_id,
                    paper_id=ps.paper_id,
                    folder_id=None,
                    reading_status=ps.reading_status,
                    notes=ps.notes,
                    added_at=ps.added_at,
                    updated_at=now,
                )

    def _update_paper_state(caller, ws_raw, pid_raw, *, folder_id=None, clear_folder=False, reading_status=None, notes=None):
        ws = _require_ws(caller, ws_raw)
        pid = pid_raw if isinstance(pid_raw, _uuid.UUID) else _uuid.UUID(str(pid_raw))
        ps = paper_states.get((ws.workspace_id, pid))
        if ps is None:
            raise paper_identity.WorkspaceResourceNotFoundError("Paper not in workspace")
        next_fid = ps.folder_id
        if clear_folder:
            next_fid = None
        elif folder_id is not None:
            f_uuid = folder_id if isinstance(folder_id, _uuid.UUID) else _uuid.UUID(str(folder_id))
            f = folders.get(f_uuid)
            if f is None or f.workspace_id != ws.workspace_id:
                raise paper_identity.WorkspaceResourceNotFoundError("Folder mismatch")
            next_fid = f_uuid
        updated = paper_identity.WorkspacePaperStateRecord(
            workspace_id=ws.workspace_id,
            owner_id=owner_uuid,
            paper_id=pid,
            folder_id=next_fid,
            reading_status=reading_status or ps.reading_status,
            notes=notes if notes is not None else ps.notes,
            added_at=ps.added_at,
            updated_at=now,
        )
        paper_states[(ws.workspace_id, pid)] = updated
        return updated

    def _create_milestone(caller, ws_raw, *, title, description="", target_date=None):
        ws = _require_ws(caller, ws_raw)
        rec = paper_identity.WorkspaceMilestoneRecord(
            milestone_id=ms_id,
            owner_id=owner_uuid,
            workspace_id=ws.workspace_id,
            title=title,
            description=description,
            target_date=target_date,
            completed=False,
            completed_at=None,
            created_at=now,
            updated_at=now,
        )
        milestones[ms_id] = rec
        return rec

    def _update_milestone(caller, ws_raw, mid_raw, **kwargs):
        ws = _require_ws(caller, ws_raw)
        mid = mid_raw if isinstance(mid_raw, _uuid.UUID) else _uuid.UUID(str(mid_raw))
        rec = milestones.get(mid)
        if rec is None or rec.workspace_id != ws.workspace_id:
            raise paper_identity.WorkspaceResourceNotFoundError("Milestone not found")
        completed = kwargs["completed"] if kwargs.get("completed") is not None else rec.completed
        updated = paper_identity.WorkspaceMilestoneRecord(
            milestone_id=mid,
            owner_id=owner_uuid,
            workspace_id=ws.workspace_id,
            title=kwargs.get("title") or rec.title,
            description=kwargs["description"] if kwargs.get("description") is not None else rec.description,
            target_date=rec.target_date,
            completed=completed,
            completed_at=now if completed else None,
            created_at=rec.created_at,
            updated_at=now,
        )
        milestones[mid] = updated
        return updated

    def _delete_milestone(caller, ws_raw, mid_raw):
        ws = _require_ws(caller, ws_raw)
        mid = mid_raw if isinstance(mid_raw, _uuid.UUID) else _uuid.UUID(str(mid_raw))
        if mid not in milestones or milestones[mid].workspace_id != ws.workspace_id:
            raise paper_identity.WorkspaceResourceNotFoundError("Milestone not found")
        milestones.pop(mid)

    def _create_session(caller, ws_raw, *, title="New Research Session", scope_mode="workspace", scoped_paper_ids=None):
        ws = _require_ws(caller, ws_raw)
        rec = paper_identity.WorkspaceChatSessionRecord(
            session_id=session_id,
            owner_id=owner_uuid,
            workspace_id=ws.workspace_id,
            title=title,
            scope_mode=scope_mode,
            scoped_paper_ids=tuple(scoped_paper_ids or ()),
            created_at=now,
            updated_at=now,
        )
        chat_sessions[session_id] = rec
        chat_messages[session_id] = []
        return rec

    def _append_msg(caller, ws_raw, sid_raw, *, role, content, answer_type=None, citations=None, related_concepts=None, scoped_paper_ids=None):
        ws = _require_ws(caller, ws_raw)
        sid = sid_raw if isinstance(sid_raw, _uuid.UUID) else _uuid.UUID(str(sid_raw))
        if sid not in chat_sessions or chat_sessions[sid].workspace_id != ws.workspace_id:
            raise paper_identity.WorkspaceResourceNotFoundError("Session not found")
        msg = paper_identity.WorkspaceChatMessageRecord(
            message_id=_uuid.uuid4(),
            owner_id=owner_uuid,
            session_id=sid,
            workspace_id=ws.workspace_id,
            role=role,
            content=content,
            answer_type=answer_type,
            citations=list(citations or []),
            related_concepts=list(related_concepts or []),
            scoped_paper_ids=tuple(scoped_paper_ids or ()),
            created_at=now,
        )
        chat_messages[sid].append(msg)
        return msg

    def _bundle(caller, ws_raw):
        ws = _require_ws(caller, ws_raw)
        return {
            "workspace": ws,
            "folders": [f for f in folders.values() if f.workspace_id == ws.workspace_id],
            "paper_states": [ps for ps in paper_states.values() if ps.workspace_id == ws.workspace_id],
            "milestones": [m for m in milestones.values() if m.workspace_id == ws.workspace_id],
            "chat_sessions": [s for s in chat_sessions.values() if s.workspace_id == ws.workspace_id],
        }

    monkeypatch.setattr(main, "get_owned_paper", lambda caller, pid: paper_identity.StoredPaperRecord(paper_id=paper_id, owner_id=owner_uuid, title="Owned Paper") if str(pid) == str(paper_id) else None)
    monkeypatch.setattr(main, "update_owned_workspace", _update_ws)
    monkeypatch.setattr(main, "delete_owned_workspace", _delete_ws)
    monkeypatch.setattr(main, "list_workspace_folders", lambda caller, ws_raw: [f for f in folders.values() if f.workspace_id == _require_ws(caller, ws_raw).workspace_id])
    monkeypatch.setattr(main, "create_workspace_folder", _create_folder)
    monkeypatch.setattr(main, "rename_workspace_folder", _rename_folder)
    monkeypatch.setattr(main, "delete_workspace_folder", _delete_folder)
    monkeypatch.setattr(main, "update_workspace_paper_state", _update_paper_state)
    monkeypatch.setattr(main, "list_workspace_milestones", lambda caller, ws_raw: [m for m in milestones.values() if m.workspace_id == _require_ws(caller, ws_raw).workspace_id])
    monkeypatch.setattr(main, "create_workspace_milestone", _create_milestone)
    monkeypatch.setattr(main, "update_workspace_milestone", _update_milestone)
    monkeypatch.setattr(main, "delete_workspace_milestone", _delete_milestone)
    monkeypatch.setattr(main, "list_workspace_chat_sessions", lambda caller, ws_raw: [s for s in chat_sessions.values() if s.workspace_id == _require_ws(caller, ws_raw).workspace_id])
    monkeypatch.setattr(main, "create_workspace_chat_session", _create_session)
    monkeypatch.setattr(main, "update_workspace_chat_session", lambda caller, ws_raw, sid_raw, **kw: chat_sessions[_uuid.UUID(str(sid_raw))])
    monkeypatch.setattr(main, "delete_workspace_chat_session", lambda caller, ws_raw, sid_raw: chat_sessions.pop(_uuid.UUID(str(sid_raw))))
    monkeypatch.setattr(main, "list_workspace_chat_messages", lambda caller, ws_raw, sid_raw: chat_messages.get(_uuid.UUID(str(sid_raw)), []))
    monkeypatch.setattr(main, "append_workspace_chat_message", _append_msg)
    monkeypatch.setattr(main, "get_workspace_organizer_bundle", _bundle)

    # Foreign workspace checks return 404
    assert client.get(f"/api/workspaces/{foreign_ws_id}/organizer").status_code == 404
    assert client.patch(f"/api/workspaces/{foreign_ws_id}", json={"notes": "Hijack"}).status_code == 404

    # Workspace PATCH & organizer bundle
    ws_patch = client.patch(f"/api/workspaces/{ws1_id}", json={"notes": "Saved cloud notes", "pinned": True, "color": "emerald"})
    assert ws_patch.status_code == 200
    assert ws_patch.json()["notes"] == "Saved cloud notes"
    assert ws_patch.json()["pinned"] is True

    # Folder validation & CRUD
    assert client.post(f"/api/workspaces/{ws1_id}/folders", json={"name": "Unfiled"}).status_code == 422
    assert client.post(f"/api/workspaces/{ws1_id}/folders", json={"name": "Core Literature"}).status_code == 409
    f_create = client.post(f"/api/workspaces/{ws1_id}/folders", json={"name": "Benchmarks"})
    assert f_create.status_code == 201
    new_fid = f_create.json()["id"]
    assert client.patch(f"/api/workspaces/{ws1_id}/folders/{new_fid}", json={"name": "Eval Benchmarks"}).status_code == 200

    # Paper reading status & safe folder delete (moves paper to Unfiled = folder_id None)
    ps_patch = client.patch(
        f"/api/workspaces/{ws1_id}/papers/{paper_id}",
        json={"reading_status": "completed", "notes": "Paper notes saved"},
    )
    assert ps_patch.status_code == 200
    assert ps_patch.json()["reading_status"] == "completed"
    assert client.delete(f"/api/workspaces/{ws1_id}/folders/{folder_id}").status_code == 200

    # Milestone CRUD
    m_res = client.post(f"/api/workspaces/{ws1_id}/milestones", json={"title": "Submit draft", "target_date": "2026-12-30"})
    assert m_res.status_code == 201
    assert client.patch(f"/api/workspaces/{ws1_id}/milestones/{ms_id}", json={"completed": True}).json()["completed"] is True

    # Chat session & messages
    s_res = client.post(f"/api/workspaces/{ws1_id}/chat/sessions", json={"title": "Graph Synthesis", "scoped_paper_ids": [str(paper_id)]})
    assert s_res.status_code == 201
    msg_res = client.post(
        f"/api/workspaces/{ws1_id}/chat/sessions/{session_id}/messages",
        json={"role": "assistant", "content": "Evidence response", "citations": [{"paper_id": str(paper_id)}], "related_concepts": ["RAG"]},
    )
    assert msg_res.status_code == 201
    assert len(client.get(f"/api/workspaces/{ws1_id}/chat/sessions/{session_id}/messages").json()["messages"]) == 1

    # Organizer bundle reflects persisted paper unfiled state, notes, milestone, and chat session
    bundle = client.get(f"/api/workspaces/{ws1_id}/organizer")
    assert bundle.status_code == 200
    bjson = bundle.json()
    assert bjson["workspace"]["notes"] == "Saved cloud notes"
    assert bjson["paper_states"][0]["folder_id"] is None
    assert bjson["paper_states"][0]["reading_status"] == "completed"
    assert len(bjson["milestones"]) == 1
    assert len(bjson["chat_sessions"]) == 1

    assert client.delete(f"/api/workspaces/{ws1_id}/milestones/{ms_id}").status_code == 200
    assert client.delete(f"/api/workspaces/{ws1_id}/chat/sessions/{session_id}").status_code == 200
    assert client.delete(f"/api/workspaces/{ws2_id}").status_code == 200


def test_paper_summary_and_graph_rebuild_enforce_ownership_and_return_results(signed_in_user, monkeypatch):
    paper_uuid = "11111111-2222-4333-8444-555555555555"
    monkeypatch.setattr(
        main,
        "_resolve_single_paper_for_caller",
        lambda caller, raw_id: paper_uuid if caller.user_id == TEST_USER_ID else (_ for _ in ()).throw(main.HTTPException(status_code=403, detail="Forbidden")),
    )
    monkeypatch.setattr(
        main,
        "summarize_paper_grounded",
        lambda uid, pid, mode="simple": {
            "paper_id": pid,
            "mode": mode,
            "answer_type": "grounded_generation",
            "summary": "Grounded summary [S1].",
            "key_findings": ["Finding [S1]."],
            "methodology": "Not reported in the selected source",
            "results_metrics": "Not reported in the selected source",
            "limitations": "Not reported in the selected source",
            "citations": [{"index": 1, "paper_id": pid, "chunk_id": f"{pid}#0", "page": 1, "supporting_passage": "Text"}],
            "rag_metadata": {"retrieved_count": 1, "invalid_citations_rejected": []},
        },
    )
    monkeypatch.setattr(
        main,
        "rebuild_graph_from_published_chunks",
        lambda uid, pid: {
            "paper_id": pid,
            "status": "ready",
            "vector_generation_id": "vgen-1",
            "graph_generation_id": "ggen-2",
            "entity_count": 4,
            "relationship_count": 3,
            "graph_diagnostics": {"extraction_coverage": "semantic_complete"},
            "message": "Knowledge graph rebuilt cleanly from published vector chunks with evidence-backed triples.",
        },
    )

    monkeypatch.setattr(main, "get_owned_paper", lambda *_: types.SimpleNamespace(access_type="private_upload"))
    assert client.post(f"/api/papers/{paper_uuid}/summary", json={"mode": "expert"}).status_code == 403
    assert client.post(f"/api/papers/{paper_uuid}/graph/rebuild").status_code == 403

    sum_res = client.post(f"/api/papers/{paper_uuid}/summary", json={"mode": "expert", "allow_private_ai": True})
    assert sum_res.status_code == 200
    assert sum_res.json()["citations"][0]["page"] == 1

    reb_res = client.post(f"/api/papers/{paper_uuid}/graph/rebuild", headers={"X-ResearchGraph-Private-AI-Consent": "allow-once"})
    assert reb_res.status_code == 200
    assert reb_res.json()["graph_generation_id"] == "ggen-2"

    # Cross-owner caller denied
    other_caller = main.AuthenticatedCaller(user_id=SPOOFED_USER_ID, access_token="other-token")
    main.app.dependency_overrides[main.get_authenticated_caller] = lambda: other_caller
    try:
        assert client.post(f"/api/papers/{paper_uuid}/summary", json={"mode": "simple"}).status_code == 403
        assert client.post(f"/api/papers/{paper_uuid}/graph/rebuild").status_code == 403
    finally:
        main.app.dependency_overrides.pop(main.get_authenticated_caller, None)
def test_compare_explicit_selection_duplicates_and_workspace_isolation(monkeypatch, signed_in_user):
    import uuid
    from backend import paper_identity

    ws_uuid = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
    p1 = uuid.UUID("11111111-1111-4111-8111-111111111111")
    p2 = uuid.UUID("22222222-2222-4222-8222-222222222222")
    p3 = uuid.UUID("33333333-3333-4333-8333-333333333333")
    outside_ws_paper = uuid.UUID("44444444-4444-4444-8444-444444444444")
    foreign_paper = uuid.UUID("99999999-9999-4999-8999-999999999999")
    owned_set = {str(p1), str(p2), str(p3), str(outside_ws_paper)}

    ws_rec = paper_identity.WorkspaceRecord(
        workspace_id=ws_uuid,
        owner_id=uuid.UUID(TEST_USER_ID),
        name="Compare Test WS",
        description="",
    )
    monkeypatch.setattr(
        main,
        "get_owned_workspace",
        lambda caller, wid: ws_rec if str(wid) == str(ws_uuid) else None,
    )
    monkeypatch.setattr(
        main,
        "list_workspace_paper_uuids",
        lambda caller, wid: (str(p1), str(p2), str(p3)),
    )
    monkeypatch.setattr(
        main,
        "get_owned_paper",
        lambda caller, pid: (
            paper_identity.StoredPaperRecord(
                paper_id=uuid.UUID(str(pid)),
                owner_id=uuid.UUID(TEST_USER_ID),
                title="Owned Paper",
            )
            if str(pid) in owned_set
            else None
        ),
    )
    monkeypatch.setattr(
        main,
        "lookup_paper_ids_by_identifiers",
        lambda caller, identifiers: (
            paper_identity.PaperLookupResult(paper_id=p1, identifiers=tuple(identifiers), matched_identifiers=tuple(identifiers))
            if identifiers and identifiers[0].identifier_type == "doi" and identifiers[0].normalized_value == "10.1000/paper-one"
            else None
        ),
    )
    captured: list[list[str]] = []
    monkeypatch.setattr(
        main,
        "run_compare_papers",
        lambda owner_id, pids, focus_question=None, include_synthesis=True: (
            captured.append(list(pids))
            or {
                "answer_type": "retrieval_only",
                "paper_ids": list(pids),
                "papers": [],
                "matrix": {},
                "summary": {"recommendation": "ok", "key_conflicts": "", "connections_narrative": ""},
                "shared_connections": [],
                "connections_graph": {"nodes": [], "edges": [], "indexed": False, "graph_consistent": True},
                "citations": [],
                "graph_evidence": [],
            }
        ),
    )

    # 1. Comparing two distinct authorized papers succeeds
    ok = client.post("/api/compare", json={"paper_ids": [str(p1), str(p2)]})
    assert ok.status_code == 200
    assert ok.json()["paper_ids"] == [str(p1), str(p2)]

    # 2. Duplicate canonical IDs return HTTP 409
    dup_uuid = client.post("/api/compare", json={"paper_ids": [str(p1), str(p1)]})
    assert dup_uuid.status_code == 409
    assert "selected more than once" in dup_uuid.json()["detail"].lower()

    # 3. Two different aliases resolving to the same canonical paper return HTTP 409
    dup_alias = client.post("/api/compare", json={"paper_ids": [str(p1), "https://doi.org/10.1000/PAPER-ONE"]})
    assert dup_alias.status_code == 409
    assert "selected more than once" in dup_alias.json()["detail"].lower()

    # 4. Workspace comparison uses ONLY explicitly selected IDs, NOT all 3 workspace papers
    ws_ok = client.post(
        "/api/compare",
        json={"workspace_id": str(ws_uuid), "paper_ids": [str(p1), str(p3)]},
    )
    assert ws_ok.status_code == 200
    assert ws_ok.json()["paper_ids"] == [str(p1), str(p3)]
    assert captured[-1] == [str(p1), str(p3)]

    # 5. Papers outside the specified workspace are rejected with HTTP 403
    out_ws = client.post(
        "/api/compare",
        json={"workspace_id": str(ws_uuid), "paper_ids": [str(p1), str(outside_ws_paper)]},
    )
    assert out_ws.status_code == 403

    # 6. Cross-user paper access remains rejected with HTTP 404
    cross_user = client.post("/api/compare", json={"paper_ids": [str(p1), str(foreign_paper)]})
    assert cross_user.status_code == 404

    # 7. Ten-paper maximum remains enforced with HTTP 422
    eleven = [f"{i:08x}-0000-4000-8000-000000000000" for i in range(1, 12)]
    too_many = client.post("/api/compare", json={"paper_ids": eleven})
    assert too_many.status_code == 422
def test_research_session_ask_persists_user_and_assistant_on_success_and_error(monkeypatch, signed_in_user):
    import uuid
    from fastapi import HTTPException

    session_id = str(uuid.UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc"))
    ws_id = str(uuid.UUID("dddddddd-dddd-4ddd-8ddd-dddddddddddd"))
    stored_messages: list[dict] = []

    session_row = {
        "id": session_id,
        "owner_id": TEST_USER_ID,
        "title": "New Research Session",
        "scope_mode": "workspace",
        "workspace_id": ws_id,
        "scoped_paper_ids": [],
        "pinned": False,
        "created_at": "2026-12-19T10:00:00Z",
        "updated_at": "2026-12-19T10:00:00Z",
    }

    monkeypatch.setattr(
        main,
        "get_research_chat_session",
        lambda caller, sid: session_row if sid == session_id else None,
    )
    monkeypatch.setattr(
        main,
        "append_research_chat_message",
        lambda caller, sid, values: (
            stored_messages.append({
                "id": f"msg-{len(stored_messages) + 1}",
                "session_id": sid,
                "created_at": "2026-12-19T10:00:01Z",
                **values,
            })
            or stored_messages[-1]
        ),
    )
    monkeypatch.setattr(
        main,
        "mutate_research_chat_session",
        lambda caller, *, session_id, values: {**session_row, **values},
    )
    monkeypatch.setattr(main, "_record_activity_after_success", lambda caller, payload: None)

    # 1. Foreign/missing session still fails closed with 404 without writing any messages
    assert client.post(
        "/api/research/sessions/00000000-0000-4000-8000-000000009999/ask",
        json={"question": "Should be rejected"},
    ).status_code == 404
    assert stored_messages == []

    # 2. Successful retrieval persists both user and assistant messages
    monkeypatch.setattr(
        main,
        "rag",
        lambda req, caller: {
            "answer": "Two papers are in your workspace.",
            "answer_type": "grounded_generation",
            "citations": [],
            "graph_evidence": [],
            "shared_entities": ["GraphRAG"],
        },
    )
    ok = client.post(
        f"/api/research/sessions/{session_id}/ask",
        json={"question": "How many papers are in my workspace?"},
    )
    assert ok.status_code == 200
    assert len(stored_messages) == 2
    assert stored_messages[0]["role"] == "user"
    assert stored_messages[1]["role"] == "assistant"
    assert stored_messages[1]["answer_type"] == "grounded_generation"

    # 3. Failed retrieval (HTTPException) preserves user message AND persists assistant error message
    stored_messages.clear()
    def _fail_retrieval(req, caller):
        raise HTTPException(
            status_code=503,
            detail="Vector retrieval failed. Confirm Supabase PostgreSQL pgvector is available.",
        )
    monkeypatch.setattr(main, "rag", _fail_retrieval)
    fail_res = client.post(
        f"/api/research/sessions/{session_id}/ask",
        json={"question": "Explain RAG failures"},
    )
    assert fail_res.status_code == 503
    assert len(stored_messages) == 2
    assert stored_messages[0]["role"] == "user"
    assert stored_messages[0]["content"] == "Explain RAG failures"
    assert stored_messages[1]["role"] == "assistant"
    assert stored_messages[1]["answer_type"] == "error"
    assert "retrieve" in stored_messages[1]["content"].lower()

    # 4. Unexpected exception produces a safe user-facing response and persists error message
    stored_messages.clear()
    def _boom(req, caller):
        raise RuntimeError("postgresql://secret:password@internal-host/db")
    monkeypatch.setattr(main, "rag", _boom)
    boom_res = client.post(
        f"/api/research/sessions/{session_id}/ask",
        json={"question": "Trigger unexpected failure"},
    )
    assert boom_res.status_code == 503
    assert "secret" not in boom_res.json()["detail"].lower()
    assert "password" not in boom_res.json()["detail"].lower()
    assert len(stored_messages) == 2
    assert stored_messages[0]["role"] == "user"
    assert stored_messages[1]["role"] == "assistant"
    assert stored_messages[1]["answer_type"] == "error"
    assert "password" not in stored_messages[1]["content"].lower()
    assert "secret" not in stored_messages[1]["content"].lower()


@pytest.mark.parametrize("route,payload", [
    ("/api/rag/query", {"question": "What does the paper report?", "scope_mode": "selected"}),
    ("/api/literature-review", {"topic": "Evaluate results"}),
    ("/api/compare", {"include_synthesis": True}),
])
def test_corpus_generation_requires_private_consent(monkeypatch, signed_in_user, route, payload):
    ids = ["11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"]
    monkeypatch.setattr(main, "_resolve_scope_paper_ids_for_caller", lambda *a, **kw: ids)
    monkeypatch.setattr(main, "_resolve_compare_paper_ids_for_caller", lambda *a, **kw: ids)
    monkeypatch.setattr(main, "get_owned_paper", lambda *_: types.SimpleNamespace(access_type="private_upload"))
    monkeypatch.setattr(main, "_load_authorized_paper_metadata", lambda *a: [
        {"title": "Private paper", "paper_id": pid, "access_type": "private_upload"} for pid in ids
    ])
    def unexpected(*a, **kw):
        pytest.fail("Missing consent reached a provider-backed operation")
    for name in ("query_research", "generate_literature_review", "run_compare_papers", "GeminiProvider"):
        monkeypatch.setattr(main, name, unexpected)
    assert client.post(route, json={**payload, "paper_ids": ids}).status_code == 403
    assert client.post(route, json={**payload, "paper_ids": ids, "allow_private_ai": "true"}).status_code == 422


def test_deliverable_save_rejects_changed_original_scope(monkeypatch, signed_in_user):
    ids = ["11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"]
    monkeypatch.setattr(main, "_resolve_scope_paper_ids_for_caller", lambda *a, **kw: ids[:1])
    monkeypatch.setattr(main, "create_workflow_deliverable", lambda **kw: pytest.fail("Partial scope was saved"))
    result = client.post("/api/workflows/deliverables", json={
        "workflow_type": "literature_review", "title": "Saved review",
        "workspace_id": "33333333-3333-4333-8333-333333333333",
        "paper_ids": ids, "citations": [{"paper_id": ids[1]}],
    })
    assert result.status_code == 409
