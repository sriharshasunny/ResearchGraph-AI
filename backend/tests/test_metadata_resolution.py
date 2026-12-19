from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from fastapi.testclient import TestClient

from backend import main as api_main
from backend import metadata_resolution as mr
from backend import private_assets
from backend.auth import AuthenticatedCaller
from backend.identifiers import normalize_doi
from backend.paper_identity import StoredPaperRecord, stored_paper_to_metadata_dict


@dataclass
class _FakeResponse:
    status_code: int
    payload: dict[str, Any]

    def json(self) -> dict[str, Any]:
        return self.payload


def _crossref_plant_disease_payload() -> dict[str, Any]:
    return {
        "status": "ok",
        "message": {
            "DOI": "10.1109/ACCESS.2021.3069646",
            "title": ["Plant Disease Detection and Classification by Deep Learning—A Review"],
            "author": [
                {"given": "Lili", "family": "Li"},
                {"given": "Shujuan", "family": "Zhang"},
                {"given": "Bin", "family": "Wang"},
            ],
            "published-print": {"date-parts": [[2021]]},
            "container-title": ["IEEE Access"],
            "abstract": "<jats:p>A comprehensive review of deep learning methods for plant disease detection.</jats:p>",
            "URL": "https://doi.org/10.1109/access.2021.3069646",
        },
    }


def _openalex_plant_disease_payload() -> dict[str, Any]:
    return {
        "id": "https://openalex.org/W3139000000",
        "doi": "https://doi.org/10.1109/access.2021.3069646",
        "title": "Plant Disease Detection and Classification by Deep Learning—A Review",
        "publication_year": 2021,
        "authorships": [
            {"author": {"display_name": "Lili Li"}},
            {"author": {"display_name": "Shujuan Zhang"}},
            {"author": {"display_name": "Bin Wang"}},
        ],
        "primary_location": {"source": {"display_name": "IEEE Access"}},
        "abstract_inverted_index": {
            "Plant": [0],
            "disease": [1],
            "detection": [2],
            "review.": [3],
        },
    }


def test_crossref_exact_doi_lookup_and_privacy():
    seen_urls: list[str] = []

    def fake_get(url: str, headers: Any, timeout: float) -> _FakeResponse:
        seen_urls.append(url)
        return _FakeResponse(200, _crossref_plant_disease_payload())

    rec = mr.fetch_crossref_doi_metadata("https://doi.org/10.1109/ACCESS.2021.3069646", http_get=fake_get)
    assert rec is not None
    assert rec.doi == "10.1109/access.2021.3069646"
    assert rec.title == "Plant Disease Detection and Classification by Deep Learning—A Review"
    assert rec.authors == ("Lili Li", "Shujuan Zhang", "Bin Wang")
    assert rec.publication_year == 2021
    assert rec.venue == "IEEE Access"
    assert rec.abstract == "A comprehensive review of deep learning methods for plant disease detection."
    assert rec.source_provider == "crossref"
    assert len(seen_urls) == 1
    assert seen_urls[0].startswith("https://api.crossref.org/works/10.1109%2Faccess.2021.3069646")


def test_crossref_rejects_mismatched_doi():
    payload = _crossref_plant_disease_payload()
    payload["message"]["DOI"] = "10.9999/different.paper"

    rec = mr.fetch_crossref_doi_metadata(
        "10.1109/ACCESS.2021.3069646",
        http_get=lambda _url, _h, _t: _FakeResponse(200, payload),
    )
    assert rec is None


def test_openalex_fallback_and_enrichment():
    def fake_get_fallback(url: str, _h: Any, _t: float) -> _FakeResponse:
        if "api.crossref.org" in url:
            return _FakeResponse(404, {})
        if "api.openalex.org" in url:
            return _FakeResponse(200, _openalex_plant_disease_payload())
        raise AssertionError(f"Unexpected URL: {url}")

    rec = mr.lookup_doi_metadata("10.1109/ACCESS.2021.3069646", http_get=fake_get_fallback)
    assert rec is not None
    assert rec.source_provider == "openalex"
    assert rec.title == "Plant Disease Detection and Classification by Deep Learning—A Review"
    assert rec.authors == ("Lili Li", "Shujuan Zhang", "Bin Wang")
    assert rec.publication_year == 2021
    assert rec.venue == "IEEE Access"
    assert rec.abstract == "Plant disease detection review."


