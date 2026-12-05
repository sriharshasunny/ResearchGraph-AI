from __future__ import annotations

import logging
import os
from typing import Any, NoReturn, Sequence

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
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
        parse_external_identifier,
    )
except ImportError:  # Supports Render's backend-root execution: uvicorn main:app
    from identifiers import (
        InvalidIdentifierError,
        NormalizedIdentifier,
        is_valid_uuid,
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
        StoredPaperRecord,
        get_identifiers_for_paper,
        get_owned_paper,
        lookup_paper_ids_by_identifiers,
        map_provider_metadata_to_input,
        resolve_or_create_paper,
        stored_paper_to_metadata_dict,
    )
except ImportError:  # Supports Render's backend-root execution: uvicorn main:app
    from paper_identity import (
        AliasConflictError,
        IdentityAuthenticationError,
        IdentityConfigurationError,
        IdentityServiceUnavailable,
        IdentityValidationError,
        PaperIdentityError,
        StoredPaperRecord,
        get_identifiers_for_paper,
        get_owned_paper,
        lookup_paper_ids_by_identifiers,
        map_provider_metadata_to_input,
        resolve_or_create_paper,
        stored_paper_to_metadata_dict,
    )

try:
    from .pipeline import (
        PaperNotFound,
        PipelineError,
        claim_ingestion_status,
        extract_paper_identifiers,
        get_graph_for_paper,
        get_graph,
        get_graph_search,
        get_ingestion_status,
        get_ingestion_status_for_caller,
        get_paper_chunks,
        get_paper_metadata,
        health_status,
        ingest_paper,
        query_research,
        release_failed_claim,
        search_openalex,
    )
except ImportError:  # Supports Render's backend-root command: uvicorn main:app
    from pipeline import (
        PaperNotFound,
        PipelineError,
        claim_ingestion_status,
        extract_paper_identifiers,
        get_graph_for_paper,
        get_graph,
        get_graph_search,
        get_ingestion_status,
        get_ingestion_status_for_caller,
        get_paper_chunks,
        get_paper_metadata,
        health_status,
        ingest_paper,
        query_research,
        release_failed_claim,
        search_openalex,
    )

logger = logging.getLogger("researchgraph.api")

app = FastAPI(title="ResearchGraph AI Backend", version="2.1.0")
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
    logger.error(
        "Unhandled exception on %s %s (%s)",
        request.method,
        request.url.path,
        exc.__class__.__name__,
    )
    return JSONResponse(status_code=500, content={"detail": "An internal server error occurred."})


def _raise_identity_http_error(exc: Exception) -> NoReturn:
    if isinstance(exc, AliasConflictError):
        raise exc from exc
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
        logger.info("Rejected invalid access token: %s", exc.__class__.__name__)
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


app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if origin.strip()],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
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


@app.get("/")
def root():
    return {"message": "ResearchGraph AI API", "health": "/api/health"}


@app.get("/api/health")
def health():
    return health_status()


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
        return record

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


@app.get("/api/papers/{paper_id:path}/chunks")
def paper_chunks(
    paper_id: str = Path(..., min_length=1, max_length=500),
    limit: int = Query(100, ge=1, le=500),
    user_id: str = Depends(get_current_user),
):
    cleaned_paper_id = _clean_text(paper_id, "paper_id", min_len=1, max_len=500)
    try:
        return {"paper_id": cleaned_paper_id, "chunks": get_paper_chunks(user_id, cleaned_paper_id, limit)}
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/graph/paper/{paper_id:path}")
def graph_for_paper(
    paper_id: str = Path(..., min_length=1, max_length=500),
    user_id: str = Depends(get_current_user),
):
    cleaned_paper_id = _clean_text(paper_id, "paper_id", min_len=1, max_len=500)
    try:
        return get_graph_for_paper(user_id, cleaned_paper_id)
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/graph/search")
def graph_search(
    q: str = Query(..., min_length=1, max_length=200),
    limit: int = Query(20, ge=1, le=100),
    user_id: str = Depends(get_current_user),
):
    cleaned_query = _clean_text(q, "q", min_len=1, max_len=200)
    try:
        return {"results": get_graph_search(user_id, cleaned_query, limit)}
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/graph")
def graph_all(
    limit: int = Query(500, ge=1, le=2000),
    user_id: str = Depends(get_current_user),
):
    try:
        return get_graph(user_id, limit)
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/graph/paper")
def graph_for_paper_by_id(
    paper_id: str = Query(..., min_length=1, max_length=500),
    user_id: str = Depends(get_current_user),
):
    cleaned_paper_id = _clean_text(paper_id, "paper_id", min_len=1, max_len=500)
    try:
        return get_graph_for_paper(user_id, cleaned_paper_id)
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/rag/query")
def rag(request: RagRequest, user_id: str = Depends(get_current_user)):
    try:
        return query_research(user_id, request.question, request.paper_ids)
    except PaperNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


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
    user_id: str = Depends(get_current_user),
):
    cleaned_query = _clean_text(query, "query", min_len=3, max_len=4000)
    cleaned_paper_ids = _clean_paper_id_list(paper_ids)
    try:
        return query_research(user_id, cleaned_query, cleaned_paper_ids)
    except PaperNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PipelineError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/literature-review")
def literature_review(_user_id: str = Depends(get_current_user)):
    raise HTTPException(status_code=501, detail="Literature review generation is not yet connected to indexed evidence.")


@app.post("/api/compare")
def compare_papers(_user_id: str = Depends(get_current_user)):
    raise HTTPException(status_code=501, detail="Paper comparison generation is not yet connected to indexed evidence.")
