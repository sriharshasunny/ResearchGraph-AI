from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path as FsPath
import logging
import os
import time
from typing import Any, Literal, NoReturn, Sequence

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Path, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator

try:
    from .auth import (
        AuthenticatedCaller,
        AuthConfigurationError,
        AuthVerificationUnavailable,
        InvalidAccessToken,
        verify_access_token,
    )
except ImportError:  # Supports Render's backend-root command: uvicorn main:app
    from auth import (
        AuthenticatedCaller,
        AuthConfigurationError,
        AuthVerificationUnavailable,
        InvalidAccessToken,
        verify_access_token,
    )

try:
    from .identifiers import (
        InvalidIdentifierError,
        NormalizedIdentifier,
        is_valid_uuid,
        normalize_other,
        normalize_uuid,
        parse_external_identifier,
    )
except ImportError:  # Supports Render's backend-root execution: uvicorn main:app
    from identifiers import (
        InvalidIdentifierError,
        NormalizedIdentifier,
        is_valid_uuid,
        normalize_other,
        normalize_uuid,
        parse_external_identifier,
    )

try:
    from .paper_identity import (
        AliasConflictError,
        IdentityAuthenticationError,
        IdentityConfigurationError,
        IdentityServiceUnavailable,
        IdentityValidationError,
        PaperIdentityError,
        PaperMetadataInput,
        StoredPaperRecord,
        WorkspaceConflictError,
        WorkspaceNotFoundError,
        WorkspaceResourceNotFoundError,
        add_paper_to_workspace,
        append_workspace_chat_message,
        create_owned_workspace,
        create_workflow_deliverable,
        create_workspace_chat_session,
        create_workspace_folder,
        create_workspace_milestone,
        delete_owned_workspace,
        delete_workflow_deliverable,
        delete_workspace_chat_session,
        delete_workspace_folder,
        delete_workspace_milestone,
        get_identifiers_for_paper,
        get_owned_paper,
        get_owned_workspace,
        get_workflow_deliverable,
        get_workspace_folder,
        get_workspace_organizer_bundle,
        list_owned_papers,
        list_owned_workspaces,
        list_workflow_deliverables,
        list_workspace_chat_messages,
        list_workspace_chat_sessions,
        list_workspace_folders,
        list_workspace_milestones,
        list_workspace_paper_uuids,
        lookup_paper_ids_by_identifiers,
        map_provider_metadata_to_input,
        remove_paper_from_workspace,
        rename_workspace_folder,
        resolve_authorized_paper_uuids,
        resolve_or_create_paper,
        stored_paper_to_metadata_dict,
        update_owned_workspace,
        update_workspace_chat_session,
        update_workspace_milestone,
        update_workspace_paper_state,
    )
except ImportError:  # Supports Render's backend-root execution: uvicorn main:app
    from paper_identity import (
        AliasConflictError,
        IdentityAuthenticationError,
        IdentityConfigurationError,
        IdentityServiceUnavailable,
        IdentityValidationError,
        PaperIdentityError,
        PaperMetadataInput,
        StoredPaperRecord,
        WorkspaceConflictError,
        WorkspaceNotFoundError,
        WorkspaceResourceNotFoundError,
        add_paper_to_workspace,
        append_workspace_chat_message,
        create_owned_workspace,
        create_workflow_deliverable,
        create_workspace_chat_session,
        create_workspace_folder,
        create_workspace_milestone,
        delete_owned_workspace,
        delete_workflow_deliverable,
        delete_workspace_chat_session,
        delete_workspace_folder,
        delete_workspace_milestone,
        get_identifiers_for_paper,
        get_owned_paper,
        get_owned_workspace,
        get_workflow_deliverable,
        get_workspace_folder,
        get_workspace_organizer_bundle,
        list_owned_papers,
        list_owned_workspaces,
        list_workflow_deliverables,
        list_workspace_chat_messages,
        list_workspace_chat_sessions,
        list_workspace_folders,
        list_workspace_milestones,
        list_workspace_paper_uuids,
        lookup_paper_ids_by_identifiers,
        map_provider_metadata_to_input,
        remove_paper_from_workspace,
        rename_workspace_folder,
        resolve_authorized_paper_uuids,
        resolve_or_create_paper,
        stored_paper_to_metadata_dict,
        update_owned_workspace,
        update_workspace_chat_session,
        update_workspace_milestone,
        update_workspace_paper_state,
    )

try:
    from .config import ConfigurationError, load_settings, validate_runtime_configuration
    from .observability import (
        METRICS,
        RATE_LIMITER,
        configure_logging,
        get_request_id,
        reset_request_id,
        set_request_id,
    )
    from .pipeline import (
        PaperNotFound,
        PipelineError,
        claim_ingestion_status,
        compare_papers as run_compare_papers,
        discover_graph_insights,
        extract_paper_identifiers,
        generate_literature_review,
        get_graph_for_paper,
        get_graph,
        get_graph_search,
        get_ingestion_status,
        get_ingestion_status_for_caller,
        get_paper_chunks,
        get_paper_metadata,
        health_status,
        ingest_paper,
        liveness_status,
        purge_paper_index_data,
        query_research,
        readiness_status,
        release_failed_claim,
        run_ai_smoke_test,
        search_openalex,
    )
    from .reconciler import ReconciliationRunner
    from .research_workflows import WorkflowRequest, run_research_workflow
    from .private_assets import (
        PRIVATE_STORAGE_BUCKET,
        PaperAssetRecord,
        PrivateAssetNotFoundError,
        PrivateAssetStorageError,
        PrivateAssetValidationError,
        build_private_storage_path,
        create_paper_asset_record,
        create_private_pdf_signed_url,
        delete_paper_asset_record,
        delete_private_pdf_object,
        download_private_pdf_to_temp,
        find_matching_asset_by_checksum,
        get_latest_paper_asset,
        list_paper_assets,
        mark_paper_as_private_upload,
        sanitize_pdf_filename,
        stage_and_validate_pdf_upload,
        update_paper_asset_status,
        upload_private_pdf_object,
    )
except ImportError:  # Supports Render's backend-root command: uvicorn main:app
    from config import ConfigurationError, load_settings, validate_runtime_configuration
    from observability import (
        METRICS,
        RATE_LIMITER,
        configure_logging,
        get_request_id,
        reset_request_id,
        set_request_id,
    )
    from pipeline import (
        PaperNotFound,
        PipelineError,
        claim_ingestion_status,
        compare_papers as run_compare_papers,
        discover_graph_insights,
        extract_paper_identifiers,
        generate_literature_review,
        get_graph_for_paper,
        get_graph,
        get_graph_search,
        get_ingestion_status,
        get_ingestion_status_for_caller,
        get_paper_chunks,
        get_paper_metadata,
        health_status,
        ingest_paper,
        liveness_status,
        purge_paper_index_data,
        query_research,
        readiness_status,
        release_failed_claim,
        run_ai_smoke_test,
        search_openalex,
    )
    from reconciler import ReconciliationRunner
    from research_workflows import WorkflowRequest, run_research_workflow
    from private_assets import (
        PRIVATE_STORAGE_BUCKET,
        PaperAssetRecord,
        PrivateAssetNotFoundError,
        PrivateAssetStorageError,
        PrivateAssetValidationError,
        build_private_storage_path,
        create_paper_asset_record,
        create_private_pdf_signed_url,
        delete_paper_asset_record,
        delete_private_pdf_object,
        download_private_pdf_to_temp,
        find_matching_asset_by_checksum,
        get_latest_paper_asset,
        list_paper_assets,
        mark_paper_as_private_upload,
        sanitize_pdf_filename,
        stage_and_validate_pdf_upload,
        update_paper_asset_status,
        upload_private_pdf_object,
    )

logger = logging.getLogger("researchgraph.api")
_RECONCILER_RUNNER: ReconciliationRunner | None = None


@asynccontextmanager
async def _app_lifespan(_app: FastAPI):
    global _RECONCILER_RUNNER
    configure_logging()
    validate_runtime_configuration()
    runner = ReconciliationRunner()
    _RECONCILER_RUNNER = runner
    await runner.start()
    try:
        yield
    finally:
        await runner.stop()
        _RECONCILER_RUNNER = None


app = FastAPI(title="ResearchGraph AI Backend", version="2.2.0", lifespan=_app_lifespan)
bearer_scheme = HTTPBearer(auto_error=False)


def _clean_text(value: str, field_name: str, *, min_len: int = 1, max_len: int = 500) -> str:
    cleaned = value.strip()
    if len(cleaned) < min_len or len(cleaned) > max_len:
        raise HTTPException(
            status_code=422,
            detail=f"{field_name} must be between {min_len} and {max_len} non-whitespace characters.",
        )
    return cleaned


def _clean_paper_id_list(paper_ids: list[str]) -> list[str]:
    if len(paper_ids) > 50:
        raise HTTPException(status_code=422, detail="A maximum of 50 paper_ids may be provided.")
    cleaned: list[str] = []
    for item in paper_ids:
        cleaned.append(_clean_text(item, "paper_ids entry", min_len=1, max_len=500))
    return cleaned