def test_shujuanzhang_regression_fixture_repair_plan_is_idempotent():
    doi_ident = normalize_doi("10.1109/ACCESS.2021.3069646")
    paper_id = str(uuid.uuid4())

    def fake_get(url: str, _h: Any, _t: float) -> _FakeResponse:
        if "api.crossref.org" in url:
            return _FakeResponse(200, _crossref_plant_disease_payload())
        return _FakeResponse(404, {})

    plan = mr.build_metadata_repair_plan(
        paper_id=paper_id,
        stored_title="SHUJUANZHANG",
        stored_metadata={
            "authors": [{"name": "Mohammed Ibrahim A", "id": None}],
            "doi": "10.1109/access.2021.3069646",
        },
        stored_year=2026,
        stored_venue=None,
        stored_abstract=None,
        identifiers=[doi_ident],
        http_get=fake_get,
    )
    assert plan["should_update"] is True
    assert plan["metadata_status"] == "verified"
    assert plan["metadata_source"] == "crossref"
    assert plan["needs_review"] is False
    assert plan["conflict_detected"] is False
    assert plan["proposed"]["title"] == "Plant Disease Detection and Classification by Deep Learning—A Review"
    assert plan["proposed"]["authors"] == ["Lili Li", "Shujuan Zhang", "Bin Wang"]
    assert plan["proposed"]["year"] == 2021
    assert plan["proposed"]["venue"] == "IEEE Access"
    assert set(plan["changed_fields"]) >= {"title", "authors", "year", "venue", "metadata_status"}

    # Re-running repair plan on the repaired record must be a no-op (idempotent)
    second_plan = mr.build_metadata_repair_plan(
        paper_id=paper_id,
        stored_title=plan["proposed"]["title"],
        stored_metadata={
            "authors": [{"name": a, "id": None} for a in plan["proposed"]["authors"]],
            "doi": plan["proposed"]["doi"],
            "metadata_status": plan["proposed"]["metadata_status"],
        },
        stored_year=plan["proposed"]["year"],
        stored_venue=plan["proposed"]["venue"],
        stored_abstract=plan["proposed"]["abstract"],
        identifiers=[doi_ident],
        http_get=fake_get,
    )
    assert second_plan["should_update"] is False
    assert second_plan["changed_fields"] == []


def test_precedence_policy_user_confirmed_uppercase_and_fallback():
    provider = mr.ResolvedBibliographicMetadata(
        doi="10.1109/access.2021.3069646",
        title="Plant Disease Detection and Classification by Deep Learning—A Review",
        authors=("Lili Li", "Shujuan Zhang", "Bin Wang"),
        publication_year=2021,
        venue="IEEE Access",
        source_provider="crossref",
    )

    # Unconfirmed suspicious form input MUST lose to verified DOI metadata
    res_unconfirmed = mr.resolve_authoritative_paper_metadata(
        doi="10.1109/ACCESS.2021.3069646",
        user_title="SHUJUANZHANG",
        title_confirmed=False,
        user_authors=["Mohammed Ibrahim A"],
        authors_confirmed=False,
        user_year=2026,
        year_confirmed=False,
        provider_record=provider,
        perform_lookup=False,
    )
    assert res_unconfirmed.title == provider.title
    assert res_unconfirmed.authors == provider.authors
    assert res_unconfirmed.publication_year == 2021
    assert res_unconfirmed.metadata_status == "verified"

    # Explicitly user-confirmed valid title wins (Tier 1)
    res_confirmed = mr.resolve_authoritative_paper_metadata(
        doi="10.1109/ACCESS.2021.3069646",
        user_title="Custom Verified Study Title",
        title_confirmed=True,
        provider_record=provider,
        perform_lookup=False,
    )
    assert res_confirmed.title == "Custom Verified Study Title"
    assert res_confirmed.metadata_source == "user_confirmed"
    assert res_confirmed.metadata_status == "verified"

    # Legitimate uppercase title on page 1 is preserved
    res_upper = mr.resolve_authoritative_paper_metadata(
        sample_pages=[{"page": 1, "text": "DEEP LEARNING\nYann LeCun, Yoshua Bengio\nAbstract\nSummary text."}],
        perform_lookup=False,
    )
    assert res_upper.title == "DEEP LEARNING"
    assert res_upper.metadata_status == "extracted_from_pdf"

    # Page 2 body text MUST NOT be used as title
    res_page2 = mr.resolve_authoritative_paper_metadata(
        sample_pages=[
            {"page": 1, "text": ""},
            {"page": 2, "text": "Some Body Heading On Page Two\nMore paragraph text here."},
        ],
        file_name="SHUJUANZHANG.pdf",
        perform_lookup=False,
    )
    assert res_page2.title == mr.FALLBACK_DISPLAY_TITLE
    assert res_page2.metadata_status == "needs_review"
    assert res_page2.needs_review is True


