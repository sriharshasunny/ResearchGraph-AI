"""Unit, security, ingestion, and env-gated live integration tests for private PDF upload."""
from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path
import tempfile
import uuid

from fastapi.testclient import TestClient
import pytest

from backend import auth, main, observability, paper_identity, pipeline, private_assets
from backend.identifiers import normalize_doi


@pytest.fixture(autouse=True)
def _reset_rate_limiter_between_tests():
    observability.RATE_LIMITER.reset()
    yield
    observability.RATE_LIMITER.reset()


USER_A = "00000000-0000-4000-8000-000000000001"
USER_B = "00000000-0000-4000-8000-000000000002"
WS_A = "11111111-1111-4111-8111-111111111111"
WS_B = "22222222-2222-4222-8222-222222222222"
FOLDER_A = "33333333-3333-4333-8333-333333333333"
FOLDER_B = "44444444-4444-4444-8444-444444444444"

client = TestClient(main.app, raise_server_exceptions=False)


def test_pdf_frontmatter_extracts_explicit_abstract_with_page_provenance():
    abstract, provenance = private_assets.extract_abstract_from_pdf_pages([
        {"page": 2, "text": "ABSTRACT\nWe introduce a verified framework for robust retrieval across multiple research documents. "
         "Our evaluation measures accuracy and citation support across a carefully curated benchmark.\n"
         "Keywords: retrieval, provenance\n1. Introduction"}
    ])
    assert abstract and "verified framework" in abstract
    assert provenance == {"page": 2, "section": "Abstract", "source": "pdf_text"}


def test_pdf_frontmatter_does_not_invent_abstract_and_filters_non_person_authors():
    abstract, provenance = private_assets.extract_abstract_from_pdf_pages([
        "A Study of Retrieval\nResearchGraph AI Authors\nDepartment of Computer Science\nIntroduction\n"
        "This paper studies methods without an explicit abstract section."
    ])
    assert abstract is None and provenance is None
    assert private_assets.filter_verified_author_names([
        "Microsoft Word", "Authors", "Department of Computer Science", "Alice Smith", "Bob Jones"
    ]) == ["Alice Smith", "Bob Jones"]


def test_pdf_frontmatter_extracts_multiple_individual_authors():
    names = private_assets.extract_authors_from_pdf_text(
        "A Study of Retrieval\nAlice Smith1, Bob Jones2, and Carol Doe3\nUniversity of Example\nAbstract\n"
        "We study evidence-grounded retrieval in a research corpus."
    )
    assert names == ["Alice Smith", "Bob Jones", "Carol Doe"]


def _make_valid_pdf_bytes(text: str | None = None) -> bytes:
    """Build a valid single-page PDF 1.4 document parseable by pypdf(strict=True)."""
    body_text = text or (
        "Methods "
        "We propose a graph retrieval augmented generation framework combining vector embeddings "
        "with entity relation triples evaluated on MultiHopQA. "
        "Our private corpus indexing pipeline validates provenance, canonical paper UUID identity, "
        "page numbers, and causal generation consistency across ChromaDB and Neo4j stores "
        "for strict multi-tenant owner isolation. "
        "Experiments across private biomedical and computer science documents confirm consistent recall."
    )
    escaped = (
        body_text.replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
    )
    stream = f"BT\n/F1 11 Tf\n72 720 Td\n({escaped}) Tj\nET\n".encode("latin-1")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        (
            f"4 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1")
            + stream
            + b"endstream\nendobj\n"
        ),
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.write(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("latin-1")
    )
    return buf.getvalue()