@app.exception_handler(AliasConflictError)
async def alias_conflict_exception_handler(_request: Request, exc: AliasConflictError):
    return JSONResponse(
        status_code=409,
        content={
            "detail": str(exc),
            "conflicting_paper_ids": list(exc.conflicting_paper_ids),
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    METRICS.inc("api_errors_total")
    req_id = get_request_id()
    logger.error(
        "event=unhandled_exception method=%s path=%s exc=%s",
        request.method,
        request.url.path,
        exc.__class__.__name__,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred."},
        headers={"X-Request-ID": req_id},
    )


def _raise_identity_http_error(exc: Exception) -> NoReturn:
    if isinstance(exc, AliasConflictError):
        raise exc from exc
    if isinstance(exc, PrivateAssetValidationError):
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    if isinstance(exc, PrivateAssetStorageError):
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    if isinstance(exc, (WorkspaceNotFoundError, WorkspaceResourceNotFoundError, PrivateAssetNotFoundError)):
        raise HTTPException(status_code=404, detail=str(exc) or "Workspace resource not found.") from exc
    if isinstance(exc, WorkspaceConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, IdentityAuthenticationError):
        raise HTTPException(
            status_code=401,
            detail="Your sign-in session is invalid or expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    if isinstance(exc, (IdentityValidationError, InvalidIdentifierError)):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(exc, (IdentityConfigurationError, IdentityServiceUnavailable)):
        raise HTTPException(status_code=503, detail="Paper identity service is temporarily unavailable.") from exc
    raise HTTPException(status_code=502, detail="Paper identity lookup failed.") from exc


def _candidate_legacy_keys(
    identifiers: Sequence[NormalizedIdentifier],
    provider_metadata: dict[str, Any] | None = None,
    raw_input: str | None = None,
) -> tuple[str, ...]:
    keys: list[str] = []
    if isinstance(provider_metadata, dict):
        for k in ("id", "external_id"):
            val = provider_metadata.get(k)
            if isinstance(val, str) and val.strip():
                keys.append(val.strip())
    for item in identifiers:
        if item.identifier_type == "openalex":
            keys.append(f"https://openalex.org/{item.normalized_value}")
        elif item.identifier_type == "arxiv":
            keys.append(f"arxiv:{item.normalized_value}")
        elif item.identifier_type == "doi":
            keys.append(f"https://doi.org/{item.normalized_value}")
        keys.append(item.normalized_value)
        keys.append(item.original_value)
    if isinstance(raw_input, str) and raw_input.strip():
        keys.append(raw_input.strip())
    return tuple(dict.fromkeys(k for k in keys if k))


def _pick_supported_provider_alias(aliases: Sequence[NormalizedIdentifier]) -> str | None:
    by_type: dict[str, NormalizedIdentifier] = {}
    for item in aliases:
        by_type.setdefault(item.identifier_type, item)
    for id_type in ("openalex", "arxiv", "doi"):
        chosen = by_type.get(id_type)
        if chosen is None:
            continue
        if id_type == "openalex":
            return f"https://openalex.org/{chosen.normalized_value}"
        if id_type == "arxiv":
            return chosen.original_value
        return chosen.normalized_value
    return None


def _prepare_owned_worker_metadata(
    stored: StoredPaperRecord,
    aliases: Sequence[NormalizedIdentifier],
) -> dict[str, Any]:
    base_meta = stored_paper_to_metadata_dict(stored, aliases)
    if stored.access_type == "private_upload":
        base_meta["access_type"] = "private_upload"
        base_meta["source_type"] = "private_upload"
        base_meta["open_access"] = False
        base_meta["pdf_url"] = None
        return base_meta
    has_pdf = isinstance(stored.pdf_url, str) and bool(stored.pdf_url.strip())
    has_abstract = isinstance(stored.abstract, str) and bool(stored.abstract.strip())
    has_usable_content = has_pdf or has_abstract
    stored_ext_id = stored.metadata.get("external_id") if isinstance(stored.metadata, dict) else None
    needs_refresh = (
        not has_pdf
        or stored.access_type != "open_access_pdf"
        or not isinstance(stored_ext_id, str)
        or not stored_ext_id.strip()
        or is_valid_uuid(stored_ext_id.strip())
    )
    supported_alias = _pick_supported_provider_alias(aliases)
    if needs_refresh and supported_alias:
        try:
            refreshed = get_paper_metadata(supported_alias)
            refreshed_id = refreshed.get("id") if isinstance(refreshed, dict) else None
            if isinstance(refreshed_id, str) and refreshed_id.strip() and not is_valid_uuid(refreshed_id.strip()):
                return refreshed
        except PipelineError:
            if not has_usable_content:
                raise
    return base_meta


def _dedupe_identifiers_ordered(identifiers: Sequence[NormalizedIdentifier]) -> list[NormalizedIdentifier]:
    seen: dict[tuple[str, str], NormalizedIdentifier] = {}
    for item in identifiers:
        seen.setdefault((item.identifier_type, item.normalized_value), item)
    return list(seen.values())


def _authenticate_credentials(
    credentials: HTTPAuthorizationCredentials | None,
) -> AuthenticatedCaller:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="A valid Supabase sign-in is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        user_uuid = verify_access_token(credentials.credentials)
        return AuthenticatedCaller(
            user_id=str(user_uuid),
            access_token=credentials.credentials,
        )
    except AuthConfigurationError as exc:
        logger.error("Auth configuration error: %s", exc.__class__.__name__)
        raise HTTPException(status_code=503, detail="Backend authentication is not configured.") from exc
    except AuthVerificationUnavailable as exc:
        logger.warning("Auth verification unavailable: %s", exc.__class__.__name__)
        raise HTTPException(status_code=503, detail="Authentication service is temporarily unavailable.") from exc
    except InvalidAccessToken as exc:
        METRICS.inc("auth_failures_total")
        logger.info("event=auth_rejected reason=%s", exc.__class__.__name__)
        raise HTTPException(
            status_code=401,
            detail="Your sign-in session is invalid or expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def get_authenticated_caller(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> AuthenticatedCaller:
    """Validate the incoming Supabase Bearer token and return caller ID plus token."""
    return _authenticate_credentials(credentials)


def get_current_user(caller: AuthenticatedCaller = Depends(get_authenticated_caller)) -> str:
    """Compatibility adapter returning verified user_id for legacy endpoints."""
    return caller.user_id


def _enforce_user_rate_limit(caller: AuthenticatedCaller, bucket: Literal["upload", "heavy", "query"]) -> None:
    """Enforce configurable per-user sliding-window limits on expensive endpoints."""
    cfg = load_settings()
    if not cfg.rate_limit_enabled:
        return
    limit = (
        cfg.rate_limit_upload_per_window
        if bucket == "upload"
        else (cfg.rate_limit_heavy_per_window if bucket == "heavy" else cfg.rate_limit_query_per_window)
    )
    allowed, retry_after = RATE_LIMITER.check(
        bucket=bucket,
        subject=caller.user_id,
        limit=limit,
        window_seconds=cfg.rate_limit_window_seconds,
    )
    if not allowed:
        METRICS.inc("rate_limited_total")
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded for this operation. Please retry shortly.",
            headers={"Retry-After": str(retry_after)},
        )


@app.middleware("http")
async def request_context_and_security_headers(request: Request, call_next):
    ctx_token, req_id = set_request_id(request.headers.get("X-Request-ID"))
    started = time.perf_counter()
    METRICS.inc("api_requests_total")
    try:
        response = await call_next(request)
    finally:
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        METRICS.observe_ms("api_request_ms", elapsed_ms)
        reset_request_id(ctx_token)
    response.headers["X-Request-ID"] = req_id
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.url.path.startswith("/api/") and request.url.path not in {"/api/search", "/api/health", "/api/health/live", "/api/health/ready"}:
        response.headers.setdefault("Cache-Control", "no-store")
    if response.status_code >= 500:
        METRICS.inc("api_errors_total")
    elif response.status_code == 401:
        METRICS.inc("auth_failures_total")
    logger.info(
        "event=http_request method=%s path=%s status=%s duration_ms=%.2f",
        request.method,
        request.url.path,
        response.status_code,
        elapsed_ms,
    )
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=list(load_settings().cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID", "Retry-After"],
)


class IngestRequest(BaseModel):
    paper_id: str = Field(min_length=1, max_length=500)

    @field_validator("paper_id")
    @classmethod
    def validate_paper_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or len(cleaned) > 500:
            raise ValueError("paper_id must be between 1 and 500 non-whitespace characters.")
        return cleaned


class RagRequest(BaseModel):
    question: str = Field(min_length=3, max_length=4000)
    paper_ids: list[str] = Field(default_factory=list, max_length=50)
    workspace_id: str | None = Field(default=None, max_length=100)

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3 or len(cleaned) > 4000:
            raise ValueError("question must be between 3 and 4000 non-whitespace characters.")
        return cleaned

    @field_validator("paper_ids")
    @classmethod
    def validate_paper_ids(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for item in values:
            stripped = item.strip()
            if not stripped or len(stripped) > 500:
                raise ValueError("Each paper_id must be between 1 and 500 non-whitespace characters.")
            cleaned.append(stripped)
        return cleaned


class CompareRequest(BaseModel):
    paper_ids: list[str] = Field(default_factory=list, max_length=10)
    workspace_id: str | None = Field(default=None, max_length=100)
    focus_question: str | None = Field(default=None, max_length=1000)

    @field_validator("paper_ids")
    @classmethod
    def validate_compare_paper_ids(cls, values: list[str]) -> list[str]:
        return RagRequest.validate_paper_ids(values)


class LiteratureReviewRequest(BaseModel):
    paper_ids: list[str] = Field(default_factory=list, max_length=50)
    workspace_id: str | None = Field(default=None, max_length=100)
    topic: str = Field(default="", max_length=500)
    scope: str = Field(default="comparative", max_length=50)
    structure: str = Field(default="thematic", max_length=50)
    citation_style: str = Field(default="apa", max_length=50)

    @field_validator("paper_ids")
    @classmethod
    def validate_review_paper_ids(cls, values: list[str]) -> list[str]:
        return RagRequest.validate_paper_ids(values)


class WorkspaceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    color: str = Field(default="blue", max_length=20)
    pinned: bool = False
    notes: str = Field(default="", max_length=100_000)
    preferences: dict[str, Any] = Field(default_factory=dict)


class WorkspaceUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    color: str | None = Field(default=None, max_length=20)
    pinned: bool | None = None
    notes: str | None = Field(default=None, max_length=100_000)
    preferences: dict[str, Any] | None = None


class WorkspacePaperRequest(BaseModel):
    paper_id: str = Field(min_length=1, max_length=500)
    folder_id: str | None = Field(default=None, max_length=100)
    reading_status: str = Field(default="to_read", max_length=30)


class WorkspacePaperStateUpdateRequest(BaseModel):
    folder_id: str | None = Field(default=None, max_length=100)
    clear_folder: bool = False
    reading_status: str | None = Field(default=None, max_length=30)
    notes: str | None = Field(default=None, max_length=50_000)


class WorkspaceFolderRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class WorkspaceMilestoneCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    target_date: str | None = Field(default=None, max_length=20)


class WorkspaceMilestoneUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    target_date: str | None = Field(default=None, max_length=20)
    clear_target_date: bool = False
    completed: bool | None = None


class WorkspaceChatSessionCreateRequest(BaseModel):
    title: str = Field(default="New Research Session", min_length=1, max_length=200)
    scope_mode: str = Field(default="workspace", max_length=30)
    scoped_paper_ids: list[str] = Field(default_factory=list, max_length=50)


class WorkspaceChatSessionUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    pinned: bool | None = None
    scope_mode: str | None = Field(default=None, max_length=30)
    scoped_paper_ids: list[str] | None = Field(default=None, max_length=50)


class WorkspaceChatMessageCreateRequest(BaseModel):
    role: str = Field(min_length=1, max_length=20)
    content: str = Field(min_length=1, max_length=50_000)
    answer_type: str | None = Field(default=None, max_length=40)
    citations: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    related_concepts: list[str] = Field(default_factory=list, max_length=30)
    scoped_paper_ids: list[str] = Field(default_factory=list, max_length=50)


def _serialize_workspace(ws: Any) -> dict[str, Any]:
    return {
        "id": str(ws.workspace_id),
        "name": ws.name,
        "description": ws.description,
        "color": getattr(ws, "color", "blue") or "blue",
        "pinned": bool(getattr(ws, "pinned", False)),
        "notes": getattr(ws, "notes", "") or "",
        "preferences": getattr(ws, "preferences", {}) or {},
        "created_at": ws.created_at,
        "updated_at": ws.updated_at,
    }


def _serialize_folder(folder: Any) -> dict[str, Any]:
    return {
        "id": str(folder.folder_id),
        "workspace_id": str(folder.workspace_id),
        "name": folder.name,
        "is_default": bool(folder.is_default),
        "sort_order": int(folder.sort_order),
        "created_at": folder.created_at,
        "updated_at": folder.updated_at,
    }


def _serialize_paper_state(st: Any) -> dict[str, Any]:
    return {
        "workspace_id": str(st.workspace_id),
        "paper_id": str(st.paper_id),
        "folder_id": str(st.folder_id) if st.folder_id else None,
        "reading_status": st.reading_status,
        "notes": st.notes,
        "added_at": st.added_at,
        "updated_at": st.updated_at,
    }


def _serialize_milestone(m: Any) -> dict[str, Any]:
    return {
        "id": str(m.milestone_id),
        "workspace_id": str(m.workspace_id),
        "title": m.title,
        "description": m.description,
        "target_date": m.target_date,
        "completed": bool(m.completed),
        "completed_at": m.completed_at,
        "sort_order": int(m.sort_order),
        "created_at": m.created_at,
        "updated_at": m.updated_at,
    }


def _serialize_chat_session(s: Any) -> dict[str, Any]:
    return {
        "id": str(s.session_id),
        "workspace_id": str(s.workspace_id),
        "title": s.title,
        "scope_mode": s.scope_mode,
        "scoped_paper_ids": list(s.scoped_paper_ids),
        "pinned": bool(s.pinned),
        "created_at": s.created_at,
        "updated_at": s.updated_at,
    }


def _serialize_chat_message(msg: Any) -> dict[str, Any]:
    return {
        "id": str(msg.message_id),
        "session_id": str(msg.session_id),
        "workspace_id": str(msg.workspace_id),
        "role": msg.role,
        "content": msg.content,
        "answer_type": msg.answer_type,
        "citations": list(msg.citations),
        "related_concepts": list(msg.related_concepts),
        "scoped_paper_ids": list(msg.scoped_paper_ids),
        "created_at": msg.created_at,
    }


def _serialize_asset(asset: PaperAssetRecord) -> dict[str, Any]:
    return {
        "id": str(asset.asset_id),
        "paper_id": str(asset.paper_id),
        "asset_kind": asset.asset_kind,
        "storage_bucket": asset.storage_bucket,
        "storage_path": asset.storage_path,
        "file_name": asset.file_name,
        "content_type": asset.content_type,
        "byte_size": asset.byte_size,
        "checksum_sha256": asset.checksum_sha256,
        "version_number": asset.version_number,
        "processing_status": asset.processing_status,
        "published_generation_id": asset.published_generation_id,
        "error_message": asset.error_message,
        "created_at": asset.created_at,
        "updated_at": asset.updated_at,
    }


def _derive_processing_status(
    ingestion_record: dict[str, Any] | None,
    asset: PaperAssetRecord | None = None,
) -> str:
    raw_status = str((ingestion_record or {}).get("status") or "")
    if raw_status == "ready":
        return "indexed"
    if raw_status == "failed":
        return "failed"
    if raw_status in {"downloading", "extracting", "indexing"} or (
        raw_status == "metadata_available" and bool((ingestion_record or {}).get("job_id"))
    ):
        return "processing"
    if asset is not None:
        return asset.processing_status
    return "uploaded"


def _enqueue_private_asset_ingestion(
    caller: AuthenticatedCaller,
    background_tasks: BackgroundTasks,
    *,
    paper_uuid: str,
    worker_metadata: dict[str, Any],
    legacy_keys: tuple[str, ...],
    asset: PaperAssetRecord,
    force_reclaim: bool = False,
    force_rebuild: bool = False,
) -> dict[str, Any]:
    """Claim durable ingestion lease and queue private Storage PDF processing through ingest_paper."""
    try:
        record, should_enqueue = claim_ingestion_status(
            caller.user_id,
            paper_uuid,
            provider_metadata=worker_metadata,
            legacy_keys=legacy_keys,
            force_reclaim=force_reclaim,
        )
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if should_enqueue:
        claimed_job_id = str(record.get("job_id") or "")

        def _fetch_private_pdf() -> FsPath:
            return download_private_pdf_to_temp(
                caller,
                bucket=asset.storage_bucket,
                object_path=asset.storage_path,
            )

        def _sync_asset_status(proc_status: str, pub_gen: str | None, err_msg: str | None) -> None:
            update_paper_asset_status(
                caller,
                asset.asset_id,
                processing_status=proc_status,
                published_generation_id=pub_gen,
                error_message=err_msg,
                clear_error=err_msg is None,
            )

        try:
            background_tasks.add_task(
                ingest_paper,
                caller.user_id,
                paper_uuid,
                provider_metadata=worker_metadata,
                job_id=claimed_job_id,
                force_rebuild=force_rebuild,
                private_pdf_fetcher=_fetch_private_pdf,
                on_asset_status=_sync_asset_status,
            )
        except Exception as exc:
            release_failed_claim(caller.user_id, paper_uuid, expected_job_id=claimed_job_id)
            try:
                update_paper_asset_status(
                    caller,
                    asset.asset_id,
                    processing_status="failed",
                    error_message="Private PDF ingestion could not be scheduled.",
                )
            except PaperIdentityError:
                pass
            raise HTTPException(status_code=503, detail="Paper ingestion could not be scheduled.") from exc
    return record


def _resolve_single_paper_for_caller(caller: AuthenticatedCaller, raw_paper_id: str) -> str:
    try:
        parsed = parse_external_identifier(raw_paper_id)
    except InvalidIdentifierError:
        parsed = None
    if parsed is not None and parsed.kind == "internal_uuid" and parsed.uuid_value is not None:
        try:
            stored = get_owned_paper(caller, parsed.uuid_value)
        except PaperIdentityError as exc:
            _raise_identity_http_error(exc)
        if stored is None:
            raise HTTPException(status_code=404, detail="Paper not found.")
        return str(stored.paper_id)
    if parsed is not None and parsed.identifier is not None:
        try:
            lookup = lookup_paper_ids_by_identifiers(caller, [parsed.identifier])
            if lookup is not None:
                return str(lookup.paper_id)
            return raw_paper_id
        except IdentityConfigurationError:
            return raw_paper_id
        except PaperIdentityError as exc:
            _raise_identity_http_error(exc)
    return raw_paper_id


def _resolve_scope_paper_ids_for_caller(
    caller: AuthenticatedCaller,
    *,
    workspace_id: str | None = None,
    paper_ids: Sequence[str] | None = None,
) -> list[str]:
    if workspace_id is not None and workspace_id.strip():
        try:
            return list(
                resolve_authorized_paper_uuids(
                    caller,
                    workspace_id=workspace_id.strip(),
                    paper_ids=paper_ids,
                )
            )
        except PaperIdentityError as exc:
            _raise_identity_http_error(exc)

    explicit = [pid.strip() for pid in (paper_ids or ()) if isinstance(pid, str) and pid.strip()]
    if not explicit:
        return []
    resolved: list[str] = []
    for raw_pid in explicit:
        try:
            parsed = parse_external_identifier(raw_pid)
        except InvalidIdentifierError:
            parsed = None
        if parsed is not None and parsed.kind == "internal_uuid" and parsed.uuid_value is not None:
            try:
                stored = get_owned_paper(caller, parsed.uuid_value)
            except PaperIdentityError as exc:
                _raise_identity_http_error(exc)
            if stored is None:
                continue
            resolved.append(str(stored.paper_id))
        elif parsed is not None and parsed.identifier is not None:
            try:
                lookup = lookup_paper_ids_by_identifiers(caller, [parsed.identifier])
                resolved.append(str(lookup.paper_id) if lookup is not None else raw_pid)
            except IdentityConfigurationError:
                resolved.append(raw_pid)
            except PaperIdentityError as exc:
                _raise_identity_http_error(exc)
        else:
            resolved.append(raw_pid)
    return list(dict.fromkeys(resolved))


@app.get("/")
def root():
    return {"message": "ResearchGraph AI API", "health": "/api/health"}


@app.get("/api/health")
def health():
    return health_status()


@app.get("/api/health/live")
def health_live():
    return liveness_status()


@app.get("/api/health/ready")
def health_ready():
    code, payload = readiness_status()
    return JSONResponse(status_code=code, content=payload)


@app.get("/api/diagnostics")
def diagnostics(caller: AuthenticatedCaller = Depends(get_authenticated_caller)):
    if os.getenv("RG_DIAGNOSTICS_ENABLED", "false").strip().lower() != "true":
        raise HTTPException(status_code=404, detail="Diagnostics endpoint is disabled.")
    return {
        "caller_id": caller.user_id,
        "metrics": METRICS.snapshot(),
    }


def _enforce_smoke_ai_controls(caller: AuthenticatedCaller) -> None:
    """Enforce operator allowlist and process-local per-user + aggregate rate caps for AI smoke checks."""
    cfg = load_settings()
    if not cfg.operator_user_ids:
        raise HTTPException(
            status_code=403,
            detail="Operator allowlist (RG_OPERATOR_USER_IDS) is not configured; AI smoke checks are disabled.",
        )
    if caller.user_id.strip().lower() not in cfg.operator_user_ids:
        raise HTTPException(
            status_code=403,
            detail="Operator authorization is required to run AI smoke checks.",
        )
    # Always enforce spend/rate caps on /api/diagnostics/smoke-ai even if general RATE_LIMIT_ENABLED=false.
    user_allowed, user_retry = RATE_LIMITER.check(
        bucket="smoke_ai_user",
        subject=caller.user_id.strip().lower(),
        limit=min(cfg.rate_limit_heavy_per_window, 5),
        window_seconds=cfg.rate_limit_window_seconds,
    )
    if not user_allowed:
        METRICS.inc("rate_limited_total")
        raise HTTPException(
            status_code=429,
            detail="User rate limit exceeded for AI smoke checks.",
            headers={"Retry-After": str(user_retry)},
        )
    aggregate_allowed, aggregate_retry = RATE_LIMITER.check(
        bucket="smoke_ai_process_aggregate",
        subject="process_local",
        limit=cfg.smoke_ai_global_per_window,
        window_seconds=cfg.rate_limit_window_seconds,
    )
    if not aggregate_allowed:
        METRICS.inc("rate_limited_total")
        raise HTTPException(
            status_code=429,
            detail="Process-local aggregate rate limit exceeded for AI smoke checks.",
            headers={"Retry-After": str(aggregate_retry)},
        )


@app.post("/api/diagnostics/smoke-ai")
def diagnostics_smoke_ai(
    test_embeddings: bool = Query(default=True),
    test_llm: bool = Query(default=True),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    """Explicit operator-authorized smoke check for embedding and LLM provider calls."""
    if os.getenv("RG_DIAGNOSTICS_ENABLED", "false").strip().lower() != "true":
        raise HTTPException(status_code=404, detail="Diagnostics endpoint is disabled.")
    _enforce_smoke_ai_controls(caller)
    return {
        "caller_id": caller.user_id,
        **run_ai_smoke_test(test_embeddings=test_embeddings, test_llm=test_llm),
    }


def _lookup_paper_details_response(caller: AuthenticatedCaller, cleaned_id: str) -> dict[str, Any]:
    try:
        parsed = parse_external_identifier(cleaned_id)
    except InvalidIdentifierError:
        parsed = None

    if parsed is not None and parsed.kind == "internal_uuid":
        assert parsed.uuid_value is not None
        try:
            stored = get_owned_paper(caller, parsed.uuid_value)
            if stored is None:
                raise HTTPException(status_code=404, detail="Paper not found.")
            aliases = get_identifiers_for_paper(caller, parsed.uuid_value)
            return stored_paper_to_metadata_dict(stored, aliases)
        except PaperIdentityError as exc:
            _raise_identity_http_error(exc)

    if parsed is not None and parsed.identifier is not None and parsed.identifier.identifier_type in {
        "pmid",
        "pmcid",
        "isbn",
        "other",
    }:
        try:
            lookup = lookup_paper_ids_by_identifiers(caller, [parsed.identifier])
            if lookup is None:
                raise HTTPException(
                    status_code=404,
                    detail="Paper identifier was not found in your library or supported public indexes.",
                )
            stored = get_owned_paper(caller, lookup.paper_id)
            if stored is None:
                raise HTTPException(status_code=404, detail="Paper not found.")
            aliases = get_identifiers_for_paper(caller, lookup.paper_id)
            return stored_paper_to_metadata_dict(stored, aliases or lookup.matched_identifiers)
        except PaperIdentityError as exc:
            _raise_identity_http_error(exc)

    try:
        metadata = get_paper_metadata(cleaned_id)
    except PaperNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PipelineError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    aliases = extract_paper_identifiers(metadata)
    if not aliases and parsed is not None and parsed.identifier is not None:
        aliases = [parsed.identifier]
    internal_paper_id: str | None = None
    if aliases:
        try:
            lookup = lookup_paper_ids_by_identifiers(caller, aliases)
            if lookup is not None:
                internal_paper_id = str(lookup.paper_id)
        except PaperIdentityError as exc:
            _raise_identity_http_error(exc)
    response_meta = dict(metadata)
    response_meta["internal_paper_id"] = internal_paper_id
    return response_meta


def _lookup_paper_status_response(caller: AuthenticatedCaller, cleaned_paper_id: str) -> dict[str, Any]:
    try:
        parsed = parse_external_identifier(cleaned_paper_id)
    except InvalidIdentifierError:
        parsed = None

    if parsed is not None and parsed.kind == "internal_uuid":
        assert parsed.uuid_value is not None
        try:
            stored = get_owned_paper(caller, parsed.uuid_value)
            if stored is None:
                raise HTTPException(status_code=404, detail="Paper not found.")
            aliases = get_identifiers_for_paper(caller, parsed.uuid_value)
        except PaperIdentityError as exc:
            _raise_identity_http_error(exc)
        ext_hint = None
        if isinstance(stored.metadata, dict):
            raw_ext_hint = stored.metadata.get("external_id")
            if isinstance(raw_ext_hint, str) and raw_ext_hint.strip() and not is_valid_uuid(raw_ext_hint.strip()):
                ext_hint = raw_ext_hint.strip()
        if ext_hint is None and isinstance(stored.source_url, str) and stored.source_url.strip():
            if not is_valid_uuid(stored.source_url.strip()):
                ext_hint = stored.source_url.strip()
        legacy_keys = _candidate_legacy_keys(
            aliases,
            {"external_id": ext_hint} if ext_hint else None,
        )
        record = get_ingestion_status_for_caller(
            caller.user_id,
            paper_uuid=parsed.uuid_value,
            legacy_keys=legacy_keys,
        )
        if not record:
            return {
                "paper_id": parsed.uuid_value,
                "canonical_paper_id": parsed.uuid_value,
                "status": "discovered",
                "message": "This paper has not been added to the research index.",
            }
        enriched = dict(record)
        enriched["processing_status"] = _derive_processing_status(record)
        return enriched

    if parsed is not None and parsed.identifier is not None:
        try:
            lookup = lookup_paper_ids_by_identifiers(caller, [parsed.identifier])
            if lookup is not None:
                resolved_uuid = str(lookup.paper_id)
                aliases = get_identifiers_for_paper(caller, resolved_uuid)
                legacy_keys = _candidate_legacy_keys(
                    aliases or [parsed.identifier],
                    raw_input=cleaned_paper_id,
                )
                record = get_ingestion_status_for_caller(
                    caller.user_id,
                    paper_uuid=resolved_uuid,
                    legacy_keys=legacy_keys,
                )
                if not record:
                    return {
                        "paper_id": resolved_uuid,
                        "canonical_paper_id": resolved_uuid,
                        "status": "discovered",
                        "message": "This paper has not been added to the research index.",
                    }
                return record
        except PaperIdentityError as exc:
            _raise_identity_http_error(exc)

        legacy_keys = _candidate_legacy_keys([parsed.identifier], raw_input=cleaned_paper_id)
        record = get_ingestion_status_for_caller(caller.user_id, legacy_keys=legacy_keys)
        if not record:
            return {
                "paper_id": cleaned_paper_id,
                "status": "discovered",
                "message": "This paper has not been added to the research index.",
            }
        return record

    record = get_ingestion_status(caller.user_id, cleaned_paper_id)
    if not record:
        return {
            "paper_id": cleaned_paper_id,
            "status": "discovered",
            "message": "This paper has not been added to the research index.",
        }
    return record


@app.get("/api/paper")
def paper_details_by_id(
    id: str = Query(..., min_length=1, max_length=500),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    cleaned_id = _clean_text(id, "id", min_len=1, max_len=500)
    return _lookup_paper_details_response(caller, cleaned_id)


@app.get("/api/paper-status")
def paper_status_by_id(
    paper_id: str = Query(..., min_length=1, max_length=500),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    cleaned_paper_id = _clean_text(paper_id, "paper_id", min_len=1, max_len=500)
    return _lookup_paper_status_response(caller, cleaned_paper_id)


@app.get("/api/search")
def search_papers(
    q: str = Query(..., min_length=1, max_length=500),
    limit: int = Query(10, ge=1, le=50),
):
    cleaned_query = _clean_text(q, "q", min_len=1, max_len=500)
    try:
        return {"papers": search_openalex(cleaned_query, limit)}
    except PipelineError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/papers/ingest", status_code=202)
def ingest(
    request: IngestRequest,
    background_tasks: BackgroundTasks,
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    _enforce_user_rate_limit(caller, "heavy")
    try:
        parsed = parse_external_identifier(request.paper_id)
    except InvalidIdentifierError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    paper_uuid: str
    worker_metadata: dict[str, Any]
    legacy_keys: tuple[str, ...]

    try:
        if parsed.kind == "internal_uuid":
            # Branch D: UUID resolved strictly through caller-owned Supabase records.
            assert parsed.uuid_value is not None
            stored = get_owned_paper(caller, parsed.uuid_value)
            if stored is None:
                raise HTTPException(status_code=404, detail="Paper not found.")
            aliases = get_identifiers_for_paper(caller, parsed.uuid_value)
            worker_metadata = _prepare_owned_worker_metadata(stored, aliases)
            paper_uuid = str(stored.paper_id)
            legacy_keys = _candidate_legacy_keys(aliases, worker_metadata)
        elif parsed.identifier is not None and parsed.identifier.identifier_type in {"pmid", "pmcid", "isbn", "other"}:
            # Branch A: Lookup existing caller-owned non-OpenAlex/arXiv alias; reject unknown safely (Branch C).
            lookup = lookup_paper_ids_by_identifiers(caller, [parsed.identifier])
            if lookup is None:
                raise HTTPException(
                    status_code=404,
                    detail="Paper identifier was not found in your library or supported public indexes.",
                )
            stored = get_owned_paper(caller, lookup.paper_id)
            if stored is None:
                raise HTTPException(status_code=404, detail="Paper not found.")
            aliases = get_identifiers_for_paper(caller, lookup.paper_id)
            worker_metadata = _prepare_owned_worker_metadata(stored, aliases)
            paper_uuid = str(stored.paper_id)
            legacy_keys = _candidate_legacy_keys(aliases or [parsed.identifier], worker_metadata, request.paper_id)
        else:
            # Branch B: Supported DOI / OpenAlex / arXiv identifier -> fetch provider metadata then resolve synchronously.
            provider_meta = get_paper_metadata(request.paper_id)
            extracted = extract_paper_identifiers(provider_meta)
            identifiers_to_resolve = _dedupe_identifiers_ordered(
                ([parsed.identifier] if parsed.identifier is not None else []) + extracted
            )
            paper_input = map_provider_metadata_to_input(provider_meta)
            resolution = resolve_or_create_paper(
                access_token=caller.access_token,
                identifiers=identifiers_to_resolve,
                paper=paper_input,
            )
            paper_uuid = str(resolution.paper_id)
            worker_metadata = dict(provider_meta)
            legacy_keys = _candidate_legacy_keys(identifiers_to_resolve, worker_metadata, request.paper_id)
    except HTTPException:
        raise
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    except PaperNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    private_fetcher = None
    asset_callback = None
    if worker_metadata.get("access_type") == "private_upload":
        try:
            latest_asset = get_latest_paper_asset(caller, paper_uuid)
        except PaperIdentityError as exc:
            _raise_identity_http_error(exc)
        if latest_asset is None:
            raise HTTPException(status_code=404, detail="No private PDF asset was found for this paper.")
        return _enqueue_private_asset_ingestion(
            caller,
            background_tasks,
            paper_uuid=paper_uuid,
            worker_metadata=worker_metadata,
            legacy_keys=legacy_keys,
            asset=latest_asset,
        )

    try:
        record, should_enqueue = claim_ingestion_status(
            caller.user_id,
            paper_uuid,
            provider_metadata=worker_metadata,
            legacy_keys=legacy_keys,
        )
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    if should_enqueue:
        claimed_job_id = str(record.get("job_id") or "")
        try:
            background_tasks.add_task(
                ingest_paper,
                caller.user_id,
                paper_uuid,
                provider_metadata=worker_metadata,
                job_id=claimed_job_id,
            )
        except Exception as exc:
            release_failed_claim(caller.user_id, paper_uuid, expected_job_id=claimed_job_id)
            raise HTTPException(status_code=503, detail="Paper ingestion could not be scheduled.") from exc
    return record


@app.get("/api/papers/{paper_id:path}/status")
def paper_status(
    paper_id: str = Path(..., min_length=1, max_length=500),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    cleaned_paper_id = _clean_text(paper_id, "paper_id", min_len=1, max_len=500)
    return _lookup_paper_status_response(caller, cleaned_paper_id)


@app.get("/api/papers")
def owned_papers_list(
    limit: int = Query(100, ge=1, le=500),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        stored_list = list_owned_papers(caller, limit=limit)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    items: list[dict[str, Any]] = []
    for stored in stored_list:
        uid = str(stored.paper_id)
        status_row = get_ingestion_status(caller.user_id, uid)
        items.append({
            "id": uid,
            "external_id": (stored.metadata or {}).get("external_id") if isinstance(stored.metadata, dict) else None,
            "title": stored.title,
            "authors": (stored.metadata or {}).get("authors", []) if isinstance(stored.metadata, dict) else [],
            "year": stored.publication_year,
            "venue": stored.venue,
            "abstract": stored.abstract or "",
            "doi": (stored.metadata or {}).get("doi") if isinstance(stored.metadata, dict) else None,
            "source_url": stored.source_url,
            "pdf_url": stored.pdf_url,
            "open_access": stored.open_access,
            "access_type": stored.access_type,
            "ingestion_status": status_row.get("status") if isinstance(status_row, dict) else "discovered",
            "vector_ready": bool(status_row.get("vector_ready")) if isinstance(status_row, dict) else False,
            "graph_ready": bool(status_row.get("graph_ready")) if isinstance(status_row, dict) else False,
        })
    return {"papers": items}


@app.get("/api/workspaces")
def workspaces_list(caller: AuthenticatedCaller = Depends(get_authenticated_caller)):
    try:
        items = list_owned_workspaces(caller)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {"workspaces": [_serialize_workspace(ws) for ws in items]}


@app.post("/api/workspaces", status_code=201)
def workspaces_create(
    request: WorkspaceCreateRequest,
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        ws = create_owned_workspace(
            caller,
            name=request.name,
            description=request.description,
            color=request.color,
            pinned=request.pinned,
            notes=request.notes,
            preferences=request.preferences,
        )
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return _serialize_workspace(ws)


@app.patch("/api/workspaces/{workspace_id}")
def workspaces_update(
    request: WorkspaceUpdateRequest,
    workspace_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        ws = update_owned_workspace(
            caller,
            workspace_id,
            name=request.name,
            description=request.description,
            color=request.color,
            pinned=request.pinned,
            notes=request.notes,
            preferences=request.preferences,
        )
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return _serialize_workspace(ws)


@app.delete("/api/workspaces/{workspace_id}")
def workspaces_delete(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        delete_owned_workspace(caller, workspace_id)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {"id": workspace_id, "deleted": True}


@app.get("/api/workspaces/{workspace_id}/organizer")
def workspace_organizer_bundle(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        bundle = get_workspace_organizer_bundle(caller, workspace_id)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {
        "workspace": _serialize_workspace(bundle["workspace"]),
        "folders": [_serialize_folder(f) for f in bundle["folders"]],
        "paper_states": [_serialize_paper_state(ps) for ps in bundle["paper_states"]],
        "milestones": [_serialize_milestone(m) for m in bundle["milestones"]],
        "chat_sessions": [_serialize_chat_session(cs) for cs in bundle["chat_sessions"]],
    }


@app.get("/api/workspaces/{workspace_id}/folders")
def workspace_folders_list(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        folders = list_workspace_folders(caller, workspace_id)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {"workspace_id": workspace_id, "folders": [_serialize_folder(f) for f in folders]}


@app.post("/api/workspaces/{workspace_id}/folders", status_code=201)
def workspace_folders_create(
    request: WorkspaceFolderRequest,
    workspace_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        folder = create_workspace_folder(caller, workspace_id, name=request.name)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return _serialize_folder(folder)


@app.patch("/api/workspaces/{workspace_id}/folders/{folder_id}")
def workspace_folders_rename(
    request: WorkspaceFolderRequest,
    workspace_id: str = Path(..., min_length=1, max_length=100),
    folder_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        folder = rename_workspace_folder(caller, workspace_id, folder_id, name=request.name)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return _serialize_folder(folder)


@app.delete("/api/workspaces/{workspace_id}/folders/{folder_id}")
def workspace_folders_delete(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    folder_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        delete_workspace_folder(caller, workspace_id, folder_id)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {"workspace_id": workspace_id, "folder_id": folder_id, "deleted": True}


@app.post("/api/workspaces/{workspace_id}/papers/upload", status_code=202)
async def workspace_papers_upload(
    background_tasks: BackgroundTasks,
    workspace_id: str = Path(..., min_length=1, max_length=100),
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    authors: str | None = Form(default=None),
    publication_year: str | None = Form(default=None),
    abstract: str | None = Form(default=None),
    doi: str | None = Form(default=None),
    external_id: str | None = Form(default=None),
    folder_id: str | None = Form(default=None),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    """Authenticate caller, validate PDF, upload to private Storage, record asset, and enqueue ingestion."""
    _enforce_user_rate_limit(caller, "upload")
    try:
        ws = get_owned_workspace(caller, workspace_id)
        if ws is None:
            raise WorkspaceNotFoundError("Workspace not found.")

        verified_folder = None
        cleaned_folder_id = folder_id.strip() if isinstance(folder_id, str) and folder_id.strip() else None
        if cleaned_folder_id is not None:
            verified_folder = get_workspace_folder(caller, ws.workspace_id, cleaned_folder_id)
            if verified_folder is None:
                raise WorkspaceResourceNotFoundError("Destination folder does not belong to this workspace.")

        staged = await stage_and_validate_pdf_upload(file)
    except PaperIdentityError as exc:
        METRICS.inc("pdf_upload_failures_total")
        _raise_identity_http_error(exc)

    uploaded_object_path: str | None = None
    try:
        parsed_year: int | None = None
        if isinstance(publication_year, str) and publication_year.strip():
            try:
                candidate_year = int(publication_year.strip())
            except ValueError as exc:
                raise PrivateAssetValidationError("publication_year must be a 4-digit year.", status_code=422) from exc
            if candidate_year < 1000 or candidate_year > 3000:
                raise PrivateAssetValidationError("publication_year must be between 1000 and 3000.", status_code=422)
            parsed_year = candidate_year

        cleaned_title = (
            (title.strip() if isinstance(title, str) and title.strip() else None)
            or staged.title_hint
            or FsPath(staged.file_name).stem.replace("_", " ").replace("-", " ").strip()
            or "Uploaded Research Paper"
        )[:2000]
        parsed_authors = [
            a.strip()[:120]
            for a in (authors or "").split(",")
            if a.strip()
        ] or list(staged.authors_hint)
        explicit_abstract = abstract.strip()[:20000] if isinstance(abstract, str) and abstract.strip() else None
        cleaned_abstract = explicit_abstract or staged.abstract_hint

        raw_identifier_input = (
            (doi.strip() if isinstance(doi, str) and doi.strip() else None)
            or (external_id.strip() if isinstance(external_id, str) and external_id.strip() else None)
        )
        doi_str: str | None = None
        source_provider = "manual_upload"
        if raw_identifier_input:
            parsed_ext = parse_external_identifier(raw_identifier_input)
            if parsed_ext.kind == "internal_uuid" or parsed_ext.identifier is None:
                raise PrivateAssetValidationError(
                    "External identifier must be a valid DOI, arXiv, OpenAlex, PMID, PMCID, ISBN, or custom string (not a paper UUID).",
                    status_code=422,
                )
            identifiers_to_resolve = [parsed_ext.identifier]
            if parsed_ext.identifier.identifier_type == "doi":
                doi_str = parsed_ext.identifier.normalized_value
        else:
            identifiers_to_resolve = [normalize_other(f"upload:{staged.checksum_sha256[:32]}")]

        paper_input = PaperMetadataInput(
            title=cleaned_title,
            abstract=cleaned_abstract,
            publication_year=parsed_year,
            source_provider=source_provider,
            open_access=False,
            access_type="private_upload",
            metadata={
                "authors": [{"name": a, "id": None} for a in parsed_authors],
                **({"abstract_provenance": staged.abstract_provenance} if not explicit_abstract and staged.abstract_provenance else {}),
                **({"doi": doi_str} if doi_str else {}),
                "private_upload": True,
            },
        )
        resolution = resolve_or_create_paper(
            access_token=caller.access_token,
            identifiers=identifiers_to_resolve,
            paper=paper_input,
        )
        existing_stored = get_owned_paper(caller, resolution.paper_id)
        stored_paper = mark_paper_as_private_upload(
            caller,
            resolution.paper_id,
            title=cleaned_title,
            authors=parsed_authors,
            publication_year=parsed_year,
            abstract=cleaned_abstract,
            doi=doi_str,
            existing_paper=existing_stored,
        )
        paper_uuid = str(stored_paper.paper_id)

        matching_asset = find_matching_asset_by_checksum(caller, stored_paper.paper_id, staged.checksum_sha256)
        duplicate_reused = matching_asset is not None
        if matching_asset is not None:
            asset = matching_asset
        else:
            existing_assets = list_paper_assets(caller, stored_paper.paper_id)
            next_version = max((a.version_number for a in existing_assets), default=0) + 1
            generated_path = build_private_storage_path(caller.user_id, stored_paper.paper_id)
            upload_private_pdf_object(
                caller,
                bucket=PRIVATE_STORAGE_BUCKET,
                object_path=generated_path,
                file_path=staged.temp_path,
                content_type=staged.content_type,
            )
            uploaded_object_path = generated_path
            try:
                asset = create_paper_asset_record(
                    caller,
                    paper_id=stored_paper.paper_id,
                    storage_path=generated_path,
                    file_name=staged.file_name,
                    byte_size=staged.byte_size,
                    checksum_sha256=staged.checksum_sha256,
                    content_type=staged.content_type,
                    version_number=next_version,
                    processing_status="uploaded",
                )
            except Exception:
                # Roll back ONLY the newly created Storage object; never delete pre-existing assets
                if uploaded_object_path:
                    try:
                        delete_private_pdf_object(
                            caller,
                            bucket=PRIVATE_STORAGE_BUCKET,
                            object_path=uploaded_object_path,
                        )
                    except PaperIdentityError:
                        pass
                raise

        try:
            add_paper_to_workspace(
                caller,
                workspace_id=ws.workspace_id,
                paper_id=stored_paper.paper_id,
                folder_id=verified_folder.folder_id if verified_folder else None,
            )
        except Exception:
            if uploaded_object_path:
                try:
                    delete_private_pdf_object(
                        caller,
                        bucket=PRIVATE_STORAGE_BUCKET,
                        object_path=uploaded_object_path,
                    )
                except PaperIdentityError:
                    pass
            raise

        aliases = get_identifiers_for_paper(caller, stored_paper.paper_id) or tuple(identifiers_to_resolve)
        worker_metadata = _prepare_owned_worker_metadata(stored_paper, aliases)
        legacy_keys = _candidate_legacy_keys(aliases, worker_metadata)
        force_ingest = (not duplicate_reused) or asset.processing_status == "failed"
        ingestion_record = _enqueue_private_asset_ingestion(
            caller,
            background_tasks,
            paper_uuid=paper_uuid,
            worker_metadata=worker_metadata,
            legacy_keys=legacy_keys,
            asset=asset,
            force_reclaim=force_ingest,
            force_rebuild=not duplicate_reused,
        )

        serialized_paper = stored_paper_to_metadata_dict(stored_paper, aliases)
        serialized_paper["pdf_url"] = None
        serialized_paper["open_access"] = False
        serialized_paper["access_type"] = "private_upload"
        serialized_paper["ingestion_status"] = ingestion_record.get("status", "metadata_available")
        serialized_paper["processing_status"] = _derive_processing_status(ingestion_record, asset)
        serialized_paper["asset_id"] = str(asset.asset_id)

        return {
            "paper_id": paper_uuid,
            "workspace_id": str(ws.workspace_id),
            "folder_id": str(verified_folder.folder_id) if verified_folder else None,
            "paper": serialized_paper,
            "asset": _serialize_asset(asset),
            "duplicate_reused": duplicate_reused,
            "processing_status": serialized_paper["processing_status"],
            "ingestion": ingestion_record,
        }
    except HTTPException:
        raise
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    finally:
        staged.cleanup()


@app.post("/api/workspaces/{workspace_id}/papers/{paper_id}/retry", status_code=202)
def workspace_paper_retry_ingestion(
    background_tasks: BackgroundTasks,
    workspace_id: str = Path(..., min_length=1, max_length=100),
    paper_id: str = Path(..., min_length=1, max_length=500),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    """Retry ingestion for an authorized private PDF asset without duplicating paper identity."""
    _enforce_user_rate_limit(caller, "heavy")
    try:
        ws = get_owned_workspace(caller, workspace_id)
        if ws is None:
            raise WorkspaceNotFoundError("Workspace not found.")
        resolved_paper_id = _resolve_single_paper_for_caller(caller, _clean_text(paper_id, "paper_id"))
        if not is_valid_uuid(resolved_paper_id):
            raise HTTPException(status_code=404, detail="Paper not found.")
        ws_paper_ids = set(list_workspace_paper_uuids(caller, ws.workspace_id))
        if normalize_uuid(resolved_paper_id) not in ws_paper_ids:
            raise HTTPException(status_code=404, detail="Paper is not attached to this workspace.")
        stored = get_owned_paper(caller, resolved_paper_id)
        if stored is None:
            raise HTTPException(status_code=404, detail="Paper not found.")
        asset = get_latest_paper_asset(caller, stored.paper_id)
        if asset is None:
            raise HTTPException(status_code=404, detail="No private PDF asset found for this paper.")
        aliases = get_identifiers_for_paper(caller, stored.paper_id)
        worker_metadata = _prepare_owned_worker_metadata(stored, aliases)
        legacy_keys = _candidate_legacy_keys(aliases, worker_metadata)
        record = _enqueue_private_asset_ingestion(
            caller,
            background_tasks,
            paper_uuid=str(stored.paper_id),
            worker_metadata=worker_metadata,
            legacy_keys=legacy_keys,
            asset=asset,
            force_reclaim=True,
            force_rebuild=False,
        )
        return {
            "paper_id": str(stored.paper_id),
            "asset": _serialize_asset(asset),
            "processing_status": _derive_processing_status(record, asset),
            "ingestion": record,
        }
    except HTTPException:
        raise
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)


@app.get("/api/workspaces/{workspace_id}/papers/{paper_id}/asset")
def workspace_paper_asset_metadata(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    paper_id: str = Path(..., min_length=1, max_length=500),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        ws = get_owned_workspace(caller, workspace_id)
        if ws is None:
            raise WorkspaceNotFoundError("Workspace not found.")
        resolved_paper_id = _resolve_single_paper_for_caller(caller, _clean_text(paper_id, "paper_id"))
        if not is_valid_uuid(resolved_paper_id):
            raise HTTPException(status_code=404, detail="Paper not found.")
        ws_paper_ids = set(list_workspace_paper_uuids(caller, ws.workspace_id))
        if normalize_uuid(resolved_paper_id) not in ws_paper_ids:
            raise HTTPException(status_code=404, detail="Paper is not attached to this workspace.")
        asset = get_latest_paper_asset(caller, resolved_paper_id)
        if asset is None:
            raise PrivateAssetNotFoundError("No private PDF asset found for this paper.")
        status_rec = get_ingestion_status(caller.user_id, str(asset.paper_id))
        return {
            "asset": _serialize_asset(asset),
            "processing_status": _derive_processing_status(status_rec, asset),
            "ingestion": status_rec,
        }
    except HTTPException:
        raise
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)


def _serve_authorized_private_pdf(
    caller: AuthenticatedCaller,
    *,
    paper_uuid: str,
    disposition: Literal["inline", "attachment"],
    mode: Literal["stream", "signed_url"],
):
    asset = get_latest_paper_asset(caller, paper_uuid)
    if asset is None:
        raise PrivateAssetNotFoundError("No private PDF asset found for this paper.")
    if mode == "signed_url":
        signed_url = create_private_pdf_signed_url(
            caller,
            bucket=asset.storage_bucket,
            object_path=asset.storage_path,
            expires_in=120,
        )
        return JSONResponse(
            content={
                "url": signed_url,
                "expires_in": 120,
                "file_name": asset.file_name,
            },
            headers={"Cache-Control": "private, no-store, no-cache, must-revalidate"},
        )

    temp_pdf = download_private_pdf_to_temp(
        caller,
        bucket=asset.storage_bucket,
        object_path=asset.storage_path,
    )
    safe_filename = sanitize_pdf_filename(asset.file_name).replace('"', "")

    def _stream_and_cleanup():
        try:
            with temp_pdf.open("rb") as fh:
                while True:
                    chunk = fh.read(64 * 1024)
                    if not chunk:
                        break
                    yield chunk
        finally:
            temp_pdf.unlink(missing_ok=True)

    return StreamingResponse(
        _stream_and_cleanup(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="{safe_filename}"',
            "Cache-Control": "private, no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.get("/api/workspaces/{workspace_id}/papers/{paper_id}/pdf")
def workspace_paper_pdf_access(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    paper_id: str = Path(..., min_length=1, max_length=500),
    disposition: Literal["inline", "attachment"] = Query(default="inline"),
    mode: Literal["stream", "signed_url"] = Query(default="stream"),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        ws = get_owned_workspace(caller, workspace_id)
        if ws is None:
            raise WorkspaceNotFoundError("Workspace not found.")
        resolved_paper_id = _resolve_single_paper_for_caller(caller, _clean_text(paper_id, "paper_id"))
        if not is_valid_uuid(resolved_paper_id):
            raise HTTPException(status_code=404, detail="Paper not found.")
        ws_paper_ids = set(list_workspace_paper_uuids(caller, ws.workspace_id))
        if normalize_uuid(resolved_paper_id) not in ws_paper_ids:
            raise HTTPException(status_code=404, detail="Paper is not attached to this workspace.")
        return _serve_authorized_private_pdf(
            caller,
            paper_uuid=normalize_uuid(resolved_paper_id),
            disposition=disposition,
            mode=mode,
        )
    except HTTPException:
        raise
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)


@app.delete("/api/workspaces/{workspace_id}/papers/{paper_id}/assets/{asset_id}")
def workspace_paper_asset_delete(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    paper_id: str = Path(..., min_length=1, max_length=500),
    asset_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        ws = get_owned_workspace(caller, workspace_id)
        if ws is None:
            raise WorkspaceNotFoundError("Workspace not found.")
        resolved_paper_id = _resolve_single_paper_for_caller(caller, _clean_text(paper_id, "paper_id"))
        if not is_valid_uuid(resolved_paper_id):
            raise HTTPException(status_code=404, detail="Paper not found.")
        ws_paper_ids = set(list_workspace_paper_uuids(caller, ws.workspace_id))
        if normalize_uuid(resolved_paper_id) not in ws_paper_ids:
            raise HTTPException(status_code=404, detail="Paper is not attached to this workspace.")
        deleted = delete_paper_asset_record(caller, resolved_paper_id, asset_id)
        remaining_assets = list_paper_assets(caller, resolved_paper_id)
        purge_result: dict[str, Any] | None = None
        if not remaining_assets:
            stored_paper = get_owned_paper(caller, resolved_paper_id)
            if stored_paper is not None and stored_paper.access_type == "private_upload":
                try:
                    purge_result = purge_paper_index_data(caller.user_id, str(stored_paper.paper_id))
                except PipelineError:
                    purge_result = {"vector_purged": False, "graph_purged": False}
        return {
            "deleted": True,
            "asset_id": str(deleted.asset_id),
            "paper_id": str(deleted.paper_id),
            "index_purged": bool(purge_result),
        }
    except HTTPException:
        raise
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)


@app.get("/api/workspaces/{workspace_id}/papers")
def workspace_papers_list(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        paper_uuids = list_workspace_paper_uuids(caller, workspace_id)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {"workspace_id": workspace_id, "paper_ids": list(paper_uuids)}


@app.post("/api/workspaces/{workspace_id}/papers", status_code=201)
def workspace_papers_add(
    request: WorkspacePaperRequest,
    workspace_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    resolved_paper_id = _resolve_single_paper_for_caller(caller, _clean_text(request.paper_id, "paper_id"))
    try:
        added_uuid = add_paper_to_workspace(
            caller,
            workspace_id=workspace_id,
            paper_id=resolved_paper_id,
            folder_id=request.folder_id,
            reading_status=request.reading_status,
        )
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {"workspace_id": workspace_id, "paper_id": added_uuid}


@app.patch("/api/workspaces/{workspace_id}/papers/{paper_id}")
def workspace_papers_update_state(
    request: WorkspacePaperStateUpdateRequest,
    workspace_id: str = Path(..., min_length=1, max_length=100),
    paper_id: str = Path(..., min_length=1, max_length=500),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    resolved_paper_id = _resolve_single_paper_for_caller(caller, _clean_text(paper_id, "paper_id"))
    try:
        updated = update_workspace_paper_state(
            caller,
            workspace_id,
            resolved_paper_id,
            folder_id=request.folder_id,
            clear_folder=request.clear_folder,
            reading_status=request.reading_status,
            notes=request.notes,
        )
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return _serialize_paper_state(updated)


@app.delete("/api/workspaces/{workspace_id}/papers/{paper_id}")
def workspace_papers_remove(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    paper_id: str = Path(..., min_length=1, max_length=500),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    resolved_paper_id = _resolve_single_paper_for_caller(caller, _clean_text(paper_id, "paper_id"))
    try:
        remove_paper_from_workspace(caller, workspace_id=workspace_id, paper_id=resolved_paper_id)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {"workspace_id": workspace_id, "paper_id": resolved_paper_id, "removed": True}


@app.get("/api/workspaces/{workspace_id}/milestones")
def workspace_milestones_list(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        items = list_workspace_milestones(caller, workspace_id)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {"workspace_id": workspace_id, "milestones": [_serialize_milestone(m) for m in items]}


@app.post("/api/workspaces/{workspace_id}/milestones", status_code=201)
def workspace_milestones_create(
    request: WorkspaceMilestoneCreateRequest,
    workspace_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        item = create_workspace_milestone(
            caller,
            workspace_id,
            title=request.title,
            description=request.description,
            target_date=request.target_date,
        )
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return _serialize_milestone(item)


@app.patch("/api/workspaces/{workspace_id}/milestones/{milestone_id}")
def workspace_milestones_update(
    request: WorkspaceMilestoneUpdateRequest,
    workspace_id: str = Path(..., min_length=1, max_length=100),
    milestone_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        item = update_workspace_milestone(
            caller,
            workspace_id,
            milestone_id,
            title=request.title,
            description=request.description,
            target_date=request.target_date,
            clear_target_date=request.clear_target_date,
            completed=request.completed,
        )
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return _serialize_milestone(item)


@app.delete("/api/workspaces/{workspace_id}/milestones/{milestone_id}")
def workspace_milestones_delete(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    milestone_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        delete_workspace_milestone(caller, workspace_id, milestone_id)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {"workspace_id": workspace_id, "milestone_id": milestone_id, "deleted": True}


@app.get("/api/workspaces/{workspace_id}/chat/sessions")
def workspace_chat_sessions_list(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        sessions = list_workspace_chat_sessions(caller, workspace_id)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {"workspace_id": workspace_id, "sessions": [_serialize_chat_session(s) for s in sessions]}


@app.post("/api/workspaces/{workspace_id}/chat/sessions", status_code=201)
def workspace_chat_sessions_create(
    request: WorkspaceChatSessionCreateRequest,
    workspace_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        session = create_workspace_chat_session(
            caller,
            workspace_id,
            title=request.title,
            scope_mode=request.scope_mode,
            scoped_paper_ids=request.scoped_paper_ids,
        )
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return _serialize_chat_session(session)


@app.patch("/api/workspaces/{workspace_id}/chat/sessions/{session_id}")
def workspace_chat_sessions_update(
    request: WorkspaceChatSessionUpdateRequest,
    workspace_id: str = Path(..., min_length=1, max_length=100),
    session_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        session = update_workspace_chat_session(
            caller,
            workspace_id,
            session_id,
            title=request.title,
            pinned=request.pinned,
            scope_mode=request.scope_mode,
            scoped_paper_ids=request.scoped_paper_ids,
        )
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return _serialize_chat_session(session)


@app.delete("/api/workspaces/{workspace_id}/chat/sessions/{session_id}")
def workspace_chat_sessions_delete(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    session_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        delete_workspace_chat_session(caller, workspace_id, session_id)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {"workspace_id": workspace_id, "session_id": session_id, "deleted": True}


@app.get("/api/workspaces/{workspace_id}/chat/sessions/{session_id}/messages")
def workspace_chat_messages_list(
    workspace_id: str = Path(..., min_length=1, max_length=100),
    session_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        msgs = list_workspace_chat_messages(caller, workspace_id, session_id)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return {"workspace_id": workspace_id, "session_id": session_id, "messages": [_serialize_chat_message(m) for m in msgs]}


@app.post("/api/workspaces/{workspace_id}/chat/sessions/{session_id}/messages", status_code=201)
def workspace_chat_messages_create(
    request: WorkspaceChatMessageCreateRequest,
    workspace_id: str = Path(..., min_length=1, max_length=100),
    session_id: str = Path(..., min_length=1, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        msg = append_workspace_chat_message(
            caller,
            workspace_id,
            session_id,
            role=request.role,
            content=request.content,
            answer_type=request.answer_type,
            citations=request.citations,
            related_concepts=request.related_concepts,
            scoped_paper_ids=request.scoped_paper_ids,
        )
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
    return _serialize_chat_message(msg)


@app.get("/api/papers/{paper_id:path}/chunks")
def paper_chunks(
    paper_id: str = Path(..., min_length=1, max_length=500),
    limit: int = Query(100, ge=1, le=500),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    cleaned_paper_id = _clean_text(paper_id, "paper_id", min_len=1, max_len=500)
    resolved_id = _resolve_single_paper_for_caller(caller, cleaned_paper_id)
    try:
        return {"paper_id": resolved_id, "chunks": get_paper_chunks(caller.user_id, resolved_id, limit)}
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/graph/paper/{paper_id:path}")
def graph_for_paper(
    paper_id: str = Path(..., min_length=1, max_length=500),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    cleaned_paper_id = _clean_text(paper_id, "paper_id", min_len=1, max_len=500)
    resolved_id = _resolve_single_paper_for_caller(caller, cleaned_paper_id)
    try:
        return get_graph_for_paper(caller.user_id, resolved_id)
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/graph/search")
def graph_search(
    q: str = Query(..., min_length=1, max_length=200),
    limit: int = Query(20, ge=1, le=100),
    workspace_id: str | None = Query(default=None, max_length=100),
    entity_type: str | None = Query(default=None, max_length=40),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    cleaned_query = _clean_text(q, "q", min_len=1, max_len=200)
    cleaned_entity_type = _clean_text(entity_type, "entity_type", min_len=1, max_len=40) if entity_type and entity_type.strip() else None
    paper_scope: list[str] | None = None
    if workspace_id is not None and workspace_id.strip():
        paper_scope = _resolve_scope_paper_ids_for_caller(caller, workspace_id=workspace_id.strip())
        if not paper_scope:
            return {"results": []}
    try:
        search_kwargs: dict[str, Any] = {}
        if paper_scope is not None:
            search_kwargs["paper_ids"] = paper_scope
        if cleaned_entity_type is not None:
            search_kwargs["entity_type"] = cleaned_entity_type
        results = get_graph_search(caller.user_id, cleaned_query, limit, **search_kwargs)
        return {"results": results}
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/graph/discover")
def graph_discover(
    workspace_id: str | None = Query(default=None, max_length=100),
    paper_ids: str | None = Query(default=None, max_length=2000),
    q: str | None = Query(default=None, max_length=200),
    entity_type: str | None = Query(default=None, max_length=40),
    relation_type: str | None = Query(default=None, max_length=40),
    max_hops: int = Query(2, ge=1, le=2),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    parsed_paper_ids = (
        [item.strip() for item in paper_ids.split(",") if item.strip()]
        if paper_ids and paper_ids.strip()
        else None
    )
    authorized_scope = _resolve_scope_paper_ids_for_caller(
        caller,
        workspace_id=workspace_id.strip() if workspace_id and workspace_id.strip() else None,
        paper_ids=parsed_paper_ids,
    )
    if not authorized_scope:
        return {
            "indexed": False,
            "graph_consistent": False,
            "paper_ids": [],
            "shared_entities": [],
            "graph_connections": [],
            "multihop_paths": [],
            "research_capabilities": {
                "methods": [], "models": [], "datasets": [], "algorithms": [],
                "tasks": [], "metrics": [], "findings": [], "concepts": [],
                "shared_entities": [], "per_paper_entities": {}, "preliminary_gap_candidates": [],
            },
        }
    clean_q = _clean_text(q, "q", min_len=1, max_len=200) if q and q.strip() else None
    clean_etype = _clean_text(entity_type, "entity_type", min_len=1, max_len=40) if entity_type and entity_type.strip() else None
    clean_rtype = _clean_text(relation_type, "relation_type", min_len=1, max_len=40) if relation_type and relation_type.strip() else None
    try:
        return discover_graph_insights(
            caller.user_id,
            paper_ids=authorized_scope,
            query=clean_q,
            entity_type=clean_etype,
            relation_type=clean_rtype,
            max_hops=max_hops,
        )
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/graph")
def graph_all(
    limit: int = Query(500, ge=1, le=2000),
    workspace_id: str | None = Query(default=None, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    paper_scope: list[str] | None = None
    if workspace_id is not None and workspace_id.strip():
        paper_scope = _resolve_scope_paper_ids_for_caller(caller, workspace_id=workspace_id.strip())
        if not paper_scope:
            return {"nodes": [], "edges": [], "indexed": False, "graph_consistent": False}
    try:
        if paper_scope is not None:
            return get_graph(caller.user_id, limit, paper_ids=paper_scope)
        return get_graph(caller.user_id, limit)
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/graph/paper")
def graph_for_paper_by_id(
    paper_id: str = Query(..., min_length=1, max_length=500),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    cleaned_paper_id = _clean_text(paper_id, "paper_id", min_len=1, max_len=500)
    resolved_id = _resolve_single_paper_for_caller(caller, cleaned_paper_id)
    try:
        return get_graph_for_paper(caller.user_id, resolved_id)
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/rag/query")
def rag(request: RagRequest, caller: AuthenticatedCaller = Depends(get_authenticated_caller)):
    _enforce_user_rate_limit(caller, "query")
    authorized_ids = _resolve_scope_paper_ids_for_caller(
        caller,
        workspace_id=request.workspace_id,
        paper_ids=request.paper_ids,
    )
    started = time.perf_counter()
    try:
        res = query_research(caller.user_id, request.question, authorized_ids)
        METRICS.observe_ms("rag_query_ms", (time.perf_counter() - started) * 1000.0)
        return res
    except PaperNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/papers/{paper_id:path}/pdf")
def paper_pdf_access(
    paper_id: str = Path(..., min_length=1, max_length=500),
    disposition: Literal["inline", "attachment"] = Query(default="inline"),
    mode: Literal["stream", "signed_url"] = Query(default="stream"),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        resolved_paper_id = _resolve_single_paper_for_caller(caller, _clean_text(paper_id, "paper_id"))
        if not is_valid_uuid(resolved_paper_id):
            raise HTTPException(status_code=404, detail="Paper not found.")
        return _serve_authorized_private_pdf(
            caller,
            paper_uuid=normalize_uuid(resolved_paper_id),
            disposition=disposition,
            mode=mode,
        )
    except HTTPException:
        raise
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)


# Keep the established paper-detail route compatible with existing clients.
@app.get("/api/papers/{paper_id:path}")
def paper_details(
    paper_id: str = Path(..., min_length=1, max_length=500),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    cleaned_paper_id = _clean_text(paper_id, "paper_id", min_len=1, max_len=500)
    return _lookup_paper_details_response(caller, cleaned_paper_id)


# Legacy chat endpoint now delegates to genuine retrieval and never returns a canned answer.
@app.post("/api/chat")
def legacy_chat(
    query: str = Query(..., min_length=3, max_length=4000),
    paper_ids: list[str] = Query(default=[], max_length=50),
    workspace_id: str | None = Query(default=None, max_length=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    cleaned_query = _clean_text(query, "query", min_len=3, max_len=4000)
    cleaned_paper_ids = _clean_paper_id_list(paper_ids)
    _enforce_user_rate_limit(caller, "query")
    authorized_ids = _resolve_scope_paper_ids_for_caller(
        caller,
        workspace_id=workspace_id,
        paper_ids=cleaned_paper_ids,
    )
    try:
        return query_research(caller.user_id, cleaned_query, authorized_ids)
    except PaperNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/literature-review")
def literature_review(
    request: LiteratureReviewRequest,
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    _enforce_user_rate_limit(caller, "heavy")
    authorized_ids = _resolve_scope_paper_ids_for_caller(
        caller,
        workspace_id=request.workspace_id,
        paper_ids=request.paper_ids,
    )
    try:
        return generate_literature_review(
            caller.user_id,
            authorized_ids,
            topic=request.topic,
            scope=request.scope,
            structure=request.structure,
            citation_style=request.citation_style,
        )
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/compare")
def compare_papers(
    request: CompareRequest,
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    _enforce_user_rate_limit(caller, "heavy")
    authorized_ids = _resolve_scope_paper_ids_for_caller(
        caller,
        workspace_id=request.workspace_id,
        paper_ids=request.paper_ids,
    )
    if len(authorized_ids) < 2 or len(authorized_ids) > 10:
        raise HTTPException(
            status_code=422,
            detail="Select between 2 and 10 authorized papers to compare using RAG and Knowledge Graph.",
        )
    try:
        return run_compare_papers(
            caller.user_id,
            authorized_ids,
            focus_question=request.focus_question,
        )
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


class DeliverableSaveRequest(BaseModel):
    workflow_type: Literal[
        "literature_review",
        "paper_comparison",
        "research_gap_analysis",
        "research_question_analysis",
        "methodology_discovery",
        "dataset_discovery",
        "model_analysis",
    ]
    title: str = Field(..., min_length=1, max_length=240)
    question: str = Field(default="", max_length=2000)
    status: Literal["completed", "partial", "insufficient_evidence", "failed"] = "completed"
    workspace_id: str | None = Field(default=None, max_length=120)
    paper_ids: list[str] = Field(default_factory=list, max_length=50)
    output_payload: dict[str, Any] = Field(default_factory=dict)
    citations: list[dict[str, Any]] = Field(default_factory=list, max_length=50)


@app.post("/api/workflows/run")
def workflows_run(
    request: WorkflowRequest,
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    _enforce_user_rate_limit(caller, "heavy")
    authorized_ids = _resolve_scope_paper_ids_for_caller(
        caller,
        workspace_id=request.workspace_id,
        paper_ids=request.paper_ids,
    )
    started = time.perf_counter()
    try:
        result = run_research_workflow(caller.user_id, request, authorized_ids)
        METRICS.observe_ms("workflow_run_ms", (time.perf_counter() - started) * 1000.0)
    except PipelineError as exc:
        raise HTTPException(status_code=422 if "requires" in str(exc).lower() else 503, detail=str(exc)) from exc

    if request.save_deliverable and result.status in {"completed", "partial"}:
        try:
            saved = create_workflow_deliverable(
                caller,
                workflow_type=result.workflow_type,
                title=request.deliverable_title or f"{result.workflow_type.replace('_', ' ').title()}: {result.question[:80]}",
                question=result.question,
                status=result.status,
                workspace_id=request.workspace_id,
                scoped_paper_ids=authorized_ids,
                output_payload=result.model_dump(mode="json", exclude={"evidence_ledger"}),
                citations=result.citations,
            )
            result.deliverable_id = saved["id"]
        except PaperIdentityError as exc:
            result.limitations.append(f"Deliverable could not be persisted to cloud storage ({exc}); transient result returned.")
    return result.model_dump(mode="json")


@app.post("/api/workflows/deliverables")
def workflows_save_deliverable(
    request: DeliverableSaveRequest,
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    authorized_ids = _resolve_scope_paper_ids_for_caller(
        caller,
        workspace_id=request.workspace_id,
        paper_ids=request.paper_ids,
    )
    try:
        return create_workflow_deliverable(
            caller,
            workflow_type=request.workflow_type,
            title=request.title,
            question=request.question,
            status=request.status,
            workspace_id=request.workspace_id,
            scoped_paper_ids=authorized_ids,
            output_payload=request.output_payload,
            citations=request.citations,
        )
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)


@app.get("/api/workflows/deliverables")
def workflows_list_deliverables(
    workspace_id: str | None = Query(default=None, max_length=120),
    workflow_type: str | None = Query(default=None, max_length=60),
    limit: int = Query(default=30, ge=1, le=100),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        return {
            "deliverables": list_workflow_deliverables(
                caller,
                workspace_id=workspace_id,
                workflow_type=workflow_type,
                limit=limit,
            )
        }
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)


@app.get("/api/workflows/deliverables/{deliverable_id}")
def workflows_get_deliverable(
    deliverable_id: str = Path(..., min_length=1, max_length=120),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        return get_workflow_deliverable(caller, deliverable_id)
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)


@app.delete("/api/workflows/deliverables/{deliverable_id}")
def workflows_delete_deliverable(
    deliverable_id: str = Path(..., min_length=1, max_length=120),
    caller: AuthenticatedCaller = Depends(get_authenticated_caller),
):
    try:
        delete_workflow_deliverable(caller, deliverable_id)
        return {"deleted": True, "id": deliverable_id}
    except PaperIdentityError as exc:
        _raise_identity_http_error(exc)