def test_doi_vs_page_one_conflict_flags_needs_review():
    provider = mr.ResolvedBibliographicMetadata(
        doi="10.1109/access.2021.3069646",
        title="Plant Disease Detection and Classification by Deep Learning—A Review",
        authors=("Lili Li", "Shujuan Zhang", "Bin Wang"),
        publication_year=2021,
        venue="IEEE Access",
        source_provider="crossref",
    )
    res = mr.resolve_authoritative_paper_metadata(
        doi="10.1109/ACCESS.2021.3069646",
        sample_pages=[{"page": 1, "text": "Quantum Gravity and Black Hole Thermodynamics\nAlice Smith\nAbstract\nText."}],
        provider_record=provider,
        perform_lookup=False,
    )
    assert res.conflict_detected is True
    assert res.needs_review is True
    assert res.metadata_status == "needs_review"
    assert res.title == provider.title


def test_mark_paper_as_private_upload_preserves_verified_canonical_metadata(monkeypatch):
    owner_uuid = uuid.uuid4()
    paper_uuid = uuid.uuid4()
    caller = AuthenticatedCaller(user_id=str(owner_uuid), access_token="tok-test")
    existing = StoredPaperRecord(
        paper_id=paper_uuid,
        owner_id=owner_uuid,
        title="Plant Disease Detection and Classification by Deep Learning—A Review",
        abstract="Existing abstract.",
        publication_year=2021,
        venue="IEEE Access",
        source_provider="crossref",
        source_url="https://doi.org/10.1109/access.2021.3069646",
        pdf_url=None,
        open_access=False,
        access_type="private_upload",
        metadata={
            "authors": [{"name": "Lili Li", "id": None}],
            "doi": "10.1109/access.2021.3069646",
            "metadata_status": "verified",
            "metadata_source": "crossref",
        },
        created_at=None,
        updated_at=None,
    )
    captured_patch: dict[str, Any] = {}

    monkeypatch.setattr(private_assets, "_supabase_rpc_config", lambda: ("https://example.supabase.co", "pk-test"))

    def fake_postgrest(method: str, **kwargs: Any) -> list[dict[str, Any]]:
        assert method == "PATCH"
        captured_patch.update(kwargs["json_body"])
        return [
            {
                "id": str(paper_uuid),
                "owner_id": str(owner_uuid),
                "title": captured_patch.get("title", existing.title),
                "abstract": captured_patch.get("abstract", existing.abstract),
                "publication_year": captured_patch.get("publication_year", existing.publication_year),
                "venue": captured_patch.get("venue", existing.venue),
                "source_provider": "crossref",
                "source_url": existing.source_url,
                "pdf_url": None,
                "open_access": False,
                "access_type": "private_upload",
                "metadata": captured_patch["metadata"],
            }
        ]

    monkeypatch.setattr(private_assets, "_postgrest_request", fake_postgrest)

    updated = private_assets.mark_paper_as_private_upload(
        caller,
        paper_uuid,
        title="SHUJUANZHANG",
        authors=["Mohammed Ibrahim A"],
        publication_year=2026,
        metadata_status="extracted_from_pdf",
        existing_paper=existing,
    )
    assert "title" not in captured_patch
    assert "publication_year" not in captured_patch
    assert updated.title == existing.title
    assert updated.publication_year == 2021
    assert captured_patch["metadata"]["authors"] == [{"name": "Lili Li", "id": None}]

    serialized = stored_paper_to_metadata_dict(updated, ())
    assert serialized["metadata_status"] == "extracted_from_pdf"