class _FakePrivateBackend:
    """In-memory multi-tenant mock of Supabase PostgREST + private Storage + Chroma/Graph."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.storage_objects: dict[tuple[str, str], bytes] = {}
        self.workspaces: dict[str, dict] = {
            WS_A: {"id": WS_A, "owner_id": USER_A, "name": "Workspace A", "description": ""},
            WS_B: {"id": WS_B, "owner_id": USER_B, "name": "Workspace B", "description": ""},
        }
        self.folders: dict[str, dict] = {
            FOLDER_A: {"id": FOLDER_A, "owner_id": USER_A, "workspace_id": WS_A, "name": "Core", "is_default": True, "sort_order": 0},
            FOLDER_B: {"id": FOLDER_B, "owner_id": USER_B, "workspace_id": WS_B, "name": "Private B", "is_default": True, "sort_order": 0},
        }
        self.papers: dict[str, dict] = {}
        self.identifiers: dict[tuple[str, str, str], str] = {}  # (owner, type, norm) -> paper_id
        self.paper_identifiers_rows: list[dict] = []
        self.workspace_papers: dict[tuple[str, str], dict] = {}
        self.paper_assets: dict[str, dict] = {}
        self.fail_next_storage_upload: bool = False
        self.fail_next_asset_insert: bool = False
        self.storage_upload_count: int = 0
        self.storage_delete_history: list[str] = []

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        observability.RATE_LIMITER.reset()
        monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
        monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(self.tmp_path))
        monkeypatch.setenv("SUPABASE_URL", "https://demo-project.supabase.co")
        monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test_key")

        def _verify(token: str) -> uuid.UUID:
            if token == "token-a":
                return uuid.UUID(USER_A)
            if token == "token-b":
                return uuid.UUID(USER_B)
            raise auth.InvalidAccessToken("Invalid token")

        monkeypatch.setattr(main, "verify_access_token", _verify)

        def _get_owned_ws(caller, ws_id):
            ws = self.workspaces.get(str(ws_id))
            if not ws or ws["owner_id"] != caller.user_id:
                return None
            return paper_identity.WorkspaceRecord(
                workspace_id=uuid.UUID(ws["id"]),
                owner_id=uuid.UUID(ws["owner_id"]),
                name=ws["name"],
                description=ws["description"],
            )

        def _get_ws_folder(caller, ws_id, folder_id):
            f = self.folders.get(str(folder_id))
            if not f or f["owner_id"] != caller.user_id or f["workspace_id"] != str(ws_id):
                return None
            return paper_identity.WorkspaceFolderRecord(
                folder_id=uuid.UUID(f["id"]),
                workspace_id=uuid.UUID(f["workspace_id"]),
                owner_id=uuid.UUID(f["owner_id"]),
                name=f["name"],
                is_default=f["is_default"],
                sort_order=f["sort_order"],
            )

        def _resolve_or_create(*, access_token, identifiers, paper):
            owner_id = USER_B if access_token == "token-b" else USER_A
            matched = set()
            for ident in identifiers:
                pid = self.identifiers.get((owner_id, ident.identifier_type, ident.normalized_value))
                if pid:
                    matched.add(pid)
            if len(matched) == 1:
                only_pid = next(iter(matched))
                return paper_identity.PaperResolutionResult(
                    paper_id=uuid.UUID(only_pid),
                    created=False,
                    identifiers=tuple(identifiers),
                )
            new_pid = str(uuid.uuid4())
            self.papers[new_pid] = {
                "id": new_pid,
                "owner_id": owner_id,
                "title": paper.title,
                "abstract": paper.abstract,
                "publication_year": paper.publication_year,
                "venue": paper.venue,
                "source_provider": paper.source_provider,
                "source_url": paper.source_url,
                "pdf_url": paper.pdf_url,
                "open_access": paper.open_access,
                "access_type": paper.access_type,
                "metadata": dict(paper.metadata or {}),
            }
            for idx, ident in enumerate(identifiers):
                self.identifiers[(owner_id, ident.identifier_type, ident.normalized_value)] = new_pid
                self.paper_identifiers_rows.append(
                    {
                        "owner_id": owner_id,
                        "paper_id": new_pid,
                        "identifier_type": ident.identifier_type,
                        "original_value": ident.original_value,
                        "normalized_value": ident.normalized_value,
                        "source_provider": paper.source_provider,
                        "is_primary": idx == 0,
                    }
                )
            return paper_identity.PaperResolutionResult(
                paper_id=uuid.UUID(new_pid),
                created=True,
                identifiers=tuple(identifiers),
            )

        def _get_owned_paper(caller, pid):
            row = self.papers.get(str(pid))
            if not row or row["owner_id"] != caller.user_id:
                return None
            return paper_identity.StoredPaperRecord(
                paper_id=uuid.UUID(row["id"]),
                owner_id=uuid.UUID(row["owner_id"]),
                title=row["title"],
                abstract=row["abstract"],
                publication_year=row["publication_year"],
                venue=row["venue"],
                source_provider=row["source_provider"],
                source_url=row["source_url"],
                pdf_url=row["pdf_url"],
                open_access=row["open_access"],
                access_type=row["access_type"],
                metadata=dict(row["metadata"]),
            )

        def _get_identifiers(caller, pid):
            row = self.papers.get(str(pid))
            if not row or row["owner_id"] != caller.user_id:
                return ()
            out = []
            for item in self.paper_identifiers_rows:
                if item["owner_id"] == caller.user_id and item["paper_id"] == str(pid):
                    if item["identifier_type"] == "doi":
                        out.append(normalize_doi(item["original_value"]))
                    else:
                        from backend.identifiers import normalize_identifier

                        out.append(normalize_identifier(item["identifier_type"], item["original_value"]))
            return tuple(out)

        def _mark_private(
            caller,
            paper_id,
            *,
            title=None,
            authors=None,
            publication_year=None,
            venue=None,
            abstract=None,
            doi=None,
            metadata_status=None,
            metadata_source=None,
            metadata_provenance=None,
            preserve_existing_valid=True,
            existing_paper=None,
        ):
            pid = str(paper_id)
            row = self.papers.get(pid)
            if not row or row["owner_id"] != caller.user_id:
                raise private_assets.PrivateAssetNotFoundError("Owned paper not found.")
            row["access_type"] = "private_upload"
            row["open_access"] = False
            row["pdf_url"] = None
            if title:
                row["title"] = title
            if publication_year:
                row["publication_year"] = publication_year
            if venue:
                row["venue"] = venue
            if abstract:
                row["abstract"] = abstract
            meta = dict(row.get("metadata") or {})
            if authors:
                meta["authors"] = [{"name": a, "id": None} for a in authors]
            if doi:
                meta["doi"] = doi
            if metadata_status:
                meta["metadata_status"] = metadata_status
            if metadata_source:
                meta["metadata_source"] = metadata_source
            if isinstance(metadata_provenance, dict):
                meta["metadata_provenance"] = dict(metadata_provenance)
            meta["private_upload"] = True
            row["metadata"] = meta
            return _get_owned_paper(caller, pid)

        def _find_checksum(caller, paper_id, checksum_sha256):
            for a in sorted(self.paper_assets.values(), key=lambda x: x["version_number"], reverse=True):
                if (
                    a["owner_id"] == caller.user_id
                    and a["paper_id"] == str(paper_id)
                    and a["checksum_sha256"] == checksum_sha256.lower()
                ):
                    return self._to_asset(a)
            return None

        def _list_assets(caller, paper_id):
            rows = [
                a
                for a in self.paper_assets.values()
                if a["owner_id"] == caller.user_id and a["paper_id"] == str(paper_id)
            ]
            rows.sort(key=lambda x: x["version_number"], reverse=True)
            return [self._to_asset(a) for a in rows]

        def _get_latest_asset(caller, paper_id):
            items = _list_assets(caller, paper_id)
            return items[0] if items else None

        def _upload_storage(caller, *, bucket, object_path, file_path, content_type="application/pdf"):
            safe = private_assets.validate_private_storage_path(caller.user_id, None, object_path)
            if self.fail_next_storage_upload:
                self.fail_next_storage_upload = False
                raise private_assets.PrivateAssetStorageError("Storage unavailable", status_code=503)
            self.storage_objects[(bucket, safe)] = Path(file_path).read_bytes()
            self.storage_upload_count += 1

        def _delete_storage(caller, *, bucket, object_path):
            safe = private_assets.validate_private_storage_path(caller.user_id, None, object_path)
            self.storage_delete_history.append(safe)
            self.storage_objects.pop((bucket, safe), None)

        def _download_storage(caller, *, bucket, object_path):
            safe = private_assets.validate_private_storage_path(caller.user_id, None, object_path)
            payload = self.storage_objects.get((bucket, safe))
            if payload is None:
                raise private_assets.PrivateAssetNotFoundError("Storage object not found")
            fd, raw = tempfile.mkstemp(prefix="rg-test-dl-", suffix=".pdf")
            os.close(fd)
            dest = Path(raw)
            dest.write_bytes(payload)
            return dest

        def _create_asset(caller, *, paper_id, storage_path, file_name, byte_size, checksum_sha256, content_type="application/pdf", version_number=1, asset_kind="original_pdf", processing_status="uploaded"):
            if self.fail_next_asset_insert:
                self.fail_next_asset_insert = False
                raise paper_identity.PaperIdentityError("Simulated DB error inserting paper_assets")
            aid = str(uuid.uuid4())
            rec = {
                "id": aid,
                "owner_id": caller.user_id,
                "paper_id": str(paper_id),
                "asset_kind": asset_kind,
                "storage_bucket": private_assets.PRIVATE_STORAGE_BUCKET,
                "storage_path": storage_path,
                "file_name": file_name,
                "content_type": content_type,
                "byte_size": byte_size,
                "checksum_sha256": checksum_sha256,
                "version_number": version_number,
                "processing_status": processing_status,
                "published_generation_id": None,
                "error_message": None,
            }
            self.paper_assets[aid] = rec
            return self._to_asset(rec)

        def _update_asset_status(caller, asset_id, *, processing_status, published_generation_id=None, error_message=None, clear_error=False):
            rec = self.paper_assets.get(str(asset_id))
            if not rec or rec["owner_id"] != caller.user_id:
                return None
            rec["processing_status"] = processing_status
            if published_generation_id is not None:
                rec["published_generation_id"] = published_generation_id
            if clear_error:
                rec["error_message"] = None
            elif error_message is not None:
                rec["error_message"] = error_message
            return self._to_asset(rec)

        def _delete_asset_record(caller, paper_id, asset_id):
            rec = self.paper_assets.get(str(asset_id))
            if not rec or rec["owner_id"] != caller.user_id or rec["paper_id"] != str(paper_id):
                raise private_assets.PrivateAssetNotFoundError("Paper asset not found.")
            _delete_storage(caller, bucket=rec["storage_bucket"], object_path=rec["storage_path"])
            self.paper_assets.pop(str(asset_id))
            return self._to_asset(rec)

        def _add_ws_paper(caller, *, workspace_id, paper_id, folder_id=None, reading_status="to_read"):
            ws = self.workspaces.get(str(workspace_id))
            if not ws or ws["owner_id"] != caller.user_id:
                raise paper_identity.WorkspaceNotFoundError("Workspace not found.")
            if folder_id is not None and not _get_ws_folder(caller, workspace_id, folder_id):
                raise paper_identity.WorkspaceResourceNotFoundError("Folder not found.")
            self.workspace_papers[(str(workspace_id), str(paper_id))] = {
                "owner_id": caller.user_id,
                "workspace_id": str(workspace_id),
                "paper_id": str(paper_id),
                "folder_id": str(folder_id) if folder_id else None,
                "reading_status": reading_status,
            }
            return str(paper_id)

        def _list_ws_paper_uuids(caller, workspace_id):
            ws = self.workspaces.get(str(workspace_id))
            if not ws or ws["owner_id"] != caller.user_id:
                raise paper_identity.WorkspaceNotFoundError("Workspace not found.")
            return tuple(
                row["paper_id"]
                for row in self.workspace_papers.values()
                if row["workspace_id"] == str(workspace_id) and row["owner_id"] == caller.user_id
            )

        monkeypatch.setattr(main, "get_owned_workspace", _get_owned_ws)
        monkeypatch.setattr(main, "get_workspace_folder", _get_ws_folder)
        monkeypatch.setattr(main, "resolve_or_create_paper", _resolve_or_create)
        monkeypatch.setattr(main, "get_owned_paper", _get_owned_paper)
        monkeypatch.setattr(main, "get_identifiers_for_paper", _get_identifiers)
        monkeypatch.setattr(main, "mark_paper_as_private_upload", _mark_private)
        monkeypatch.setattr(main, "find_matching_asset_by_checksum", _find_checksum)
        monkeypatch.setattr(main, "list_paper_assets", _list_assets)
        monkeypatch.setattr(main, "get_latest_paper_asset", _get_latest_asset)
        monkeypatch.setattr(main, "upload_private_pdf_object", _upload_storage)
        monkeypatch.setattr(main, "delete_private_pdf_object", _delete_storage)
        monkeypatch.setattr(main, "download_private_pdf_to_temp", _download_storage)
        monkeypatch.setattr(main, "create_paper_asset_record", _create_asset)
        monkeypatch.setattr(main, "update_paper_asset_status", _update_asset_status)
        monkeypatch.setattr(main, "delete_paper_asset_record", _delete_asset_record)
        monkeypatch.setattr(main, "add_paper_to_workspace", _add_ws_paper)
        monkeypatch.setattr(main, "list_workspace_paper_uuids", _list_ws_paper_uuids)
        monkeypatch.setattr(
            main,
            "resolve_authorized_paper_uuids",
            lambda caller, *, workspace_id=None, paper_ids=None: _list_ws_paper_uuids(caller, workspace_id),
        )

    @staticmethod
    def _to_asset(rec: dict) -> private_assets.PaperAssetRecord:
        return private_assets.PaperAssetRecord(
            asset_id=uuid.UUID(rec["id"]),
            owner_id=uuid.UUID(rec["owner_id"]),
            paper_id=uuid.UUID(rec["paper_id"]),
            asset_kind=rec["asset_kind"],
            storage_bucket=rec["storage_bucket"],
            storage_path=rec["storage_path"],
            file_name=rec["file_name"],
            content_type=rec["content_type"],
            byte_size=rec["byte_size"],
            checksum_sha256=rec["checksum_sha256"],
            version_number=rec["version_number"],
            processing_status=rec["processing_status"],
            published_generation_id=rec["published_generation_id"],
            error_message=rec["error_message"],
        )


def test_storage_path_validation_rejects_traversal_and_cross_owner():
    valid = private_assets.build_private_storage_path(USER_A, WS_A)
    assert valid.startswith(f"{USER_A}/{WS_A}/") and valid.endswith(".pdf")
    assert private_assets.validate_private_storage_path(USER_A, WS_A, valid) == valid

    for bad in (
        f"{USER_B}/{WS_A}/{uuid.uuid4()}.pdf",
        f"{USER_A}/{WS_B}/{uuid.uuid4()}.pdf",
        f"{USER_A}/{WS_A}/../secret.pdf",
        f"{USER_A}/{WS_A}/%2e%2e/secret.pdf",
        f"{USER_A}\\{WS_A}\\{uuid.uuid4()}.pdf",
        f"{USER_A}/{WS_A}/nested/{uuid.uuid4()}.pdf",
        f"{USER_A}/{WS_A}/malware.exe",
    ):
        with pytest.raises(private_assets.PrivateAssetValidationError):
            private_assets.validate_private_storage_path(USER_A, WS_A, bad)


def test_private_upload_auth_validation_identity_checksum_and_rollback(monkeypatch, tmp_path):
    backend = _FakePrivateBackend(tmp_path)
    backend.install(monkeypatch)
    # Run FastAPI BackgroundTasks synchronously? Here stub ingest_paper to inspect call & preserve state cleanly
    scheduled: list[dict] = []
    monkeypatch.setattr(main, "ingest_paper", lambda owner_id, paper_id, **kwargs: scheduled.append({"owner_id": owner_id, "paper_id": paper_id, **kwargs}))

    abstract_fixture = (
        "ABSTRACT This paper presents an evidence-grounded retrieval system for private research documents. "
        "We evaluate citation accuracy and passage provenance across a representative multi-paper benchmark."
    )
    valid_pdf = _make_valid_pdf_bytes(abstract_fixture)
    headers_a = {"Authorization": "Bearer token-a", "X-ResearchGraph-Private-AI-Consent": "allow-once"}
    headers_b = {"Authorization": "Bearer token-b", "X-ResearchGraph-Private-AI-Consent": "allow-once"}

    denied = client.post(
        f"/api/workspaces/{WS_A}/papers/upload", headers={"Authorization": "Bearer token-a"},
        files={"file": ("paper.pdf", valid_pdf, "application/pdf")},
    )
    assert denied.status_code == 403
    assert not scheduled and not backend.paper_assets

    # 1. Unauthenticated rejected (401)
    assert client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        files={"file": ("paper.pdf", valid_pdf, "application/pdf")},
    ).status_code == 401

    # 2. User A cannot upload into User B workspace (404)
    assert client.post(
        f"/api/workspaces/{WS_B}/papers/upload",
        headers=headers_a,
        files={"file": ("paper.pdf", valid_pdf, "application/pdf")},
    ).status_code == 404

    # 3. User A cannot upload using User B's folder (404)
    assert client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        data={"folder_id": FOLDER_B},
        files={"file": ("paper.pdf", valid_pdf, "application/pdf")},
    ).status_code == 404

    # 9-13: File validation rejections
    # Renamed non-PDF rejected (400)
    assert client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        files={"file": ("renamed.pdf", b"not a real pdf header", "application/pdf")},
    ).status_code == 400
    # Invalid MIME type rejected (415)
    assert client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        files={"file": ("paper.pdf", valid_pdf, "text/plain")},
    ).status_code == 415
    # Disallowed extension rejected (400)
    assert client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        files={"file": ("notes.txt", b"hello", "application/pdf")},
    ).status_code == 400
    # Empty file rejected (400)
    assert client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        files={"file": ("empty.pdf", b"", "application/pdf")},
    ).status_code == 400
    # Malformed PDF rejected (422)
    assert client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        files={"file": ("broken.pdf", b"%PDF-1.4\ncorrupted-xref-trailer", "application/pdf")},
    ).status_code == 422
    # Oversized file rejected (413)
    monkeypatch.setattr(private_assets, "MAX_PRIVATE_PDF_BYTES", 256)
    assert client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        files={"file": ("big.pdf", valid_pdf, "application/pdf")},
    ).status_code == 413
    monkeypatch.setattr(private_assets, "MAX_PRIVATE_PDF_BYTES", 40 * 1024 * 1024)

    # 20. Storage failure does NOT create paper_assets row
    backend.fail_next_storage_upload = True
    storage_err = client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        data={"title": "Storage Error Paper"},
        files={"file": ("err.pdf", valid_pdf, "application/pdf")},
    )
    assert storage_err.status_code == 503
    assert len(backend.paper_assets) == 0

    # 8, 15, 6, 7: Valid manual upload WITHOUT DOI + spoofed client owner_id/storage_path ignored
    up1 = client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        data={
            "title": "Private No-DOI Study",
            "authors": "Ada Lovelace, Alan Turing",
            "publication_year": "2026",
            "folder_id": FOLDER_A,
            "owner_id": USER_B,
            "storage_path": f"{USER_B}/hijack/evil.pdf",
        },
        files={"file": ("../../Study File.pdf", valid_pdf, "application/pdf")},
    )
    assert up1.status_code == 202
    body1 = up1.json()
    p1_id = body1["paper_id"]
    a1_id = body1["asset"]["id"]
    assert body1["duplicate_reused"] is False
    assert body1["paper"]["access_type"] == "private_upload"
    assert body1["paper"]["open_access"] is False
    assert body1["paper"]["doi"] is None
    assert "evidence-grounded retrieval system" in body1["paper"]["abstract"]
    assert body1["paper"]["abstract_provenance"] == {"page": 1, "section": "Abstract", "source": "pdf_text"}
    assert body1["asset"]["storage_path"].startswith(f"{USER_A}/{p1_id}/")
    assert body1["asset"]["file_name"] == "Study File.pdf"
    assert body1["asset"]["checksum_sha256"] == hashlib.sha256(valid_pdf).hexdigest()
    # Must report uploaded/processing state, NOT indexed before completion
    assert body1["processing_status"] in {"uploaded", "processing"}
    assert backend.workspace_papers[(WS_A, p1_id)]["folder_id"] == FOLDER_A
    assert backend.storage_upload_count == 1
    assert scheduled[-1]["paper_id"] == p1_id

    # 16. Repeated upload of identical PDF bytes reuses existing matching checksum asset cleanly
    up_dup = client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        data={"title": "Private No-DOI Study"},
        files={"file": ("Study File.pdf", valid_pdf, "application/pdf")},
    )
    assert up_dup.status_code == 202
    assert up_dup.json()["duplicate_reused"] is True
    assert up_dup.json()["asset"]["id"] == a1_id
    assert backend.storage_upload_count == 1

    # 14 & 24. Existing DOI paper attaches private asset without losing DOI or letting User B see it;
    # and failed v2 DB insert rolls back ONLY newly uploaded v2 object, preserving v1 asset!
    doi_val = "10.1000/rg-private-doi"
    valid_pdf_v1 = _make_valid_pdf_bytes("Methods " + ("DOI paper v1 private content. " * 20))
    valid_pdf_v2 = _make_valid_pdf_bytes("Methods " + ("DOI paper v2 updated content. " * 20))
    up_doi_1 = client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        data={"title": "DOI Paper", "doi": doi_val},
        files={"file": ("doi_v1.pdf", valid_pdf_v1, "application/pdf")},
    )
    assert up_doi_1.status_code == 202
    doi_pid = up_doi_1.json()["paper_id"]
    doi_v1_path = up_doi_1.json()["asset"]["storage_path"]
    assert up_doi_1.json()["paper"]["access_type"] == "private_upload"
    assert up_doi_1.json()["paper"]["doi"] == doi_val

    backend.fail_next_asset_insert = True
    up_doi_v2_fail = client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        data={"title": "DOI Paper", "doi": doi_val},
        files={"file": ("doi_v2.pdf", valid_pdf_v2, "application/pdf")},
    )
    assert up_doi_v2_fail.status_code == 502
    # v1 object still exists in Storage and rollback deleted ONLY v2 path
    assert (private_assets.PRIVATE_STORAGE_BUCKET, doi_v1_path) in backend.storage_objects
    assert doi_v1_path not in backend.storage_delete_history

    # 4 & 5. Authenticated PDF retrieval & cross-user isolation
    # User A can retrieve their own PDF (stream & signed URL)
    pdf_ok = client.get(f"/api/workspaces/{WS_A}/papers/{p1_id}/pdf", headers=headers_a)
    assert pdf_ok.status_code == 200
    assert pdf_ok.headers["content-type"].startswith("application/pdf")
    assert "no-store" in pdf_ok.headers["cache-control"].lower()
    assert pdf_ok.content == valid_pdf

    # User B cannot access User A's PDF or delete User A's asset (404)
    assert client.get(f"/api/workspaces/{WS_A}/papers/{p1_id}/pdf", headers=headers_b).status_code == 404
    assert client.get(f"/api/papers/{p1_id}/pdf", headers=headers_b).status_code == 404
    assert client.delete(f"/api/workspaces/{WS_A}/papers/{p1_id}/assets/{a1_id}", headers=headers_b).status_code == 404
    # Same DOI uploaded by User B resolves to an isolated User B paper, never User A's asset
    up_b_same_doi = client.post(
        f"/api/workspaces/{WS_B}/papers/upload",
        headers=headers_b,
        data={"title": "User B Same DOI", "doi": doi_val},
        files={"file": ("b_doi.pdf", valid_pdf_v2, "application/pdf")},
    )
    assert up_b_same_doi.status_code == 202
    assert up_b_same_doi.json()["paper_id"] != doi_pid

    # The stub worker above leaves the job claimed. Never purge an in-flight index.
    assert client.delete(f"/api/workspaces/{WS_A}/papers/{p1_id}/assets/{a1_id}", headers=headers_a).status_code == 409
    assert client.get(f"/api/workspaces/{WS_A}/papers/{p1_id}/pdf", headers=headers_a).status_code == 200
    # An older PDF must remain even though the deleted version's index is purged.
    older_id = str(uuid.uuid4())
    backend.paper_assets[older_id] = {
        **backend.paper_assets[a1_id], "id": older_id, "version_number": 0,
        "storage_path": f"{USER_A}/{p1_id}/older.pdf", "processing_status": "indexed",
    }
    delete_url = f"/api/workspaces/{WS_A}/papers/{p1_id}/assets/{a1_id}"
    original_purge = main.purge_paper_index_data
    events = []

    class TestVector:
        def delete(self, *, where):
            assert where == {"$and": [{"owner_id": USER_A}, {"paper_uuid": p1_id}]}
            events.append("vector")

        def get(self, **kwargs):
            return {"ids": []}

    class TestGraph:
        def close(self):
            pass

        def session(self, **kwargs):
            from contextlib import nullcontext
            return nullcontext(self)

        def execute_write(self, write):
            return write(self)

        def run(self, query, **params):
            assert params == {"owner_id": USER_A, "paper_uuid": p1_id}
            events.append("graph")
            return self

        def consume(self):
            pass

        def single(self):
            return {"remaining": int(events.count("vector") == 1)}

    def purge(owner, paper, **kwargs):
        assert a1_id in backend.paper_assets
        return original_purge(owner, paper, collection=TestVector(), driver=TestGraph(), **kwargs)

    # Keep the existing fake worker's lease semantics. Move its status to a terminal state.
    with pipeline._status_write_tx() as conn:
        conn.execute("DELETE FROM paper_statuses WHERE owner_id=? AND paper_id=?", (USER_A, p1_id))
    monkeypatch.setattr(main, "purge_paper_index_data", purge)
    assert client.delete(delete_url, headers=headers_a).status_code == 503
    assert a1_id in backend.paper_assets
    assert client.get(f"/api/workspaces/{WS_A}/papers/{p1_id}/pdf", headers=headers_a).status_code == 200
    del_a = client.delete(delete_url, headers=headers_a)
    assert del_a.status_code == 200 and del_a.json()["index_purged"] is True
    assert a1_id not in backend.paper_assets
    assert older_id in backend.paper_assets and del_a.json()["remaining_assets"] == 1
    assert events.count("vector") == 2
    assert main._derive_processing_status(
        main.get_ingestion_status(USER_A, p1_id), backend._to_asset(backend.paper_assets[older_id])
    ) == "uploaded"


def test_private_pdf_end_to_end_ingestion_failure_retry_and_scoped_retrieval(monkeypatch, tmp_path):
    """Test real _extract_pdf -> _chunks -> canonical vector/graph stages, failure preservation, retry, and owner isolation."""
    backend = _FakePrivateBackend(tmp_path)
    backend.install(monkeypatch)

    # Fake in-memory Chroma collection enforcing strict owner + paper_uuid + generation_id filtering
    class _MemCollection:
        def __init__(self) -> None:
            self.rows: dict[str, dict] = {}
            self.metadata = {"hnsw:space": "cosine", "embedding_model": "test-embed", "embedding_dimension": 4, "chroma_schema_version": pipeline.CHROMA_SCHEMA_VERSION}

        def count(self) -> int:
            return len(self.rows)

        def upsert(self, ids, embeddings, documents, metadatas):
            for rid, emb, doc, meta in zip(ids, embeddings, documents, metadatas):
                self.rows[rid] = {"id": rid, "embedding": emb, "document": doc, "metadata": dict(meta)}

        def get(self, where=None, limit=None, offset=None, include=None):
            matched = []
            for item in self.rows.values():
                if self._match(item["metadata"], where):
                    matched.append(item)
            start = int(offset or 0)
            sliced = matched[start:start + int(limit)] if limit is not None else matched[start:]
            return {
                "ids": [x["id"] for x in sliced],
                "embeddings": [x["embedding"] for x in sliced],
                "documents": [x["document"] for x in sliced],
                "metadatas": [x["metadata"] for x in sliced],
            }

        def delete(self, ids=None, where=None):
            if ids is not None:
                for rid in ids:
                    self.rows.pop(rid, None)
            elif where is not None:
                for rid in [k for k, v in self.rows.items() if self._match(v["metadata"], where)]:
                    self.rows.pop(rid, None)

        def query(self, query_embeddings, n_results=8, where=None, include=None):
            matched = [v for v in self.rows.values() if self._match(v["metadata"], where)][:n_results]
            return {
                "ids": [[m["id"] for m in matched]],
                "documents": [[m["document"] for m in matched]],
                "metadatas": [[m["metadata"] for m in matched]],
                "distances": [[0.1 for _ in matched]],
            }

        @classmethod
        def _match(cls, meta: dict, where: dict | None) -> bool:
            if not where:
                return True
            if "$and" in where:
                return all(cls._match(meta, sub) for sub in where["$and"])
            if "$or" in where:
                return any(cls._match(meta, sub) for sub in where["$or"])
            return all(meta.get(k) == v for k, v in where.items())

    mem_collection = _MemCollection()

    class _FakeEmbedder:
        model = "test-embed"
        dimension = 4

        def embed(self, texts, **kwargs):
            task = kwargs.get("task_type")
            if task is not None:
                assert task in {"RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"}
            return [[0.25, 0.25, 0.25, 0.25] for _ in texts]

    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: mem_collection)
    monkeypatch.setattr(pipeline, "GeminiProvider", _FakeEmbedder)
    monkeypatch.setattr(
        pipeline,
        "_extract_graph",
        lambda metadata, chunks: (
            [{"name": "MultiHopQA", "type": "Dataset", "aliases": []}],
            [{"source_type": "Paper", "source": metadata["title"], "relation": "USES_DATASET", "target_type": "Dataset", "target": "MultiHopQA", "evidence": chunks[0]["text"][:80], "chunk_id": chunks[0]["id"], "page": 1, "confidence": 0.9}],
        ),
    )

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute_write(self, fn, *args, **kwargs):
            return fn(self, *args, **kwargs) if callable(fn) else None

        def run(self, *_args, **_kwargs):
            return None

    class _FakeDriver:
        def session(self, **_kwargs):
            return _FakeSession()

        def close(self) -> None:
            return None

    fail_graph_once = {"fail": True}

    def _fake_write_canonical(
        owner_id,
        paper_uuid,
        metadata,
        chunks,
        entities,
        relations,
        *,
        generation_id,
        generation_seq,
        source_vector_generation_id,
        graph_content_fingerprint,
        extraction_version,
        graph_schema_version,
        driver=None,
        heartbeat_cb=None,
    ):
        if fail_graph_once["fail"]:
            fail_graph_once["fail"] = False
            raise pipeline.PipelineError("Simulated Neo4j transient outage")
        return {"entity_count": len(entities), "relationship_count": len(relations)}

    monkeypatch.setattr(pipeline, "_neo4j_driver", lambda: _FakeDriver())
    monkeypatch.setattr(pipeline, "_write_canonical_graph", _fake_write_canonical)
    monkeypatch.setattr(pipeline, "_delete_graph_generation_in_neo4j", lambda *_args, **_kw: 0)

    # First upload fails during Neo4j graph stage -> asset preserved, status='failed', processing_status='failed'
    pdf_bytes = _make_valid_pdf_bytes()
    res_up = client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers={"Authorization": "Bearer token-a", "X-ResearchGraph-Private-AI-Consent": "allow-once"},
        data={"title": "GraphRAG Private Synthesis", "folder_id": FOLDER_A},
        files={"file": ("graphrag_private.pdf", pdf_bytes, "application/pdf")},
    )
    assert res_up.status_code == 202
    up_body = res_up.json()
    paper_id = up_body["paper_id"]
    asset_id = up_body["asset"]["id"]

    # After BackgroundTasks ran in TestClient, status must be 'failed', asset preserved & retryable!
    st_failed = client.get(f"/api/paper-status?paper_id={paper_id}", headers={"Authorization": "Bearer token-a"})
    assert st_failed.status_code == 200
    assert st_failed.json()["status"] == "failed"
    assert st_failed.json()["processing_status"] == "failed"
    assert "Neo4j transient outage" in str(st_failed.json().get("error") or "")
    assert backend.paper_assets[asset_id]["processing_status"] == "failed"

    # 27. Inconsistent/unpublished graph status must not pass causal consistency
    assert pipeline._consistent_graph_generation_for_status(st_failed.json()) is None

    # 23. Retry succeeds end-to-end without duplicating asset or identifiers
    assert client.post(
        f"/api/workspaces/{WS_A}/papers/{paper_id}/retry",
        headers={"Authorization": "Bearer token-a"},
    ).status_code == 403
    retry_res = client.post(
        f"/api/workspaces/{WS_A}/papers/{paper_id}/retry",
        headers={"Authorization": "Bearer token-a", "X-ResearchGraph-Private-AI-Consent": "allow-once"},
    )
    assert retry_res.status_code == 202

    st_ready = client.get(f"/api/paper-status?paper_id={paper_id}", headers={"Authorization": "Bearer token-a"})
    assert st_ready.status_code == 200
    ready_json = st_ready.json()
    assert ready_json["status"] == "ready", f"Unexpected retry status: {ready_json}"
    assert ready_json["processing_status"] == "indexed"
    assert ready_json["vector_ready"] is True
    assert ready_json["graph_ready"] is True
    assert backend.paper_assets[asset_id]["processing_status"] == "indexed"
    assert backend.paper_assets[asset_id]["published_generation_id"] == ready_json["vector_generation_id"]

    # 25. Private chunks carry private provenance & page metadata
    owner_hits = pipeline._query_chunks(USER_A, "MultiHopQA retrieval", [paper_id], limit=5)
    assert len(owner_hits) >= 1
    meta = owner_hits[0]["metadata"]
    assert meta["owner_id"] == USER_A
    assert meta["paper_uuid"] == paper_id
    assert meta["access_type"] == "private_upload"
    assert meta["source_type"] == "private_upload"
    assert meta["page"] == 1
    assert meta["generation_id"] == ready_json["vector_generation_id"]

    # 26. Unauthorized User B cannot retrieve User A's private chunks
    assert pipeline._query_chunks(USER_B, "MultiHopQA retrieval", [paper_id], limit=5) == []

    # Health status advertises private_uploads only when Supabase schema & private bucket checks pass
    from types import SimpleNamespace

    def _fake_probe_get(url: str, **_kw):
        if url.endswith("/.well-known/jwks.json"):
            return SimpleNamespace(status_code=200, json=lambda: {"keys": [{"kid": "fake"}]})
        if "/rest/v1/papers" in url:
            return SimpleNamespace(status_code=200, json=lambda: [])
        if "/rest/v1/paper_assets" in url:
            return SimpleNamespace(status_code=200, json=lambda: [])
        if "/storage/v1/bucket/research-papers" in url:
            return SimpleNamespace(status_code=200, json=lambda: {"id": "research-papers", "public": False})
        raise AssertionError(f"Unexpected probe URL: {url}")

    monkeypatch.setattr(pipeline.requests, "get", _fake_probe_get)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: (_ for _ in ()).throw(pipeline.PipelineError("offline")))
    health_res = client.get("/api/health")
    assert health_res.status_code == 200
    assert health_res.json()["private_uploads"] is True


def test_private_upload_rate_limit_enforces_429_and_isolates_users(monkeypatch, tmp_path):
    backend = _FakePrivateBackend(tmp_path)
    backend.install(monkeypatch)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_UPLOAD_PER_WINDOW", "2")
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setattr(main, "ingest_paper", lambda *args, **kwargs: None)

    valid_pdf = _make_valid_pdf_bytes()
    headers_a = {"Authorization": "Bearer token-a", "X-ResearchGraph-Private-AI-Consent": "allow-once"}
    headers_b = {"Authorization": "Bearer token-b", "X-ResearchGraph-Private-AI-Consent": "allow-once"}

    r1 = client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        data={"title": "Upload 1"},
        files={"file": ("u1.pdf", valid_pdf, "application/pdf")},
    )
    r2 = client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        data={"title": "Upload 2"},
        files={"file": ("u2.pdf", valid_pdf, "application/pdf")},
    )
    r3 = client.post(
        f"/api/workspaces/{WS_A}/papers/upload",
        headers=headers_a,
        data={"title": "Upload 3"},
        files={"file": ("u3.pdf", valid_pdf, "application/pdf")},
    )
    assert r1.status_code == 202
    assert r2.status_code == 202
    assert r3.status_code == 429
    assert int(r3.headers.get("Retry-After", "0")) >= 1

    # User B retains an independent upload quota
    rb = client.post(
        f"/api/workspaces/{WS_B}/papers/upload",
        headers=headers_b,
        data={"title": "User B Upload"},
        files={"file": ("ub.pdf", valid_pdf, "application/pdf")},
    )
    assert rb.status_code == 202


_STRICT_LIVE_MODE = (
    os.getenv("RG_STRICT_LIVE_TESTS", "").strip().lower() in {"1", "true", "yes"}
    or os.getenv("REQUIRE_LIVE_IDENTITY_TESTS", "").strip() == "1"
)
_LIVE_MISSING = not (
    os.getenv("TEST_SUPABASE_URL")
    and os.getenv("TEST_SUPABASE_PUBLISHABLE_KEY")
    and os.getenv("TEST_SUPABASE_USER_A_JWT")
    and os.getenv("TEST_SUPABASE_USER_B_JWT")
) and not _STRICT_LIVE_MODE


@pytest.mark.skipif(
    _LIVE_MISSING,
    reason="[SKIPPED - NOT LIVE VERIFIED] Requires TEST_SUPABASE_URL, TEST_SUPABASE_PUBLISHABLE_KEY, TEST_SUPABASE_USER_A_JWT, and TEST_SUPABASE_USER_B_JWT.",
)
def test_live_supabase_private_storage_and_rls_isolation(monkeypatch):
    url = os.environ.get("TEST_SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("TEST_SUPABASE_PUBLISHABLE_KEY", "").strip()
    jwt_a = os.environ.get("TEST_SUPABASE_USER_A_JWT", "").strip()
    jwt_b = os.environ.get("TEST_SUPABASE_USER_B_JWT", "").strip()
    if not (url and key and jwt_a and jwt_b):
        pytest.fail("Strict live test mode enabled, but TEST_SUPABASE_* staging credentials are incomplete.")
    monkeypatch.setenv("SUPABASE_URL", url)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", key)

    uid_a = str(auth.verify_access_token(jwt_a))
    uid_b = str(auth.verify_access_token(jwt_b))
    caller_a = auth.AuthenticatedCaller(user_id=uid_a, access_token=jwt_a)
    caller_b = auth.AuthenticatedCaller(user_id=uid_b, access_token=jwt_b)
    fake_paper = str(uuid.uuid4())
    obj_path = private_assets.build_private_storage_path(uid_a, fake_paper)
    pdf_bytes = _make_valid_pdf_bytes()
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
        tf.write(pdf_bytes)
        temp_path = Path(tf.name)
    cleanup_error: Exception | None = None
    try:
        private_assets.upload_private_pdf_object(
            caller_a,
            bucket=private_assets.PRIVATE_STORAGE_BUCKET,
            object_path=obj_path,
            file_path=temp_path,
        )

        # Owner A can read the uploaded object through the application storage helper.
        owner_copy = private_assets.download_private_pdf_to_temp(
            caller_a,
            bucket=private_assets.PRIVATE_STORAGE_BUCKET,
            object_path=obj_path,
        )
        try:
            assert owner_copy.read_bytes() == pdf_bytes
        finally:
            owner_copy.unlink(missing_ok=True)

        # Bypass application path validation and exercise Supabase Storage RLS directly.
        storage_read_url = private_assets._storage_object_url(
            url,
            private_assets.PRIVATE_STORAGE_BUCKET,
            obj_path,
            mode="authenticated",
        )
        user_b_headers = {
            "apikey": key,
            "Authorization": f"Bearer {jwt_b}",
        }

        def _is_storage_access_denied(response) -> bool:
            if response.status_code in (401, 403, 404):
                return True
            if response.status_code != 400:
                return False
            try:
                body = response.json()
            except ValueError:
                return False
            if not isinstance(body, dict):
                return False
            embedded_status = str(body.get("statusCode") or body.get("httpStatusCode") or "")
            error_code = str(body.get("code") or body.get("error") or "").strip().lower()
            message = str(body.get("message") or "").strip().lower()
            return (
                embedded_status in {"401", "403", "404"}
                or error_code in {"accessdenied", "unauthorized", "not_found"}
                or "row-level security" in message
                or "access denied" in message
            )

        denied_read = private_assets.requests.get(
            storage_read_url,
            headers=user_b_headers,
            timeout=(5, 20),
        )
        assert _is_storage_access_denied(denied_read), (
            "Supabase Storage did not return a recognized access-denial response for User B's cross-owner read."
        )

        storage_delete_url = private_assets._storage_object_url(
            url,
            private_assets.PRIVATE_STORAGE_BUCKET,
            obj_path,
            mode="object",
        )
        denied_delete = private_assets.requests.delete(
            storage_delete_url,
            headers=user_b_headers,
            timeout=(5, 20),
        )
        assert _is_storage_access_denied(denied_delete), (
            "Supabase Storage did not return a recognized access-denial response for User B's cross-owner delete."
        )

        # A must retain access after B's denied read/delete attempts.
        owner_copy_after_denial = private_assets.download_private_pdf_to_temp(
            caller_a,
            bucket=private_assets.PRIVATE_STORAGE_BUCKET,
            object_path=obj_path,
        )
        try:
            assert owner_copy_after_denial.read_bytes() == pdf_bytes
        finally:
            owner_copy_after_denial.unlink(missing_ok=True)
    finally:
        temp_path.unlink(missing_ok=True)
        # Always attempt deletion: the upload may have succeeded remotely even if its
        # client request timed out before the response was received. A 404 is idempotent.
        try:
            private_assets.delete_private_pdf_object(
                caller_a,
                bucket=private_assets.PRIVATE_STORAGE_BUCKET,
                object_path=obj_path,
            )
        except Exception as exc:
            cleanup_error = exc
            import warnings

            warnings.warn(
                f"Live staging private Storage cleanup failed for {obj_path}: {exc}",
                RuntimeWarning,
                stacklevel=1,
            )
    if cleanup_error is not None:
        raise AssertionError(
            f"Live staging private Storage cleanup failed for {obj_path}: {cleanup_error}"
        ) from cleanup_error


def test_generic_pdf_author_labels_are_rejected_while_valid_authors_survive():
    from backend import research_routing

    rejected = [
        "ResearchGraph AI Authors",
        "Unknown Author",
        "Anonymous",
        "Publisher",
        "PDF Producer",
        "Microsoft Word",
    ]
    assert private_assets.filter_verified_author_names(rejected) == []
    assert private_assets.filter_verified_author_names(rejected, allow_single_token=True) == []

    mixed = ["ResearchGraph AI Authors", "Dr. Elena Vance", "Publisher", "Marcus Chen"]
    assert private_assets.filter_verified_author_names(mixed) == ["Dr. Elena Vance", "Marcus Chen"]

    pages = [
        {
            "page": 1,
            "text": (
                "Conditional Framework for Inclusive Pedagogy\n"
                "Dr. Elena Vance, Prof. Marcus Chen\n"
                "Abstract\n"
                "This conceptual article develops a conditional framework examining inclusive pedagogy across diverse classrooms.\n"
                "1. Introduction\n"
                "Educational equity remains central."
            ),
        }
    ]
    extracted_authors = private_assets.extract_authors_from_pdf_text(
        pages,
        title_hint="Conditional Framework for Inclusive Pedagogy",
    )
    assert extracted_authors == ["Dr. Elena Vance", "Prof. Marcus Chen"]
    abstract_text, prov = private_assets.extract_abstract_from_pdf_pages(pages)
    assert abstract_text is not None and "conditional framework" in abstract_text.casefold()
    assert prov == {"page": 1, "section": "Abstract", "source": "pdf_text"}

    routed = research_routing.answer_metadata_question(
        "Who are the authors of these papers?",
        [
            {"paper_id": "p1", "title": "Paper One", "authors": [{"name": "ResearchGraph AI Authors"}]},
            {"paper_id": "p2", "title": "Paper Two", "authors": [{"name": "Elena Vance"}, {"name": "PDF Producer"}]},
        ],
    )
    assert "ResearchGraph AI Authors" not in routed
    assert "PDF Producer" not in routed
    assert "Paper One — Not reported" in routed
    assert "Paper Two — Elena Vance" in routed