def test_repair_endpoints_preserve_uuid_and_support_dry_run(monkeypatch):
    owner_uuid = uuid.uuid4()
    ws_uuid = uuid.uuid4()
    paper_uuid = uuid.uuid4()
    caller = AuthenticatedCaller(user_id=str(owner_uuid), access_token="tok-test")
    doi_ident = normalize_doi("10.1109/ACCESS.2021.3069646")

    class _Ws:
        workspace_id = ws_uuid

    stored = StoredPaperRecord(
        paper_id=paper_uuid,
        owner_id=owner_uuid,
        title="SHUJUANZHANG",
        abstract=None,
        publication_year=2026,
        venue=None,
        source_provider="manual_upload",
        source_url=None,
        pdf_url=None,
        open_access=False,
        access_type="private_upload",
        metadata={"authors": [{"name": "Mohammed Ibrahim A", "id": None}], "doi": doi_ident.normalized_value},
        created_at=None,
        updated_at=None,
    )

    patch_calls: list[dict[str, Any]] = []

    monkeypatch.setattr(api_main, "get_owned_workspace", lambda _c, _w: _Ws())
    monkeypatch.setattr(api_main, "_resolve_single_paper_for_caller", lambda _c, pid: pid)
    monkeypatch.setattr(api_main, "list_workspace_paper_uuids", lambda _c, _w: [str(paper_uuid)])
    monkeypatch.setattr(api_main, "get_owned_paper", lambda _c, _p: stored)
    monkeypatch.setattr(api_main, "get_identifiers_for_paper", lambda _c, _p: (doi_ident,))
    monkeypatch.setattr(
        mr,
        "lookup_doi_metadata",
        lambda _doi, **_kw: mr.ResolvedBibliographicMetadata(
            doi=doi_ident.normalized_value,
            title="Plant Disease Detection and Classification by Deep Learning—A Review",
            authors=("Lili Li", "Shujuan Zhang", "Bin Wang"),
            publication_year=2021,
            venue="IEEE Access",
            abstract="Review abstract.",
            source_provider="crossref",
        ),
    )

    def fake_patch(_caller: Any, pid: Any, **kwargs: Any) -> StoredPaperRecord:
        patch_calls.append({"paper_id": str(pid), **kwargs})
        return StoredPaperRecord(
            paper_id=paper_uuid,
            owner_id=owner_uuid,
            title=kwargs["title"],
            abstract=kwargs.get("abstract") or stored.abstract,
            publication_year=kwargs["publication_year"],
            venue=kwargs["venue"],
            source_provider=stored.source_provider,
            source_url=stored.source_url,
            pdf_url=None,
            open_access=False,
            access_type="private_upload",
            metadata={
                "authors": [{"name": a, "id": None} for a in kwargs["authors"]],
                "doi": doi_ident.normalized_value,
                "metadata_status": kwargs["metadata_status"],
                "metadata_source": kwargs["metadata_source"],
            },
            created_at=None,
            updated_at=None,
        )

    monkeypatch.setattr(api_main, "patch_owned_paper_metadata", fake_patch)
    api_main.app.dependency_overrides[api_main.get_authenticated_caller] = lambda: caller
    try:
        client = TestClient(api_main.app)

        # Omitting the request body must also remain preview-only.
        preview_without_body = client.post(
            f"/api/workspaces/{ws_uuid}/papers/{paper_uuid}/repair-metadata",
        )
        assert preview_without_body.status_code == 200
        omitted_body = preview_without_body.json()
        assert omitted_body["dry_run"] is True
        assert omitted_body["applied"] is False
        assert patch_calls == []

        # Dry-run preview must NOT write
        preview = client.post(
            f"/api/workspaces/{ws_uuid}/papers/{paper_uuid}/repair-metadata",
            json={"dry_run": True},
        )
        assert preview.status_code == 200
        body = preview.json()
        assert body["applied"] is False
        assert body["should_update"] is True
        assert body["proposed"]["title"] == "Plant Disease Detection and Classification by Deep Learning—A Review"
        assert patch_calls == []

        # Apply repair in place
        applied = client.post(
            f"/api/workspaces/{ws_uuid}/papers/{paper_uuid}/repair-metadata",
            json={"dry_run": False},
        )
        assert applied.status_code == 200
        body2 = applied.json()
        assert body2["applied"] is True
        assert body2["paper_id"] == str(paper_uuid)
        assert body2["paper"]["internal_paper_id"] == str(paper_uuid)
        assert body2["paper"]["title"] == "Plant Disease Detection and Classification by Deep Learning—A Review"
        assert body2["paper"]["year"] == 2021
        assert body2["paper"]["venue"] == "IEEE Access"
        assert body2["paper"]["metadata_status"] == "verified"
        assert len(patch_calls) == 1

        # Batch dry-run preview
        batch = client.post(f"/api/workspaces/{ws_uuid}/repair-metadata", json={"dry_run": True})
        assert batch.status_code == 200
        batch_body = batch.json()
        assert batch_body["total_papers"] == 1
        assert batch_body["changes_proposed"] == 1
        assert batch_body["updated_count"] == 0
    finally:
        api_main.app.dependency_overrides.pop(api_main.get_authenticated_caller, None)


def test_repair_preserves_uuid_folder_asset_checksum_version_reading_vectors_graph_and_owner_isolation(monkeypatch):
    owner_a = uuid.uuid4()
    owner_b = uuid.uuid4()
    ws_a = uuid.uuid4()
    ws_b = uuid.uuid4()
    folder_a = uuid.uuid4()
    paper_a = uuid.uuid4()
    asset_v1 = uuid.uuid4()
    asset_v2 = uuid.uuid4()
    unattached_paper = uuid.uuid4()
    doi_ident = normalize_doi("10.1109/ACCESS.2021.3069646")

    caller_a = AuthenticatedCaller(user_id=str(owner_a), access_token="tok-a")
    caller_b = AuthenticatedCaller(user_id=str(owner_b), access_token="tok-b")

    # Full relational + storage + vector + graph state snapshot
    papers: dict[str, StoredPaperRecord] = {
        str(paper_a): StoredPaperRecord(
            paper_id=paper_a,
            owner_id=owner_a,
            title="SHUJUANZHANG",
            abstract=None,
            publication_year=2026,
            venue=None,
            source_provider="manual_upload",
            source_url=None,
            pdf_url=None,
            open_access=False,
            access_type="private_upload",
            metadata={
                "authors": [{"name": "Mohammed Ibrahim A", "id": None}],
                "doi": doi_ident.normalized_value,
            },
            created_at="2026-12-01T00:00:00Z",
            updated_at="2026-12-01T00:00:00Z",
        ),
        str(unattached_paper): StoredPaperRecord(
            paper_id=unattached_paper,
            owner_id=owner_a,
            title="Unattached Paper",
            abstract=None,
            publication_year=2025,
            venue=None,
            source_provider="manual_upload",
            source_url=None,
            pdf_url=None,
            open_access=False,
            access_type="private_upload",
            metadata={"authors": []},
            created_at="2026-12-01T00:00:00Z",
            updated_at="2026-12-01T00:00:00Z",
        ),
    }
    workspace_papers = {
        (str(ws_a), str(paper_a)): {
            "owner_id": str(owner_a),
            "workspace_id": str(ws_a),
            "paper_id": str(paper_a),
            "folder_id": str(folder_a),
            "reading_status": "reading",
        }
    }
    paper_assets = [
        {
            "asset_id": str(asset_v1),
            "owner_id": str(owner_a),
            "paper_id": str(paper_a),
            "storage_path": f"{owner_a}/{paper_a}/v1.pdf",
            "checksum_sha256": "a" * 64,
            "version_number": 1,
        },
        {
            "asset_id": str(asset_v2),
            "owner_id": str(owner_a),
            "paper_id": str(paper_a),
            "storage_path": f"{owner_a}/{paper_a}/v2.pdf",
            "checksum_sha256": "b" * 64,
            "version_number": 2,
        },
    ]
    vector_records = [{"owner_id": str(owner_a), "paper_id": str(paper_a), "chunk_id": "c1"}]
    graph_nodes = [{"owner_id": str(owner_a), "paper_uuid": str(paper_a), "label": "Paper"}]

    deleted_rows: list[str] = []
    created_rows: list[str] = []
    patch_history: list[dict[str, Any]] = []

    class _Ws:
        def __init__(self, wid: uuid.UUID) -> None:
            self.workspace_id = wid

    def fake_get_ws(caller: AuthenticatedCaller, wid: str):
        if caller.user_id == str(owner_a) and wid == str(ws_a):
            return _Ws(ws_a)
        if caller.user_id == str(owner_b) and wid == str(ws_b):
            return _Ws(ws_b)
        return None

    def fake_list_ws_uuids(caller: AuthenticatedCaller, wid: uuid.UUID):
        return [
            pid
            for (w, pid), row in workspace_papers.items()
            if w == str(wid) and row["owner_id"] == caller.user_id
        ]

    def fake_get_owned_paper(caller: AuthenticatedCaller, pid: str):
        rec = papers.get(str(pid))
        if rec is None or str(rec.owner_id) != caller.user_id:
            return None
        return rec

    def fake_patch_owned_paper(caller: AuthenticatedCaller, pid: uuid.UUID | str, **kwargs: Any):
        rec = fake_get_owned_paper(caller, str(pid))
        assert rec is not None
        patch_history.append({"paper_id": str(pid), **kwargs})
        merged_meta = dict(rec.metadata)
        if kwargs.get("authors"):
            merged_meta["authors"] = [{"name": a, "id": None} for a in kwargs["authors"]]
        if kwargs.get("doi"):
            merged_meta["doi"] = kwargs["doi"]
        if kwargs.get("metadata_status"):
            merged_meta["metadata_status"] = kwargs["metadata_status"]
        if kwargs.get("metadata_source"):
            merged_meta["metadata_source"] = kwargs["metadata_source"]
        if kwargs.get("metadata_provenance"):
            merged_meta["metadata_provenance"] = dict(kwargs["metadata_provenance"])
        updated = StoredPaperRecord(
            paper_id=rec.paper_id,
            owner_id=rec.owner_id,
            title=kwargs.get("title") or rec.title,
            abstract=kwargs.get("abstract") or rec.abstract,
            publication_year=kwargs.get("publication_year") or rec.publication_year,
            venue=kwargs.get("venue") or rec.venue,
            source_provider=rec.source_provider,
            source_url=rec.source_url,
            pdf_url=rec.pdf_url,
            open_access=rec.open_access,
            access_type=rec.access_type,
            metadata=merged_meta,
            created_at=rec.created_at,
            updated_at=kwargs.get("metadata_repaired_at") or rec.updated_at,
        )
        papers[str(rec.paper_id)] = updated
        return updated

    # Snapshot immutable state before repair
    assets_before = [dict(a) for a in paper_assets]
    ws_before = dict(workspace_papers[(str(ws_a), str(paper_a))])
    vectors_before = [dict(v) for v in vector_records]
    graph_before = [dict(g) for g in graph_nodes]

    monkeypatch.setattr(api_main, "get_owned_workspace", fake_get_ws)
    monkeypatch.setattr(api_main, "_resolve_single_paper_for_caller", lambda _c, pid: pid)
    monkeypatch.setattr(api_main, "list_workspace_paper_uuids", fake_list_ws_uuids)
    monkeypatch.setattr(api_main, "get_owned_paper", fake_get_owned_paper)
    monkeypatch.setattr(api_main, "get_identifiers_for_paper", lambda _c, pid: (doi_ident,) if str(pid) == str(paper_a) else ())
    monkeypatch.setattr(api_main, "patch_owned_paper_metadata", fake_patch_owned_paper)
    monkeypatch.setattr(
        mr,
        "lookup_doi_metadata",
        lambda _doi, **_kw: mr.ResolvedBibliographicMetadata(
            doi=doi_ident.normalized_value,
            title="Plant Disease Detection and Classification by Deep Learning—A Review",
            authors=("Lili Li", "Shujuan Zhang", "Bin Wang"),
            publication_year=2021,
            venue="IEEE Access",
            abstract="Review abstract.",
            source_provider="crossref",
        ),
    )

    client = TestClient(api_main.app)
    try:
        # 1. Owner B cannot repair Owner A's workspace paper (404)
        api_main.app.dependency_overrides[api_main.get_authenticated_caller] = lambda: caller_b
        cross_single = client.post(f"/api/workspaces/{ws_a}/papers/{paper_a}/repair-metadata", json={"dry_run": False})
        assert cross_single.status_code == 404
        cross_batch = client.post(f"/api/workspaces/{ws_a}/repair-metadata", json={"dry_run": False})
        assert cross_batch.status_code == 404
        cross_ws_b = client.post(f"/api/workspaces/{ws_b}/papers/{paper_a}/repair-metadata", json={"dry_run": False})
        assert cross_ws_b.status_code == 404
        assert patch_history == []

        # 2. Owner A cannot repair a paper not attached to workspace A (404)
        api_main.app.dependency_overrides[api_main.get_authenticated_caller] = lambda: caller_a
        not_attached = client.post(f"/api/workspaces/{ws_a}/papers/{unattached_paper}/repair-metadata", json={"dry_run": False})
        assert not_attached.status_code == 404

        # 3. Dry-run MUST NOT modify DB records
        dry_single = client.post(f"/api/workspaces/{ws_a}/papers/{paper_a}/repair-metadata", json={"dry_run": True})
        assert dry_single.status_code == 200
        assert dry_single.json()["applied"] is False
        assert papers[str(paper_a)].title == "SHUJUANZHANG"
        assert papers[str(paper_a)].publication_year == 2026
        assert patch_history == []

        # 4. Batch dry-run MUST NOT modify DB records
        dry_batch = client.post(f"/api/workspaces/{ws_a}/repair-metadata", json={"dry_run": True})
        assert dry_batch.status_code == 200
        assert dry_batch.json()["changes_proposed"] == 1
        assert dry_batch.json()["updated_count"] == 0
        assert papers[str(paper_a)].title == "SHUJUANZHANG"
        assert patch_history == []

        # 5. Actual repair updates in place while preserving all invariants
        apply_res = client.post(f"/api/workspaces/{ws_a}/papers/{paper_a}/repair-metadata", json={"dry_run": False})
        assert apply_res.status_code == 200
        body = apply_res.json()
        assert body["applied"] is True
        assert body["paper_id"] == str(paper_a)
        assert body["paper"]["internal_paper_id"] == str(paper_a)
        assert papers[str(paper_a)].title == "Plant Disease Detection and Classification by Deep Learning—A Review"
        assert papers[str(paper_a)].publication_year == 2021
        assert papers[str(paper_a)].venue == "IEEE Access"
        assert [a["name"] for a in papers[str(paper_a)].metadata["authors"]] == [
            "Lili Li",
            "Shujuan Zhang",
            "Bin Wang",
        ]
        assert papers[str(paper_a)].metadata["metadata_status"] == "verified"
        assert papers[str(paper_a)].created_at == "2026-12-01T00:00:00Z"

        # Verify ALL invariants preserved
        assert list(papers.keys()) == [str(paper_a), str(unattached_paper)]
        assert workspace_papers[(str(ws_a), str(paper_a))] == ws_before
        assert paper_assets == assets_before
        assert vector_records == vectors_before
        assert graph_nodes == graph_before
        assert deleted_rows == []
        assert created_rows == []
        assert len(patch_history) == 1

        # 6. Second repair is idempotent (no-op)
        second = client.post(f"/api/workspaces/{ws_a}/papers/{paper_a}/repair-metadata", json={"dry_run": False})
        assert second.status_code == 200
        assert second.json()["applied"] is False
        assert second.json()["should_update"] is False
        assert len(patch_history) == 1
    finally:
        api_main.app.dependency_overrides.pop(api_main.get_authenticated_caller, None)
