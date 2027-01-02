"""Transactional Supabase paper identity resolution service."""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
import json
import logging
import os
import re
from typing import Any, Literal, Sequence
from urllib.parse import urlparse
import uuid

import requests

logger = logging.getLogger("researchgraph.paper_identity")

try:
    from .auth import AuthenticatedCaller
except ImportError:  # Supports backend-root execution: uvicorn main:app
    from auth import AuthenticatedCaller

try:
    from .identifiers import (
        ALLOWED_SOURCE_PROVIDERS,
        InvalidIdentifierError,
        NormalizedIdentifier,
        SUPPORTED_IDENTIFIER_TYPES,
        is_valid_uuid,
        normalize_identifier,
        normalize_uuid,
        parse_external_identifier,
        serialize_identifier_records,
    )
except ImportError:  # Supports backend-root execution: uvicorn main:app
    from identifiers import (
        ALLOWED_SOURCE_PROVIDERS,
        InvalidIdentifierError,
        NormalizedIdentifier,
        SUPPORTED_IDENTIFIER_TYPES,
        is_valid_uuid,
        normalize_identifier,
        normalize_uuid,
        parse_external_identifier,
        serialize_identifier_records,
    )

SourceProvider = Literal["openalex", "arxiv", "crossref", "manual_upload", "other"]
AccessType = Literal["open_access_pdf", "abstract_only", "metadata_only", "private_upload", "unknown"]
PaperIdentifier = NormalizedIdentifier

ALLOWED_ACCESS_TYPES = {"open_access_pdf", "abstract_only", "metadata_only", "private_upload", "unknown"}
_LOOKUP_BATCH_SIZE = 20
_WORKSPACES_SELECT_COLUMNS = (
    "id,owner_id,name,description,color,pinned,notes,preferences,archived_at,created_at,updated_at"
)
WORKSPACE_ALLOWED_COLORS = {"blue", "violet", "emerald", "amber", "rose", "cyan"}
WORKSPACE_ALLOWED_READING_STATUSES = {"to_read", "reading", "completed"}
WORKSPACE_ALLOWED_CHAT_SCOPE_MODES = {"workspace", "folder", "selected"}
DEFAULT_WORKSPACE_FOLDER_NAMES: tuple[str, ...] = (
    "Core Literature",
    "Methods & Baselines",
    "Datasets & Evaluation",
)
_VIRTUAL_FOLDER_NAMES = {"all papers", "unfiled"}


class PaperIdentityError(RuntimeError):
    """Base error for paper identity resolution failures."""


class IdentityConfigurationError(PaperIdentityError):
    """Supabase URL or publishable key configuration is missing or invalid."""


class IdentityAuthenticationError(PaperIdentityError):
    """Caller access token is missing or rejected by Supabase."""


class IdentityValidationError(PaperIdentityError):
    """Supplied identifiers or paper metadata failed validation."""


class AliasConflictError(PaperIdentityError):
    """Supplied identifiers map to more than one existing paper for the owner."""

    def __init__(self, message: str, conflicting_paper_ids: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.conflicting_paper_ids = conflicting_paper_ids


class IdentityServiceUnavailable(PaperIdentityError):
    """Supabase PostgREST RPC endpoint could not be reached or failed transiently."""


class WorkspaceNotFoundError(PaperIdentityError):
    """Requested workspace does not exist or is not owned by the caller."""


class WorkspaceResourceNotFoundError(PaperIdentityError):
    """Requested workspace folder, paper membership, milestone, or chat session was not found."""


class WorkspaceConflictError(PaperIdentityError):
    """Workspace resource violates uniqueness or state invariants."""


@dataclass(frozen=True, slots=True)
class PaperMetadataInput:
    title: str = "Untitled paper"
    abstract: str | None = None
    publication_year: int | None = None
    venue: str | None = None
    source_provider: SourceProvider = "other"
    source_url: str | None = None
    pdf_url: str | None = None
    open_access: bool | None = None
    access_type: AccessType = "metadata_only"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PaperResolutionResult:
    paper_id: uuid.UUID
    created: bool
    identifiers: tuple[NormalizedIdentifier, ...]


@dataclass(frozen=True, slots=True)
class StoredPaperRecord:
    paper_id: uuid.UUID
    owner_id: uuid.UUID
    title: str
    abstract: str | None = None
    publication_year: int | None = None
    venue: str | None = None
    source_provider: str = "other"
    source_url: str | None = None
    pdf_url: str | None = None
    open_access: bool | None = None
    access_type: str = "metadata_only"
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True, slots=True)
class PaperLookupResult:
    paper_id: uuid.UUID
    identifiers: tuple[NormalizedIdentifier, ...]
    matched_identifiers: tuple[NormalizedIdentifier, ...]


@dataclass(frozen=True, slots=True)
class WorkspaceRecord:
    workspace_id: uuid.UUID
    owner_id: uuid.UUID
    name: str
    description: str = ""
    archived_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    color: str = "blue"
    pinned: bool = False
    notes: str = ""
    preferences: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class WorkspaceFolderRecord:
    folder_id: uuid.UUID
    workspace_id: uuid.UUID
    owner_id: uuid.UUID
    name: str
    is_default: bool = False
    sort_order: int = 0
    created_at: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True, slots=True)
class WorkspacePaperStateRecord:
    workspace_id: uuid.UUID
    paper_id: uuid.UUID
    owner_id: uuid.UUID
    folder_id: uuid.UUID | None = None
    reading_status: str = "to_read"
    notes: str = ""
    added_at: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True, slots=True)
class WorkspaceMilestoneRecord:
    milestone_id: uuid.UUID
    workspace_id: uuid.UUID
    owner_id: uuid.UUID
    title: str
    description: str = ""
    target_date: str | None = None
    completed: bool = False
    completed_at: str | None = None
    sort_order: int = 0
    created_at: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True, slots=True)
class WorkspaceChatSessionRecord:
    session_id: uuid.UUID
    workspace_id: uuid.UUID
    owner_id: uuid.UUID
    title: str
    scope_mode: str = "workspace"
    scoped_paper_ids: tuple[str, ...] = ()
    pinned: bool = False
    created_at: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True, slots=True)
class WorkspaceChatMessageRecord:
    message_id: uuid.UUID
    session_id: uuid.UUID
    workspace_id: uuid.UUID
    owner_id: uuid.UUID
    role: str
    content: str
    answer_type: str | None = None
    citations: list[dict[str, Any]] = field(default_factory=list)
    related_concepts: list[str] = field(default_factory=list)
    scoped_paper_ids: tuple[str, ...] = ()
    created_at: str | None = None


@dataclass(frozen=True, slots=True)
class ResearcherProfileRecord:
    owner_id: uuid.UUID
    full_name: str = ""
    role_title: str = ""
    affiliation: str = ""
    bio: str = ""
    orcid: str = ""
    scholar_url: str = ""
    visibility: Literal["public", "private"] = "private"
    research_fields: tuple[str, ...] = ()
    created_at: str | None = None
    updated_at: str | None = None


def _supabase_rpc_config() -> tuple[str, str]:
    raw_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    parsed = urlparse(raw_url)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path not in ("", "/")
        or parsed.params
        or parsed.query
        or parsed.fragment
    ):
        raise IdentityConfigurationError("SUPABASE_URL must be the HTTPS URL of the Supabase project.")
    publishable_key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
    if not publishable_key:
        raise IdentityConfigurationError(
            "SUPABASE_PUBLISHABLE_KEY is required for authenticated Supabase RPC calls."
        )
    return f"{parsed.scheme}://{parsed.netloc}", publishable_key


def _validated_identifiers(
    identifiers: Sequence[NormalizedIdentifier],
    *,
    allow_empty: bool = False,
) -> tuple[NormalizedIdentifier, ...]:
    if isinstance(identifiers, (str, bytes)):
        raise IdentityValidationError("Identifiers must be provided as a sequence of NormalizedIdentifier items.")
    if not identifiers:
        if allow_empty:
            return ()
        raise IdentityValidationError("At least one normalized identifier is required.")
    if len(identifiers) > 50:
        raise IdentityValidationError("At most 50 identifiers can be resolved in one call.")

    deduped: dict[tuple[str, str], NormalizedIdentifier] = {}
    for item in identifiers:
        if not isinstance(item, NormalizedIdentifier):
            raise IdentityValidationError("Each identifier must be a NormalizedIdentifier instance.")
        try:
            # Re-run typed Stage 8A validation on original_value so malformed or forged
            # normalized_value fields cannot reach the database.
            checked = normalize_identifier(item.identifier_type, item.original_value)
        except InvalidIdentifierError as exc:
            raise IdentityValidationError(str(exc)) from exc
        if checked.normalized_value != item.normalized_value:
            raise IdentityValidationError(
                f"Mismatched normalized_value for {item.identifier_type} identifier."
            )
        deduped.setdefault((checked.identifier_type, checked.normalized_value), checked)
    return tuple(deduped.values())


def _validate_caller(caller: AuthenticatedCaller) -> tuple[str, str]:
    if not isinstance(caller, AuthenticatedCaller):
        raise IdentityAuthenticationError("An authenticated caller with a valid access token is required.")
    try:
        caller_uuid = normalize_uuid(caller.user_id)
    except InvalidIdentifierError as exc:
        raise IdentityAuthenticationError("Authenticated caller user_id is invalid.") from exc
    token = caller.access_token.strip() if isinstance(caller.access_token, str) else ""
    if not token:
        raise IdentityAuthenticationError("An authenticated Supabase access token is required.")
    return caller_uuid, token


def _postgrest_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _parse_json_dict(response: requests.Response) -> dict[str, Any]:
    try:
        body = response.json()
        return body if isinstance(body, dict) else {}
    except ValueError:
        return {}


_PAPERS_SELECT_COLUMNS = (
    "id,owner_id,title,abstract,publication_year,venue,"
    "source_provider,source_url,pdf_url,open_access,access_type,"
    "metadata,created_at,updated_at"
)


def _postgrest_request(
    method: str,
    *,
    project_url: str,
    publishable_key: str,
    access_token: str | None = None,
    api_key: str | None = None,
    resource: str,
    params: dict[str, str] | None = None,
    json_body: dict[str, Any] | list[dict[str, Any]] | None = None,
    prefer: str | None = None,
) -> list[dict[str, Any]]:
    headers: dict[str, str] = {
        "apikey": api_key if api_key is not None else publishable_key,
        "Accept": "application/json",
    }
    if access_token is not None:
        headers["Authorization"] = f"Bearer {access_token}"
    if json_body is not None:
        headers["Content-Type"] = "application/json"
    if prefer:
        headers["Prefer"] = prefer
    try:
        url = f"{project_url}/rest/v1/{resource}"
        upper_method = method.upper()
        if upper_method == "GET":
            response = requests.get(url, params=params, headers=headers, timeout=(3, 10))
        elif upper_method == "POST":
            response = requests.post(url, params=params, json=json_body, headers=headers, timeout=(3, 10))
        elif upper_method == "DELETE":
            response = requests.delete(url, params=params, headers=headers, timeout=(3, 10))
        else:
            response = requests.request(
                upper_method,
                url,
                params=params,
                json=json_body,
                headers=headers,
                timeout=(3, 10),
            )
    except requests.RequestException as exc:
        raise IdentityServiceUnavailable("Could not reach Supabase identity service.") from exc

    if response.status_code in (401, 403):
        raise IdentityAuthenticationError("Authenticated Supabase session is required.")
    if response.status_code == 404:
        err_body = _parse_json_dict(response)
        if str(err_body.get("code") or "") == "PGRST116":
            return []
        raise PaperIdentityError("Supabase endpoint was not found.")
    if response.status_code >= 400:
        raise _map_rpc_error(response.status_code, _parse_json_dict(response))
    if response.status_code == 204:
        return []
    raw_text = getattr(response, "text", None)
    if isinstance(raw_text, str) and not raw_text.strip():
        return []
    try:
        payload = response.json()
    except ValueError as exc:
        raise PaperIdentityError("Supabase query returned malformed JSON.") from exc
    if isinstance(payload, dict):
        return [payload]
    if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
        raise PaperIdentityError("Supabase query returned an unexpected response structure.")
    return payload


def _postgrest_get(
    *,
    project_url: str,
    publishable_key: str,
    access_token: str,
    resource: str,
    params: dict[str, str],
) -> list[dict[str, Any]]:
    return _postgrest_request(
        "GET",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=access_token,
        resource=resource,
        params=params,
    )


def _build_paper_payload(paper: PaperMetadataInput | None) -> dict[str, Any]:
    data = paper or PaperMetadataInput()
    if data.source_provider not in ALLOWED_SOURCE_PROVIDERS:
        raise IdentityValidationError("Unsupported source_provider for paper metadata.")
    if data.access_type not in ALLOWED_ACCESS_TYPES:
        raise IdentityValidationError("Unsupported access_type for paper metadata.")
    if data.publication_year is not None and not (
        isinstance(data.publication_year, int)
        and not isinstance(data.publication_year, bool)
        and 1000 <= data.publication_year <= 3000
    ):
        raise IdentityValidationError("publication_year must be an integer between 1000 and 3000.")
    if not isinstance(data.metadata, dict):
        raise IdentityValidationError("paper metadata must be a dictionary.")

    title = (data.title or "").strip()[:2000] or "Untitled paper"
    payload: dict[str, Any] = {
        "title": title,
        "source_provider": data.source_provider,
        "access_type": data.access_type,
        "metadata": dict(data.metadata),
    }
    if data.abstract is not None:
        payload["abstract"] = data.abstract
    if data.publication_year is not None:
        payload["publication_year"] = data.publication_year
    if data.venue is not None:
        payload["venue"] = data.venue
    if data.source_url is not None:
        payload["source_url"] = data.source_url
    if data.pdf_url is not None:
        payload["pdf_url"] = data.pdf_url
    if data.open_access is not None:
        payload["open_access"] = bool(data.open_access)
    return payload


def _parse_conflict_ids(message: str) -> tuple[str, ...]:
    start = message.rfind("(")
    end = message.rfind(")")
    if start == -1 or end <= start + 1:
        return ()
    raw_items = [item.strip() for item in message[start + 1:end].split(",")]
    valid: list[str] = []
    for item in raw_items:
        try:
            valid.append(normalize_uuid(item))
        except InvalidIdentifierError:
            continue
    return tuple(valid)


def _map_rpc_error(status_code: int, body: dict[str, Any]) -> PaperIdentityError:
    code = str(body.get("code") or "")
    msg = str(body.get("message") or "")

    if code == "P0409" or "RG_ALIAS_CONFLICT" in msg or status_code == 409:
        return AliasConflictError(
            "Supplied identifiers resolve to multiple existing papers.",
            conflicting_paper_ids=_parse_conflict_ids(msg),
        )
    if code == "28000" or "RG_UNAUTHENTICATED" in msg or status_code in (401, 403):
        return IdentityAuthenticationError("Authenticated Supabase session is required.")
    if code == "22023" or "RG_INVALID_IDENTIFIER" in msg or "RG_INVALID_PAPER_PAYLOAD" in msg:
        return IdentityValidationError("Paper identifier payload is invalid.")
    if status_code >= 500 or status_code == 429:
        return IdentityServiceUnavailable("Paper identity resolution service is temporarily unavailable.")
    return PaperIdentityError("Paper identity resolution failed.")


def resolve_or_create_paper(
    *,
    access_token: str,
    identifiers: Sequence[NormalizedIdentifier],
    paper: PaperMetadataInput | None = None,
) -> PaperResolutionResult:
    """Resolve external identifiers to one owner-scoped internal paper UUID via Supabase RPC."""
    if not isinstance(access_token, str) or not access_token.strip():
        raise IdentityAuthenticationError("An authenticated Supabase access token is required.")

    project_url, publishable_key = _supabase_rpc_config()
    validated = _validated_identifiers(identifiers)
    paper_payload = _build_paper_payload(paper)
    default_provider = str(paper_payload["source_provider"])

    rpc_identifiers = serialize_identifier_records(validated, default_provider=default_provider)

    try:
        response = requests.post(
            f"{project_url}/rest/v1/rpc/resolve_or_create_paper",
            json={"p_identifiers": rpc_identifiers, "p_paper": paper_payload},
            headers={
                "apikey": publishable_key,
                "Authorization": f"Bearer {access_token.strip()}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            timeout=(3, 10),
        )
    except requests.RequestException as exc:
        raise IdentityServiceUnavailable("Could not reach Supabase identity service.") from exc

    if response.status_code >= 400:
        try:
            err_body = response.json()
            if not isinstance(err_body, dict):
                err_body = {}
        except ValueError:
            err_body = {}
        raise _map_rpc_error(response.status_code, err_body)

    try:
        data = response.json()
    except ValueError as exc:
        raise PaperIdentityError("Supabase RPC returned malformed JSON.") from exc

    if not isinstance(data, dict):
        raise PaperIdentityError("Supabase RPC returned an unexpected response structure.")

    raw_paper_id = data.get("paper_id")
    created = data.get("created")
    if not isinstance(raw_paper_id, str) or not isinstance(created, bool):
        raise PaperIdentityError("Supabase RPC response missed required paper_id or created fields.")

    try:
        canonical_uuid = uuid.UUID(normalize_uuid(raw_paper_id))
    except InvalidIdentifierError as exc:
        raise PaperIdentityError("Supabase RPC returned an invalid paper_id UUID.") from exc

    return PaperResolutionResult(
        paper_id=canonical_uuid,
        created=created,
        identifiers=validated,
    )


def _parse_stored_paper_row(
    row: dict[str, Any],
    *,
    caller_uuid: str,
    expected_paper_uuid: str | None = None,
) -> StoredPaperRecord | None:
    try:
        row_paper_uuid = normalize_uuid(str(row.get("id") or ""))
        row_owner_uuid = normalize_uuid(str(row.get("owner_id") or ""))
    except InvalidIdentifierError as exc:
        raise PaperIdentityError("Supabase papers query returned an invalid UUID.") from exc

    # Defense-in-depth owner guard alongside RLS: never disclose another owner's row.
    if row_owner_uuid != caller_uuid:
        return None
    if expected_paper_uuid is not None and row_paper_uuid != expected_paper_uuid:
        raise PaperIdentityError("Supabase papers query returned a mismatched paper ID.")

    title = row.get("title")
    if not isinstance(title, str) or not title.strip():
        raise PaperIdentityError("Supabase papers query returned a record without a valid title.")
    metadata = row.get("metadata")
    if metadata is None:
        metadata = {}
    elif not isinstance(metadata, dict):
        raise PaperIdentityError("Supabase papers query returned malformed metadata.")

    pub_year = row.get("publication_year")
    if pub_year is not None and (isinstance(pub_year, bool) or not isinstance(pub_year, int)):
        raise PaperIdentityError("Supabase papers query returned an invalid publication_year.")

    open_access = row.get("open_access")
    if open_access is not None and not isinstance(open_access, bool):
        raise PaperIdentityError("Supabase papers query returned an invalid open_access value.")

    return StoredPaperRecord(
        paper_id=uuid.UUID(row_paper_uuid),
        owner_id=uuid.UUID(row_owner_uuid),
        title=title,
        abstract=row.get("abstract") if isinstance(row.get("abstract"), str) else None,
        publication_year=pub_year,
        venue=row.get("venue") if isinstance(row.get("venue"), str) else None,
        source_provider=str(row.get("source_provider") or "other"),
        source_url=row.get("source_url") if isinstance(row.get("source_url"), str) else None,
        pdf_url=row.get("pdf_url") if isinstance(row.get("pdf_url"), str) else None,
        open_access=open_access,
        access_type=str(row.get("access_type") or "metadata_only"),
        metadata=dict(metadata),
        created_at=row.get("created_at") if isinstance(row.get("created_at"), str) else None,
        updated_at=row.get("updated_at") if isinstance(row.get("updated_at"), str) else None,
    )


def get_owned_paper(
    caller: AuthenticatedCaller,
    paper_id: uuid.UUID | str,
) -> StoredPaperRecord | None:
    """Fetch a single owner-scoped paper record from Supabase without creating or mutating rows."""
    caller_uuid, token = _validate_caller(caller)
    if isinstance(paper_id, bool) or not isinstance(paper_id, (uuid.UUID, str)):
        raise IdentityValidationError("paper_id must be a valid canonical UUID.")
    try:
        target_uuid = normalize_uuid(str(paper_id))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError("paper_id must be a valid canonical UUID.") from exc

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="papers",
        params={
            "select": _PAPERS_SELECT_COLUMNS,
            "id": f"eq.{target_uuid}",
            "owner_id": f"eq.{caller_uuid}",
            "limit": "1",
        },
    )
    if not rows:
        return None
    return _parse_stored_paper_row(rows[0], caller_uuid=caller_uuid, expected_paper_uuid=target_uuid)


def list_owned_papers(
    caller: AuthenticatedCaller,
    *,
    limit: int = 100,
    offset: int = 0,
) -> list[StoredPaperRecord]:
    """List owner-scoped papers from Supabase under caller RLS."""
    caller_uuid, token = _validate_caller(caller)
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="papers",
        params={
            "select": _PAPERS_SELECT_COLUMNS,
            "owner_id": f"eq.{caller_uuid}",
            "order": "updated_at.desc",
            "limit": str(max(1, min(500, int(limit)))),
            "offset": str(max(0, int(offset))),
        },
    )
    records: list[StoredPaperRecord] = []
    for row in rows:
        parsed = _parse_stored_paper_row(row, caller_uuid=caller_uuid)
        if parsed is not None:
            records.append(parsed)
    return records


def list_research_chat_sessions(caller: AuthenticatedCaller) -> list[dict[str, Any]]:
    caller_uuid, token = _validate_caller(caller)
    project_url, key = _supabase_rpc_config()
    return _postgrest_get(project_url=project_url, publishable_key=key, access_token=token,
        resource="research_chat_sessions", params={"select": "*", "owner_id": f"eq.{caller_uuid}",
        "order": "pinned.desc,updated_at.desc,id.desc", "limit": "500"})


def get_research_chat_session(caller: AuthenticatedCaller, session_id: str) -> dict[str, Any] | None:
    caller_uuid, token = _validate_caller(caller)
    project_url, key = _supabase_rpc_config()
    rows = _postgrest_get(project_url=project_url, publishable_key=key, access_token=token,
        resource="research_chat_sessions", params={"select": "*", "owner_id": f"eq.{caller_uuid}",
        "id": f"eq.{normalize_uuid(session_id)}", "limit": "1"})
    return rows[0] if rows else None


def mutate_research_chat_session(caller: AuthenticatedCaller, *, session_id: str | None,
        values: dict[str, Any] | None = None, delete: bool = False) -> dict[str, Any] | None:
    caller_uuid, token = _validate_caller(caller)
    project_url, key = _supabase_rpc_config()
    values = dict(values or {})
    if session_id is None:
        values["owner_id"] = caller_uuid
        rows = _postgrest_request("POST", project_url=project_url, publishable_key=key, access_token=token,
            resource="research_chat_sessions", params={"select": "*"}, json_body=values, prefer="return=representation")
    else:
        params = {"owner_id": f"eq.{caller_uuid}", "id": f"eq.{normalize_uuid(session_id)}", "select": "*"}
        rows = _postgrest_request("DELETE" if delete else "PATCH", project_url=project_url,
            publishable_key=key, access_token=token, resource="research_chat_sessions", params=params,
            json_body=None if delete else values, prefer="return=representation")
    return rows[0] if rows else None


def list_research_chat_messages(
    caller: AuthenticatedCaller,
    session_id: str,
    *,
    limit: int = 1000,
    descending: bool = False,
) -> list[dict[str, Any]]:
    session = get_research_chat_session(caller, session_id)
    if not session:
        raise WorkspaceResourceNotFoundError("Research session was not found.")
    caller_uuid, token = _validate_caller(caller)
    project_url, key = _supabase_rpc_config()
    safe_limit = max(1, min(int(limit), 1000))
    order = "created_at.desc,id.desc" if descending else "created_at.asc,id.asc"
    return _postgrest_get(project_url=project_url, publishable_key=key, access_token=token,
        resource="research_chat_messages", params={"select": "*", "owner_id": f"eq.{caller_uuid}",
        "session_id": f"eq.{session['id']}", "order": order, "limit": str(safe_limit)})


def append_research_chat_message(caller: AuthenticatedCaller, session_id: str,
        values: dict[str, Any]) -> dict[str, Any]:
    session = get_research_chat_session(caller, session_id)
    if not session:
        raise WorkspaceResourceNotFoundError("Research session was not found.")
    caller_uuid, token = _validate_caller(caller)
    project_url, key = _supabase_rpc_config()
    payload = {**values, "owner_id": caller_uuid, "session_id": session["id"]}
    rows = _postgrest_request("POST", project_url=project_url, publishable_key=key, access_token=token,
        resource="research_chat_messages", params={"select": "*"}, json_body=payload, prefer="return=representation")
    if not rows:
        raise PaperIdentityError("Research message was not saved.")
    return rows[0]


_ACTIVITY_CATEGORIES = ("workspace", "paper", "search", "chat", "research", "organization")
_ACTIVITY_FORBIDDEN_META_KEYS = frozenset({
    "access_token", "refresh_token", "token", "password", "secret", "api_key",
    "apikey", "authorization", "cookie", "session_token", "jwt", "service_role_key",
    "content", "raw_text", "pdf_bytes", "signed_url",
})
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _resolve_server_activity_credentials(publishable_key: str) -> tuple[str, str | None]:
    """Return ``(api_key, bearer_token)`` for trusted server-side activity writes.

    Supports both modern Supabase secret API keys (``sb_secret_...``, sent only via
    the ``apikey`` header and never as ``Authorization: Bearer``) and legacy
    service-role JWTs (validated to contain ``role == 'service_role'`` without ever
    logging or exposing the secret value).
    """
    raw_secret = os.getenv("SUPABASE_SECRET_KEY", "").strip()
    source_name = "SUPABASE_SECRET_KEY"
    if not raw_secret:
        raw_secret = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        source_name = "SUPABASE_SERVICE_ROLE_KEY"
    if not raw_secret:
        raise IdentityConfigurationError(
            "SUPABASE_SECRET_KEY or SUPABASE_SERVICE_ROLE_KEY is required for trusted activity writes."
        )
    if raw_secret.startswith("sb_secret_"):
        return raw_secret, None

    parts = raw_secret.split(".")
    if len(parts) != 3 or not all(parts):
        raise IdentityConfigurationError(
            f"{source_name} is not a supported Supabase secret key or service-role JWT."
        )
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise IdentityConfigurationError(
            f"{source_name} contains a malformed JWT payload."
        ) from exc
    if not isinstance(payload, dict) or payload.get("role") != "service_role":
        raise IdentityConfigurationError(
            f"{source_name} must carry the 'service_role' claim for trusted activity writes."
        )
    return publishable_key, raw_secret


def _sanitize_activity_metadata(raw_metadata: Any) -> dict[str, Any]:
    if not isinstance(raw_metadata, dict):
        return {}
    cleaned: dict[str, Any] = {}
    for key, value in raw_metadata.items():
        if not isinstance(key, str):
            continue
        low = key.strip().lower()
        if not low or low in _ACTIVITY_FORBIDDEN_META_KEYS:
            continue
        if isinstance(value, bool) or value is None:
            cleaned[key] = value
        elif isinstance(value, (int, float)):
            cleaned[key] = value
        elif isinstance(value, str):
            cleaned[key] = value.strip()[:300]
    return cleaned


def _build_activity_filter_params(
    caller_uuid: str,
    *,
    category: str | None = None,
    event_type: str | None = None,
    workspace_id: str | None = None,
    paper_id: str | None = None,
    search: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    cursor_created_at: str | None = None,
    cursor_id: str | None = None,
) -> dict[str, str]:
    params: dict[str, str] = {"owner_id": f"eq.{caller_uuid}"}
    if category:
        params["category"] = f"eq.{category}"
    if event_type:
        params["event_type"] = f"eq.{event_type}"
    if workspace_id:
        params["workspace_id"] = f"eq.{normalize_uuid(workspace_id)}"
    if paper_id:
        params["paper_id"] = f"eq.{normalize_uuid(paper_id)}"
    filters: list[str] = []
    if date_from and _ISO_DATE_RE.fullmatch(date_from.strip()):
        filters.append(f"created_at.gte.{date_from.strip()}T00:00:00Z")
    if date_to and _ISO_DATE_RE.fullmatch(date_to.strip()):
        filters.append(f"created_at.lte.{date_to.strip()}T23:59:59.999999Z")
    if cursor_created_at and cursor_id:
        filters.append(
            f"or(created_at.lt.{cursor_created_at},and(created_at.eq.{cursor_created_at},id.lt.{normalize_uuid(cursor_id)}))"
        )
    if search:
        safe_search = re.sub(r"[^\w\s.-]", "", search, flags=re.UNICODE)[:100].strip()
        if safe_search:
            filters.append(f"or(title.ilike.*{safe_search}*,description.ilike.*{safe_search}*)")
    if filters:
        params["and"] = f"({','.join(filters)})"
    return params


def _postgrest_count(
    *,
    project_url: str,
    publishable_key: str,
    access_token: str,
    resource: str,
    params: dict[str, str],
) -> int:
    headers = {
        "apikey": publishable_key,
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
        "Prefer": "count=exact",
    }
    query_params = {**params, "select": "id", "limit": "1"}
    try:
        response = requests.head(
            f"{project_url}/rest/v1/{resource}",
            params=query_params,
            headers=headers,
            timeout=(3, 10),
        )
    except requests.RequestException as exc:
        raise IdentityServiceUnavailable("Could not reach Supabase identity service.") from exc
    if response.status_code in (401, 403):
        raise IdentityAuthenticationError("Authenticated Supabase session is required.")
    if response.status_code >= 400:
        raise _map_rpc_error(response.status_code, _parse_json_dict(response))
    content_range = str(response.headers.get("Content-Range") or "")
    if "/" in content_range:
        total_part = content_range.rsplit("/", 1)[-1].strip()
        if total_part.isdigit():
            return int(total_part)
    return 0


def list_research_activity(caller: AuthenticatedCaller, *, limit: int = 50,
        cursor_created_at: str | None = None, cursor_id: str | None = None,
        category: str | None = None, event_type: str | None = None,
        workspace_id: str | None = None, paper_id: str | None = None,
        search: str | None = None, date_from: str | None = None,
        date_to: str | None = None) -> list[dict[str, Any]]:
    caller_uuid, token = _validate_caller(caller)
    project_url, key = _supabase_rpc_config()
    params = _build_activity_filter_params(
        caller_uuid,
        category=category,
        event_type=event_type,
        workspace_id=workspace_id,
        paper_id=paper_id,
        search=search,
        date_from=date_from,
        date_to=date_to,
        cursor_created_at=cursor_created_at,
        cursor_id=cursor_id,
    )
    params["select"] = "*"
    params["order"] = "created_at.desc,id.desc"
    params["limit"] = str(max(1, min(101, int(limit))))
    return _postgrest_get(project_url=project_url, publishable_key=key, access_token=token,
        resource="research_activity_events", params=params)


def get_research_activity_summary(
    caller: AuthenticatedCaller,
    *,
    category: str | None = None,
    event_type: str | None = None,
    workspace_id: str | None = None,
    paper_id: str | None = None,
    search: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    """Return exact owner-scoped aggregated counts across activities, papers, workspaces, and sessions."""
    caller_uuid, token = _validate_caller(caller)
    project_url, key = _supabase_rpc_config()
    owner_param = {"owner_id": f"eq.{caller_uuid}"}

    total_activities = _postgrest_count(
        project_url=project_url, publishable_key=key, access_token=token,
        resource="research_activity_events", params=owner_param,
    )
    has_filters = any([category, event_type, workspace_id, paper_id, (search or "").strip(), date_from, date_to])
    if has_filters:
        filtered_params = _build_activity_filter_params(
            caller_uuid,
            category=category,
            event_type=event_type,
            workspace_id=workspace_id,
            paper_id=paper_id,
            search=search,
            date_from=date_from,
            date_to=date_to,
        )
        filtered_activities = _postgrest_count(
            project_url=project_url, publishable_key=key, access_token=token,
            resource="research_activity_events", params=filtered_params,
        )
    else:
        filtered_activities = total_activities

    paper_count = _postgrest_count(
        project_url=project_url, publishable_key=key, access_token=token,
        resource="papers", params=owner_param,
    )
    workspace_count = _postgrest_count(
        project_url=project_url, publishable_key=key, access_token=token,
        resource="workspaces", params=owner_param,
    )
    session_count = _postgrest_count(
        project_url=project_url, publishable_key=key, access_token=token,
        resource="research_chat_sessions", params=owner_param,
    )
    by_category = {
        cat: _postgrest_count(
            project_url=project_url, publishable_key=key, access_token=token,
            resource="research_activity_events",
            params={"owner_id": f"eq.{caller_uuid}", "category": f"eq.{cat}"},
        )
        for cat in _ACTIVITY_CATEGORIES
    }
    return {
        "total_activities": total_activities,
        "filtered_activities": filtered_activities,
        "paper_count": paper_count,
        "workspace_count": workspace_count,
        "session_count": session_count,
        "by_category": by_category,
    }


def record_research_activity(caller: AuthenticatedCaller, values: dict[str, Any]) -> dict[str, Any] | None:
    caller_uuid, _caller_token = _validate_caller(caller)
    project_url, key = _supabase_rpc_config()
    api_key, bearer_token = _resolve_server_activity_credentials(key)
    payload = dict(values)
    payload["owner_id"] = caller_uuid
    if "metadata" in payload:
        payload["metadata"] = _sanitize_activity_metadata(payload.get("metadata"))
    try:
        rows = _postgrest_request(
            "POST",
            project_url=project_url,
            publishable_key=key,
            api_key=api_key,
            access_token=bearer_token,
            resource="research_activity_events",
            params={"select": "*"},
            json_body=payload,
            prefer="return=representation",
        )
        return rows[0] if rows else None
    except (WorkspaceConflictError, AliasConflictError):
        # Idempotent duplicate on partial unique index (owner_id, idempotency_key) -> ignore cleanly.
        if payload.get("idempotency_key"):
            return None
        raise
    except PaperIdentityError as exc:
        logger.warning(
            "event=research_activity_write_failed event_type=%s category=%s exc=%s",
            str(payload.get("event_type") or "unknown"),
            str(payload.get("category") or "unknown"),
            type(exc).__name__,
        )
        raise


def backfill_research_activity_snapshots(caller: AuthenticatedCaller) -> dict[str, int]:
    """Create clearly-labeled, idempotent creation-timestamp snapshots for existing entities.

    Only records verifiable entity creation times from ``workspaces``, ``papers``, and
    ``research_chat_sessions``. Never fabricates searches, reads, uploads, or answers.
    """
    caller_uuid, _token = _validate_caller(caller)
    counts = {"workspaces": 0, "papers": 0, "sessions": 0}

    for ws in list_owned_workspaces(caller):
        if not ws.created_at:
            continue
        created = record_research_activity(
            caller,
            {
                "event_type": "workspace_created",
                "category": "workspace",
                "title": "Created workspace",
                "description": (ws.description or ws.name or "")[:1000] or None,
                "entity_type": "workspace",
                "entity_id": str(ws.workspace_id),
                "workspace_id": str(ws.workspace_id),
                "status": "completed",
                "metadata": {"source": "backfill", "snapshot": True, "workspace_name": (ws.name or "")[:120]},
                "idempotency_key": f"backfill:workspace:{ws.workspace_id}",
                "created_at": ws.created_at,
            },
        )
        if created is not None:
            counts["workspaces"] += 1

    offset = 0
    while True:
        batch = list_owned_papers(caller, limit=500, offset=offset)
        for paper in batch:
            if not paper.created_at:
                continue
            created = record_research_activity(
                caller,
                {
                    "event_type": "paper_imported",
                    "category": "paper",
                    "title": "Paper added to library",
                    "description": (paper.title or "")[:1000] or None,
                    "entity_type": "paper",
                    "entity_id": str(paper.paper_id),
                    "paper_id": str(paper.paper_id),
                    "status": "completed",
                    "metadata": {"source": "backfill", "snapshot": True, "provider": (paper.source_provider or "")[:80]},
                    "idempotency_key": f"backfill:paper:{paper.paper_id}",
                    "created_at": paper.created_at,
                },
            )
            if created is not None:
                counts["papers"] += 1
        if len(batch) < 500:
            break
        offset += len(batch)

    for session in list_research_chat_sessions(caller):
        sess_id = str(session.get("id") or "")
        created_at = session.get("created_at")
        if not sess_id or not created_at:
            continue
        created = record_research_activity(
            caller,
            {
                "event_type": "research_session_created",
                "category": "chat",
                "title": "Started research session",
                "description": str(session.get("title") or "")[:1000] or None,
                "entity_type": "session",
                "entity_id": sess_id,
                "session_id": sess_id,
                "workspace_id": session.get("workspace_id"),
                "status": "completed",
                "metadata": {"source": "backfill", "snapshot": True},
                "idempotency_key": f"backfill:session:{sess_id}",
                "created_at": created_at,
            },
        )
        if created is not None:
            counts["sessions"] += 1

    return counts


def delete_research_activity(caller: AuthenticatedCaller, event_id: str | None = None) -> int:
    caller_uuid, token = _validate_caller(caller)
    project_url, key = _supabase_rpc_config()
    params = {"owner_id": f"eq.{caller_uuid}", "select": "id"}
    if event_id: params["id"] = f"eq.{normalize_uuid(event_id)}"
    rows = _postgrest_request("DELETE", project_url=project_url, publishable_key=key, access_token=token,
        resource="research_activity_events", params=params, prefer="return=representation")
    return len(rows)


_ORCID_PATTERN = re.compile(r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$", re.IGNORECASE)


def _normalize_profile_orcid(raw_orcid: str) -> str:
    cleaned = raw_orcid.strip()
    if not cleaned:
        return ""
    cleaned = re.sub(r"^https?://orcid\.org/", "", cleaned, flags=re.IGNORECASE).strip()
    if not _ORCID_PATTERN.fullmatch(cleaned):
        raise IdentityValidationError("ORCID must match format 0000-0000-0000-0000.")
    return cleaned.upper()


def _normalize_profile_scholar_url(raw_url: str) -> str:
    cleaned = raw_url.strip()
    if not cleaned:
        return ""
    if any(ch.isspace() for ch in cleaned):
        raise IdentityValidationError("Google Scholar profile URL must be a valid https:// URL.")
    has_scheme = bool(re.match(r"^[a-z][a-z0-9+.-]*:", cleaned, re.IGNORECASE))
    candidate = cleaned if has_scheme else f"https://{cleaned}"
    parsed = urlparse(candidate)
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or "." not in parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise IdentityValidationError("Google Scholar profile URL must be a valid https:// URL.")
    if len(candidate) > 300:
        raise IdentityValidationError("Google Scholar profile URL must be at most 300 characters.")
    return candidate


def _normalize_profile_fields(raw_fields: Sequence[str] | None) -> list[str]:
    if raw_fields is None:
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in raw_fields:
        if not isinstance(item, str):
            continue
        cleaned = " ".join(item.split()).strip()[:48]
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
        if len(result) >= 12:
            break
    return result


def _row_to_researcher_profile(row: dict[str, Any]) -> ResearcherProfileRecord:
    raw_fields = row.get("research_fields")
    fields = tuple(str(item).strip() for item in raw_fields if isinstance(item, str) and item.strip()) if isinstance(raw_fields, list) else ()
    raw_vis = str(row.get("visibility") or "private").strip().lower()
    visibility: Literal["public", "private"] = "public" if raw_vis == "public" else "private"
    return ResearcherProfileRecord(
        owner_id=uuid.UUID(normalize_uuid(str(row.get("owner_id") or ""))),
        full_name=str(row.get("full_name") or ""),
        role_title=str(row.get("role_title") or ""),
        affiliation=str(row.get("affiliation") or ""),
        bio=str(row.get("bio") or ""),
        orcid=str(row.get("orcid") or ""),
        scholar_url=str(row.get("scholar_url") or ""),
        visibility=visibility,
        research_fields=fields,
        created_at=row.get("created_at") if isinstance(row.get("created_at"), str) else None,
        updated_at=row.get("updated_at") if isinstance(row.get("updated_at"), str) else None,
    )


def get_researcher_profile(caller: AuthenticatedCaller) -> ResearcherProfileRecord | None:
    """Return the caller-owned researcher profile row from Supabase, or None if not yet created."""
    caller_uuid, token = _validate_caller(caller)
    project_url, key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=key,
        access_token=token,
        resource="researcher_profiles",
        params={"select": "*", "owner_id": f"eq.{caller_uuid}", "limit": "1"},
    )
    if not rows:
        return None
    return _row_to_researcher_profile(rows[0])


def upsert_researcher_profile(
    caller: AuthenticatedCaller,
    *,
    full_name: str,
    role_title: str = "",
    affiliation: str = "",
    bio: str = "",
    orcid: str = "",
    scholar_url: str = "",
    visibility: Literal["public", "private"] = "private",
    research_fields: Sequence[str] = (),
) -> ResearcherProfileRecord:
    """Validate and upsert the caller's own researcher profile under Supabase RLS."""
    caller_uuid, token = _validate_caller(caller)
    project_url, key = _supabase_rpc_config()
    clean_vis: Literal["public", "private"] = "public" if visibility == "public" else "private"
    payload: dict[str, Any] = {
        "owner_id": caller_uuid,
        "full_name": full_name.strip()[:120],
        "role_title": role_title.strip()[:160],
        "affiliation": affiliation.strip()[:200],
        "bio": bio.strip()[:1000],
        "orcid": _normalize_profile_orcid(orcid),
        "scholar_url": _normalize_profile_scholar_url(scholar_url),
        "visibility": clean_vis,
        "research_fields": _normalize_profile_fields(research_fields),
    }
    rows = _postgrest_request(
        "POST",
        project_url=project_url,
        publishable_key=key,
        access_token=token,
        resource="researcher_profiles",
        params={"select": "*", "on_conflict": "owner_id"},
        json_body=payload,
        prefer="return=representation,resolution=merge-duplicates",
    )
    if not rows:
        raise PaperIdentityError("Researcher profile could not be saved.")
    return _row_to_researcher_profile(rows[0])


def lookup_paper_ids_by_identifiers(
    caller: AuthenticatedCaller,
    identifiers: Sequence[NormalizedIdentifier],
) -> PaperLookupResult | None:
    """Resolve existing caller-owned alias mappings read-only, raising AliasConflictError on split papers."""
    caller_uuid, token = _validate_caller(caller)
    validated = _validated_identifiers(identifiers, allow_empty=True)
    if not validated:
        return None

    project_url, publishable_key = _supabase_rpc_config()
    requested_by_key = {(item.identifier_type, item.normalized_value): item for item in validated}
    matched_paper_ids: set[str] = set()
    matched_keys: set[tuple[str, str]] = set()

    for start in range(0, len(validated), _LOOKUP_BATCH_SIZE):
        batch = validated[start:start + _LOOKUP_BATCH_SIZE]
        or_clauses = ",".join(
            f"and(identifier_type.eq.{item.identifier_type},normalized_value.eq.{_postgrest_quote(item.normalized_value)})"
            for item in batch
        )
        rows = _postgrest_get(
            project_url=project_url,
            publishable_key=publishable_key,
            access_token=token,
            resource="paper_identifiers",
            params={
                "select": "paper_id,owner_id,identifier_type,normalized_value",
                "owner_id": f"eq.{caller_uuid}",
                "or": f"({or_clauses})",
            },
        )
        for row in rows:
            raw_owner_id = row.get("owner_id")
            if not isinstance(raw_owner_id, str):
                raise PaperIdentityError("Supabase identifier query returned an invalid owner_id.")
            try:
                row_owner_uuid = normalize_uuid(raw_owner_id)
            except InvalidIdentifierError as exc:
                raise PaperIdentityError("Supabase identifier query returned an invalid owner_id.") from exc

            raw_paper_id = row.get("paper_id")
            if not isinstance(raw_paper_id, str):
                raise PaperIdentityError("Supabase identifier query returned an invalid paper_id.")
            try:
                row_paper_uuid = normalize_uuid(raw_paper_id)
            except InvalidIdentifierError as exc:
                raise PaperIdentityError("Supabase identifier query returned an invalid paper_id.") from exc

            row_type = row.get("identifier_type")
            if not isinstance(row_type, str) or row_type not in SUPPORTED_IDENTIFIER_TYPES:
                raise PaperIdentityError("Supabase identifier query returned an invalid identifier_type.")

            row_norm = row.get("normalized_value")
            if not isinstance(row_norm, str) or not row_norm.strip():
                raise PaperIdentityError("Supabase identifier query returned an invalid normalized_value.")

            if row_owner_uuid != caller_uuid:
                continue

            key = (row_type, row_norm)
            if key not in requested_by_key:
                continue
            matched_paper_ids.add(row_paper_uuid)
            matched_keys.add(key)

    if not matched_paper_ids:
        return None
    if len(matched_paper_ids) > 1:
        raise AliasConflictError(
            "Supplied identifiers resolve to multiple existing papers.",
            conflicting_paper_ids=tuple(sorted(matched_paper_ids)),
        )

    matched_ordered = tuple(
        item for item in validated if (item.identifier_type, item.normalized_value) in matched_keys
    )
    return PaperLookupResult(
        paper_id=uuid.UUID(next(iter(matched_paper_ids))),
        identifiers=validated,
        matched_identifiers=matched_ordered,
    )


def get_identifiers_for_paper(
    caller: AuthenticatedCaller,
    paper_id: uuid.UUID | str,
) -> tuple[NormalizedIdentifier, ...]:
    """Fetch all caller-owned external aliases registered for an internal paper UUID (read-only)."""
    caller_uuid, token = _validate_caller(caller)
    if isinstance(paper_id, bool) or not isinstance(paper_id, (uuid.UUID, str)):
        raise IdentityValidationError("paper_id must be a valid canonical UUID.")
    try:
        target_uuid = normalize_uuid(str(paper_id))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError("paper_id must be a valid canonical UUID.") from exc

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="paper_identifiers",
        params={
            "select": "paper_id,owner_id,identifier_type,original_value,normalized_value,is_primary",
            "owner_id": f"eq.{caller_uuid}",
            "paper_id": f"eq.{target_uuid}",
            "order": "is_primary.desc,identifier_type.asc,normalized_value.asc",
        },
    )
    if not rows:
        return ()

    deduped: dict[tuple[str, str], NormalizedIdentifier] = {}
    for row in rows:
        raw_owner_id = row.get("owner_id")
        if not isinstance(raw_owner_id, str):
            raise PaperIdentityError("Supabase identifier query returned an invalid owner_id.")
        try:
            row_owner_uuid = normalize_uuid(raw_owner_id)
        except InvalidIdentifierError as exc:
            raise PaperIdentityError("Supabase identifier query returned an invalid owner_id.") from exc

        raw_paper_id = row.get("paper_id")
        if not isinstance(raw_paper_id, str):
            raise PaperIdentityError("Supabase identifier query returned an invalid paper_id.")
        try:
            row_paper_uuid = normalize_uuid(raw_paper_id)
        except InvalidIdentifierError as exc:
            raise PaperIdentityError("Supabase identifier query returned an invalid paper_id.") from exc

        row_type = row.get("identifier_type")
        if not isinstance(row_type, str) or row_type not in SUPPORTED_IDENTIFIER_TYPES:
            raise PaperIdentityError("Supabase identifier query returned an invalid identifier_type.")

        row_orig = row.get("original_value")
        row_norm = row.get("normalized_value")
        if not isinstance(row_orig, str) or not row_orig.strip():
            raise PaperIdentityError("Supabase identifier query returned an invalid original_value.")
        if not isinstance(row_norm, str) or not row_norm.strip():
            raise PaperIdentityError("Supabase identifier query returned an invalid normalized_value.")

        if row_owner_uuid != caller_uuid:
            continue
        if row_paper_uuid != target_uuid:
            raise PaperIdentityError("Supabase identifier query returned a mismatched paper_id.")

        try:
            checked = normalize_identifier(row_type, row_orig)
        except InvalidIdentifierError as exc:
            raise PaperIdentityError("Supabase identifier query returned a malformed identifier.") from exc
        if checked.normalized_value != row_norm:
            raise PaperIdentityError("Supabase identifier query returned inconsistent normalized_value.")

        deduped.setdefault((checked.identifier_type, checked.normalized_value), checked)
    return tuple(deduped.values())


def map_provider_metadata_to_input(metadata: dict[str, Any]) -> PaperMetadataInput:
    """Convert normalized OpenAlex/arXiv metadata into allowlisted PaperMetadataInput."""
    raw_source = str(metadata.get("source") or metadata.get("source_provider") or "").strip().lower()
    source_provider: SourceProvider = (
        raw_source if raw_source in ALLOWED_SOURCE_PROVIDERS else "other"  # type: ignore[assignment]
    )

    pdf_url_raw = metadata.get("pdf_url")
    pdf_url = pdf_url_raw.strip() if isinstance(pdf_url_raw, str) and pdf_url_raw.strip() else None
    abstract_raw = metadata.get("abstract")
    abstract = abstract_raw.strip() if isinstance(abstract_raw, str) and abstract_raw.strip() else None

    access_type: AccessType
    if pdf_url:
        access_type = "open_access_pdf"
    elif abstract:
        access_type = "abstract_only"
    else:
        access_type = "metadata_only"

    raw_year = metadata.get("year")
    if raw_year is None:
        raw_year = metadata.get("publication_year")
    publication_year = (
        raw_year
        if isinstance(raw_year, int) and not isinstance(raw_year, bool) and 1000 <= raw_year <= 3000
        else None
    )

    venue_raw = metadata.get("venue")
    venue = venue_raw.strip() if isinstance(venue_raw, str) and venue_raw.strip() else None
    source_url_raw = metadata.get("source_url")
    source_url = source_url_raw.strip() if isinstance(source_url_raw, str) and source_url_raw.strip() else None
    open_access = metadata.get("open_access") if isinstance(metadata.get("open_access"), bool) else None

    # Store strictly allowlisted bibliographic fields inside papers.metadata JSONB.
    allowlisted_meta: dict[str, Any] = {}
    authors: list[dict[str, Any]] = []
    if isinstance(metadata.get("authors"), list):
        for entry in metadata["authors"]:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"].strip():
                author_id = entry.get("id")
                authors.append(
                    {
                        "name": entry["name"].strip(),
                        "id": author_id.strip() if isinstance(author_id, str) and author_id.strip() else None,
                    }
                )
            elif isinstance(entry, str) and entry.strip():
                authors.append({"name": entry.strip(), "id": None})
    if authors:
        allowlisted_meta["authors"] = authors

    if isinstance(metadata.get("topics"), list):
        topics = [item.strip() for item in metadata["topics"] if isinstance(item, str) and item.strip()]
        if topics:
            allowlisted_meta["topics"] = topics

    doi_raw = metadata.get("doi")
    if isinstance(doi_raw, str) and doi_raw.strip():
        allowlisted_meta["doi"] = doi_raw.strip()

    raw_ids = metadata.get("ids")
    if isinstance(raw_ids, dict):
        cleaned_ids = {
            key.strip(): val.strip()
            for key, val in raw_ids.items()
            if isinstance(key, str) and key.strip() and isinstance(val, str) and val.strip()
        }
        if cleaned_ids:
            allowlisted_meta["ids"] = cleaned_ids

    ext_id = metadata.get("external_id") or metadata.get("id")
    if isinstance(ext_id, str) and ext_id.strip():
        allowlisted_meta["external_id"] = ext_id.strip()

    title_raw = metadata.get("title")
    title = title_raw.strip() if isinstance(title_raw, str) and title_raw.strip() else "Untitled paper"

    return PaperMetadataInput(
        title=title,
        abstract=abstract,
        publication_year=publication_year,
        venue=venue,
        source_provider=source_provider,
        source_url=source_url,
        pdf_url=pdf_url,
        open_access=open_access,
        access_type=access_type,
        metadata=allowlisted_meta,
    )


_EXTERNAL_ID_PRECEDENCE: tuple[str, ...] = (
    "openalex",
    "arxiv",
    "doi",
    "pmid",
    "pmcid",
    "isbn",
    "other",
)
_ARXIV_VERSION_SUFFIX_RE = re.compile(r"(v[1-9]\d*)(?:\.pdf)?$", re.IGNORECASE)


def _format_external_alias_id(ident: NormalizedIdentifier) -> str | None:
    if ident.identifier_type == "openalex":
        return f"https://openalex.org/{ident.normalized_value}"
    if ident.identifier_type == "arxiv":
        version_match = _ARXIV_VERSION_SUFFIX_RE.search(ident.original_value.strip())
        suffix = version_match.group(1).lower() if version_match else ""
        return f"arxiv:{ident.normalized_value}{suffix}"
    if ident.identifier_type == "doi":
        return f"https://doi.org/{ident.normalized_value}"
    if ident.identifier_type == "pmid":
        return f"pmid:{ident.normalized_value}"
    if ident.identifier_type == "pmcid":
        return f"pmcid:{ident.normalized_value}"
    if ident.identifier_type == "isbn":
        return f"isbn:{ident.normalized_value}"
    if ident.identifier_type == "other":
        val = ident.normalized_value.strip()
        return None if not val or is_valid_uuid(val) else val
    return None


def _resolve_external_indexing_id(
    stored: StoredPaperRecord,
    identifiers: Sequence[NormalizedIdentifier],
    external_id_override: str | None = None,
) -> str:
    """Resolve an external identifier using ChromaDB/Neo4j conventions; never fall back to UUID."""
    if external_id_override is not None:
        cleaned = external_id_override.strip() if isinstance(external_id_override, str) else ""
        if not cleaned or is_valid_uuid(cleaned):
            raise IdentityValidationError("external_id_override must be a non-UUID external identifier.")
        return cleaned

    meta = stored.metadata if isinstance(stored.metadata, dict) else {}
    raw_ext = meta.get("external_id")
    if isinstance(raw_ext, str) and raw_ext.strip() and not is_valid_uuid(raw_ext.strip()):
        return raw_ext.strip()

    by_type: dict[str, NormalizedIdentifier] = {}
    for ident in identifiers:
        by_type.setdefault(ident.identifier_type, ident)
    for id_type in _EXTERNAL_ID_PRECEDENCE:
        chosen = by_type.get(id_type)
        if chosen is None:
            continue
        formatted = _format_external_alias_id(chosen)
        if formatted and not is_valid_uuid(formatted):
            return formatted

    if isinstance(stored.source_url, str) and stored.source_url.strip() and not is_valid_uuid(stored.source_url.strip()):
        return stored.source_url.strip()

    raise IdentityValidationError(
        "Paper record does not have a valid external identifier for indexing or lookup."
    )


def stored_paper_to_metadata_dict(
    stored: StoredPaperRecord,
    identifiers: Sequence[NormalizedIdentifier] = (),
    *,
    external_id_override: str | None = None,
) -> dict[str, Any]:
    """Build a pipeline/API metadata dict from an owned Supabase StoredPaperRecord using an external ID."""
    meta = dict(stored.metadata or {})
    ext_id = _resolve_external_indexing_id(stored, identifiers, external_id_override=external_id_override)

    authors = meta.get("authors") if isinstance(meta.get("authors"), list) else []
    topics = meta.get("topics") if isinstance(meta.get("topics"), list) else []
    doi = meta.get("doi") if isinstance(meta.get("doi"), str) and meta.get("doi").strip() else None
    raw_ids = meta.get("ids") if isinstance(meta.get("ids"), dict) else {}
    preserved_ids = {
        k: v for k, v in raw_ids.items() if isinstance(k, str) and isinstance(v, str) and v.strip()
    }
    for ident in identifiers:
        preserved_ids.setdefault(ident.identifier_type, ident.original_value)
    if doi is None and isinstance(preserved_ids.get("doi"), str):
        doi = preserved_ids["doi"]

    source_display = {
        "openalex": "OpenAlex",
        "arxiv": "arXiv",
        "crossref": "Crossref",
        "manual_upload": "Manual Upload",
    }.get(stored.source_provider, stored.source_provider or "other")

    raw_abstract_provenance = meta.get("abstract_provenance")
    abstract_provenance: dict[str, Any] | None = None
    if isinstance(raw_abstract_provenance, dict):
        raw_page = raw_abstract_provenance.get("page")
        raw_section = raw_abstract_provenance.get("section")
        if (
            isinstance(raw_page, int)
            and not isinstance(raw_page, bool)
            and raw_page > 0
            and isinstance(raw_section, str)
            and raw_section.strip()
            and raw_abstract_provenance.get("source") == "pdf_text"
        ):
            abstract_provenance = {"page": raw_page, "section": raw_section[:80], "source": "pdf_text"}

    result = {
        "id": ext_id,
        "external_id": ext_id,
        "internal_paper_id": str(stored.paper_id),
        "title": stored.title,
        "authors": authors,
        "abstract": stored.abstract or "",
        "year": stored.publication_year,
        "doi": doi,
        "venue": stored.venue,
        "source": source_display,
        "source_provider": stored.source_provider,
        "source_url": stored.source_url,
        "pdf_url": stored.pdf_url,
        "open_access": stored.open_access,
        "access_type": stored.access_type,
        "topics": topics,
        "ids": preserved_ids,
        "identifiers": serialize_identifier_records(identifiers, default_provider=stored.source_provider),
    }
    if abstract_provenance:
        result["abstract_provenance"] = abstract_provenance
    raw_metadata_status = meta.get("metadata_status")
    if isinstance(raw_metadata_status, str) and raw_metadata_status in {"verified", "extracted_from_pdf", "needs_review"}:
        result["metadata_status"] = raw_metadata_status
        result["needs_review"] = raw_metadata_status == "needs_review"
    raw_metadata_source = meta.get("metadata_source")
    if isinstance(raw_metadata_source, str) and raw_metadata_source.strip():
        result["metadata_source"] = raw_metadata_source.strip()[:80]
    return result


def patch_owned_paper_metadata(
    caller: AuthenticatedCaller,
    paper_id: uuid.UUID | str,
    *,
    title: str | None = None,
    authors: Sequence[str] | None = None,
    publication_year: int | None = None,
    venue: str | None = None,
    abstract: str | None = None,
    doi: str | None = None,
    metadata_status: str | None = None,
    metadata_source: str | None = None,
    metadata_provenance: dict[str, Any] | None = None,
    metadata_repaired_at: str | None = None,
    existing_paper: StoredPaperRecord | None = None,
) -> StoredPaperRecord:
    """Safely patch bibliographic metadata on an owned paper record in place.

    Preserves the canonical paper UUID, workspace attachment, private Storage
    assets, checksums, folder assignment, reading status, and ownership.
    """
    caller_uuid, token = _validate_caller(caller)
    try:
        paper_uuid = normalize_uuid(str(paper_id))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError("paper_id must be a valid canonical UUID.") from exc

    merged_meta = dict(existing_paper.metadata) if existing_paper and isinstance(existing_paper.metadata, dict) else {}
    if authors is not None:
        clean_authors = [a.strip()[:120] for a in authors if isinstance(a, str) and a.strip()]
        if clean_authors:
            merged_meta["authors"] = [{"name": a, "id": None} for a in clean_authors]
    if doi and doi.strip():
        merged_meta["doi"] = doi.strip()
    if metadata_status in {"verified", "extracted_from_pdf", "needs_review"}:
        merged_meta["metadata_status"] = metadata_status
    if metadata_source and metadata_source.strip():
        merged_meta["metadata_source"] = metadata_source.strip()[:80]
    if isinstance(metadata_provenance, dict):
        merged_meta["metadata_provenance"] = dict(metadata_provenance)
    if metadata_repaired_at:
        merged_meta["metadata_repaired_at"] = metadata_repaired_at

    patch: dict[str, Any] = {"metadata": merged_meta}
    if title and title.strip():
        patch["title"] = title.strip()[:2000]
    if publication_year is not None and 1000 <= int(publication_year) <= 3000:
        patch["publication_year"] = int(publication_year)
    if venue and venue.strip():
        patch["venue"] = venue.strip()[:400]
    if abstract and abstract.strip():
        patch["abstract"] = abstract.strip()[:20000]

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "PATCH",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="papers",
        params={"id": f"eq.{paper_uuid}", "owner_id": f"eq.{caller_uuid}"},
        json_body=patch,
        prefer="return=representation",
    )
    if not rows:
        raise PaperNotFoundError("Owned paper record not found.")
    parsed = _parse_stored_paper_row(rows[0], caller_uuid=caller_uuid, expected_paper_uuid=paper_uuid)
    if parsed is None:
        raise PaperNotFoundError("Owned paper record not found.")
    return parsed


def _parse_workspace_row(
    row: dict[str, Any],
    *,
    caller_uuid: str,
    expected_workspace_uuid: str | None = None,
) -> WorkspaceRecord | None:
    try:
        row_ws_uuid = normalize_uuid(str(row.get("id") or ""))
        row_owner_uuid = normalize_uuid(str(row.get("owner_id") or ""))
    except InvalidIdentifierError as exc:
        raise PaperIdentityError("Supabase workspaces query returned an invalid UUID.") from exc

    if row_owner_uuid != caller_uuid:
        return None
    if expected_workspace_uuid is not None and row_ws_uuid != expected_workspace_uuid:
        raise PaperIdentityError("Supabase workspaces query returned a mismatched workspace ID.")
    name = row.get("name")
    if not isinstance(name, str) or not name.strip():
        raise PaperIdentityError("Supabase workspaces query returned a record without a valid name.")
    raw_color = str(row.get("color") or "blue").strip().lower()
    color = raw_color if raw_color in WORKSPACE_ALLOWED_COLORS else "blue"
    raw_prefs = row.get("preferences")
    preferences = dict(raw_prefs) if isinstance(raw_prefs, dict) else {}
    return WorkspaceRecord(
        workspace_id=uuid.UUID(row_ws_uuid),
        owner_id=uuid.UUID(row_owner_uuid),
        name=name.strip(),
        description=str(row.get("description") or "") if isinstance(row.get("description"), str) else "",
        archived_at=row.get("archived_at") if isinstance(row.get("archived_at"), str) else None,
        created_at=row.get("created_at") if isinstance(row.get("created_at"), str) else None,
        updated_at=row.get("updated_at") if isinstance(row.get("updated_at"), str) else None,
        color=color,
        pinned=bool(row.get("pinned", False)),
        notes=str(row.get("notes") or "") if isinstance(row.get("notes"), str) else "",
        preferences=preferences,
    )


def get_owned_workspace(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
) -> WorkspaceRecord | None:
    """Fetch a single owner-scoped workspace from Supabase read-only under RLS."""
    caller_uuid, token = _validate_caller(caller)
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, (uuid.UUID, str)):
        raise IdentityValidationError("workspace_id must be a valid canonical UUID.")
    try:
        target_uuid = normalize_uuid(str(workspace_id))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError("workspace_id must be a valid canonical UUID.") from exc

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspaces",
        params={
            "select": _WORKSPACES_SELECT_COLUMNS,
            "id": f"eq.{target_uuid}",
            "owner_id": f"eq.{caller_uuid}",
            "limit": "1",
        },
    )
    if not rows:
        return None
    return _parse_workspace_row(rows[0], caller_uuid=caller_uuid, expected_workspace_uuid=target_uuid)


def list_owned_workspaces(caller: AuthenticatedCaller) -> list[WorkspaceRecord]:
    caller_uuid, token = _validate_caller(caller)
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspaces",
        params={
            "select": _WORKSPACES_SELECT_COLUMNS,
            "owner_id": f"eq.{caller_uuid}",
            "archived_at": "is.null",
            "order": "updated_at.desc",
        },
    )
    results: list[WorkspaceRecord] = []
    for row in rows:
        parsed = _parse_workspace_row(row, caller_uuid=caller_uuid)
        if parsed is not None:
            results.append(parsed)
    return results


def create_owned_workspace(
    caller: AuthenticatedCaller,
    *,
    name: str,
    description: str = "",
    color: str = "blue",
    pinned: bool = False,
    notes: str = "",
    preferences: dict[str, Any] | None = None,
) -> WorkspaceRecord:
    caller_uuid, token = _validate_caller(caller)
    cleaned_name = name.strip() if isinstance(name, str) else ""
    if not cleaned_name or len(cleaned_name) > 120:
        raise IdentityValidationError("Workspace name must be between 1 and 120 characters.")
    cleaned_desc = description.strip() if isinstance(description, str) else ""
    cleaned_color = color.strip().lower() if isinstance(color, str) else "blue"
    if cleaned_color not in WORKSPACE_ALLOWED_COLORS:
        raise IdentityValidationError("Invalid workspace color.")
    cleaned_notes = notes if isinstance(notes, str) else ""
    cleaned_prefs = dict(preferences) if isinstance(preferences, dict) else {}
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "POST",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspaces",
        json_body={
            "owner_id": caller_uuid,
            "name": cleaned_name,
            "description": cleaned_desc,
            "color": cleaned_color,
            "pinned": bool(pinned),
            "notes": cleaned_notes,
            "preferences": cleaned_prefs,
        },
        prefer="return=representation",
    )
    if not rows:
        raise PaperIdentityError("Supabase failed to return created workspace.")
    parsed = _parse_workspace_row(rows[0], caller_uuid=caller_uuid)
    if parsed is None:
        raise PaperIdentityError("Supabase returned an unauthorized workspace record.")
    try:
        ensure_default_workspace_folders(caller, parsed.workspace_id, mark_initialized=True)
        refreshed = get_owned_workspace(caller, parsed.workspace_id)
        if refreshed is not None:
            parsed = refreshed
    except PaperIdentityError:
        pass
    return parsed


def update_owned_workspace(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    *,
    name: str | None = None,
    description: str | None = None,
    color: str | None = None,
    pinned: bool | None = None,
    notes: str | None = None,
    preferences: dict[str, Any] | None = None,
) -> WorkspaceRecord:
    caller_uuid, token = _validate_caller(caller)
    ws = get_owned_workspace(caller, workspace_id)
    if ws is None:
        raise WorkspaceNotFoundError("Workspace not found.")
    patch: dict[str, Any] = {}
    if name is not None:
        cleaned_name = name.strip()
        if not cleaned_name or len(cleaned_name) > 120:
            raise IdentityValidationError("Workspace name must be between 1 and 120 characters.")
        patch["name"] = cleaned_name
    if description is not None:
        patch["description"] = description.strip()[:1000]
    if color is not None:
        cleaned_color = color.strip().lower()
        if cleaned_color not in WORKSPACE_ALLOWED_COLORS:
            raise IdentityValidationError("Invalid workspace color.")
        patch["color"] = cleaned_color
    if pinned is not None:
        patch["pinned"] = bool(pinned)
    if notes is not None:
        patch["notes"] = notes[:100_000]
    if preferences is not None:
        if not isinstance(preferences, dict):
            raise IdentityValidationError("preferences must be a JSON object.")
        merged_prefs = {**ws.preferences, **preferences}
        patch["preferences"] = merged_prefs
    if not patch:
        return ws

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "PATCH",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspaces",
        params={"id": f"eq.{ws.workspace_id}", "owner_id": f"eq.{caller_uuid}"},
        json_body=patch,
        prefer="return=representation",
    )
    if not rows:
        raise WorkspaceNotFoundError("Workspace not found.")
    parsed = _parse_workspace_row(rows[0], caller_uuid=caller_uuid, expected_workspace_uuid=str(ws.workspace_id))
    if parsed is None:
        raise WorkspaceNotFoundError("Workspace not found.")
    return parsed


def delete_owned_workspace(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
) -> None:
    """Delete an owned workspace and its workspace-scoped data without deleting canonical papers."""
    caller_uuid, token = _validate_caller(caller)
    ws = get_owned_workspace(caller, workspace_id)
    if ws is None:
        raise WorkspaceNotFoundError("Workspace not found.")
    project_url, publishable_key = _supabase_rpc_config()
    _postgrest_request(
        "DELETE",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspaces",
        params={"id": f"eq.{ws.workspace_id}", "owner_id": f"eq.{caller_uuid}"},
        prefer="return=minimal",
    )


def list_workspace_paper_uuids(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
) -> tuple[str, ...]:
    """Return ordered paper_uuids belonging to an owned workspace (read-only RLS)."""
    caller_uuid, token = _validate_caller(caller)
    ws = get_owned_workspace(caller, workspace_id)
    if ws is None:
        raise WorkspaceNotFoundError("Workspace not found.")
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_papers",
        params={
            "select": "owner_id,workspace_id,paper_id,added_at",
            "owner_id": f"eq.{caller_uuid}",
            "workspace_id": f"eq.{ws.workspace_id}",
            "order": "added_at.desc",
        },
    )
    paper_uuids: list[str] = []
    seen: set[str] = set()
    for row in rows:
        try:
            row_owner = normalize_uuid(str(row.get("owner_id") or ""))
            row_ws = normalize_uuid(str(row.get("workspace_id") or ""))
            row_paper = normalize_uuid(str(row.get("paper_id") or ""))
        except InvalidIdentifierError as exc:
            raise PaperIdentityError("Supabase workspace_papers query returned an invalid UUID.") from exc
        if row_owner != caller_uuid or row_ws != str(ws.workspace_id):
            continue
        if row_paper not in seen:
            seen.add(row_paper)
            paper_uuids.append(row_paper)
    return tuple(paper_uuids)


def add_paper_to_workspace(
    caller: AuthenticatedCaller,
    *,
    workspace_id: uuid.UUID | str,
    paper_id: uuid.UUID | str,
    folder_id: uuid.UUID | str | None = None,
    reading_status: str = "to_read",
) -> str:
    caller_uuid, token = _validate_caller(caller)
    ws = get_owned_workspace(caller, workspace_id)
    if ws is None:
        raise WorkspaceNotFoundError("Workspace not found.")
    stored = get_owned_paper(caller, paper_id)
    if stored is None:
        raise PaperIdentityError("Paper not found.")
    cleaned_status = reading_status.strip().lower() if isinstance(reading_status, str) else "to_read"
    if cleaned_status not in WORKSPACE_ALLOWED_READING_STATUSES:
        raise IdentityValidationError("reading_status must be 'to_read', 'reading', or 'completed'.")
    payload: dict[str, Any] = {
        "owner_id": caller_uuid,
        "workspace_id": str(ws.workspace_id),
        "paper_id": str(stored.paper_id),
        "reading_status": cleaned_status,
    }
    if folder_id is not None and str(folder_id).strip():
        folder = get_workspace_folder(caller, ws.workspace_id, folder_id)
        if folder is None:
            raise WorkspaceResourceNotFoundError("Folder not found in this workspace.")
        payload["folder_id"] = str(folder.folder_id)
    project_url, publishable_key = _supabase_rpc_config()
    _postgrest_request(
        "POST",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_papers",
        params={"on_conflict": "workspace_id,paper_id"},
        json_body=payload,
        prefer="resolution=merge-duplicates,return=minimal",
    )
    return str(stored.paper_id)


def remove_paper_from_workspace(
    caller: AuthenticatedCaller,
    *,
    workspace_id: uuid.UUID | str,
    paper_id: uuid.UUID | str,
) -> None:
    caller_uuid, token = _validate_caller(caller)
    ws = get_owned_workspace(caller, workspace_id)
    if ws is None:
        raise WorkspaceNotFoundError("Workspace not found.")
    try:
        paper_uuid = normalize_uuid(str(paper_id))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError("paper_id must be a valid canonical UUID.") from exc
    project_url, publishable_key = _supabase_rpc_config()
    _postgrest_request(
        "DELETE",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_papers",
        params={
            "owner_id": f"eq.{caller_uuid}",
            "workspace_id": f"eq.{ws.workspace_id}",
            "paper_id": f"eq.{paper_uuid}",
        },
        prefer="return=minimal",
    )


def resolve_authorized_paper_uuids(
    caller: AuthenticatedCaller,
    *,
    workspace_id: uuid.UUID | str | None = None,
    paper_ids: Sequence[str] | None = None,
) -> tuple[str, ...]:
    """Resolve and verify owner-authorized canonical paper UUIDs across workspace & explicit selection."""
    _validate_caller(caller)
    ws_papers: list[str] | None = None
    if workspace_id is not None and str(workspace_id).strip():
        ws_papers = list(list_workspace_paper_uuids(caller, workspace_id))
        if not ws_papers:
            return ()
        # A workspace_papers relationship is necessary but never sufficient by itself:
        # ensure every linked UUID is also present in this caller's RLS-visible papers set.
        owned_ids: set[str] = set()
        offset = 0
        while True:
            owned_batch = list_owned_papers(caller, limit=500, offset=offset)
            owned_ids.update(str(record.paper_id) for record in owned_batch)
            if len(owned_batch) < 500:
                break
            offset += len(owned_batch)
        ws_papers = [paper_id for paper_id in ws_papers if paper_id in owned_ids]
        if not ws_papers:
            return ()

    explicit_list = [
        pid.strip()
        for pid in (paper_ids or ())
        if isinstance(pid, str) and pid.strip()
    ]
    if not explicit_list:
        return tuple(ws_papers) if ws_papers is not None else ()

    resolved_explicit: list[str] = []
    for raw_pid in explicit_list:
        try:
            parsed = parse_external_identifier(raw_pid)
        except InvalidIdentifierError:
            parsed = None
        if parsed is not None and parsed.kind == "internal_uuid" and parsed.uuid_value is not None:
            owned = get_owned_paper(caller, parsed.uuid_value)
            if owned is not None:
                resolved_explicit.append(str(owned.paper_id))
        elif parsed is not None and parsed.identifier is not None:
            lookup = lookup_paper_ids_by_identifiers(caller, [parsed.identifier])
            if lookup is not None:
                resolved_explicit.append(str(lookup.paper_id))
        else:
            # Preserve unrecognized legacy keys only when no workspace restriction applies
            if ws_papers is None:
                resolved_explicit.append(raw_pid)

    deduped = list(dict.fromkeys(resolved_explicit))
    if ws_papers is not None:
        ws_set = set(ws_papers)
        return tuple(pid for pid in deduped if pid in ws_set)
    return tuple(deduped)


def _require_owned_workspace(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
) -> tuple[str, str, WorkspaceRecord]:
    caller_uuid, token = _validate_caller(caller)
    ws = get_owned_workspace(caller, workspace_id)
    if ws is None:
        raise WorkspaceNotFoundError("Workspace not found.")
    return caller_uuid, token, ws


def _normalize_target_uuid(value: uuid.UUID | str, field_name: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (uuid.UUID, str)):
        raise IdentityValidationError(f"{field_name} must be a valid canonical UUID.")
    try:
        return normalize_uuid(str(value))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError(f"{field_name} must be a valid canonical UUID.") from exc


def _validate_folder_name(name: str) -> str:
    cleaned = " ".join(name.split()) if isinstance(name, str) else ""
    if not cleaned or len(cleaned) > 80:
        raise IdentityValidationError("Folder name must be between 1 and 80 characters.")
    if cleaned.casefold() in _VIRTUAL_FOLDER_NAMES:
        raise IdentityValidationError("'All Papers' and 'Unfiled' are reserved views, not folder names.")
    return cleaned


def _parse_folder_row(
    row: dict[str, Any],
    *,
    caller_uuid: str,
    workspace_uuid: str,
) -> WorkspaceFolderRecord | None:
    try:
        fid = normalize_uuid(str(row.get("id") or ""))
        oid = normalize_uuid(str(row.get("owner_id") or ""))
        wid = normalize_uuid(str(row.get("workspace_id") or ""))
    except InvalidIdentifierError as exc:
        raise PaperIdentityError("Supabase workspace_folders query returned an invalid UUID.") from exc
    if oid != caller_uuid or wid != workspace_uuid:
        return None
    name = row.get("name")
    if not isinstance(name, str) or not name.strip():
        raise PaperIdentityError("Supabase workspace_folders query returned an invalid folder name.")
    return WorkspaceFolderRecord(
        folder_id=uuid.UUID(fid),
        workspace_id=uuid.UUID(wid),
        owner_id=uuid.UUID(oid),
        name=name.strip(),
        is_default=bool(row.get("is_default", False)),
        sort_order=int(row.get("sort_order") or 0),
        created_at=row.get("created_at") if isinstance(row.get("created_at"), str) else None,
        updated_at=row.get("updated_at") if isinstance(row.get("updated_at"), str) else None,
    )


def list_workspace_folders(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
) -> list[WorkspaceFolderRecord]:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_folders",
        params={
            "select": "id,owner_id,workspace_id,name,is_default,sort_order,created_at,updated_at",
            "owner_id": f"eq.{caller_uuid}",
            "workspace_id": f"eq.{ws.workspace_id}",
            "order": "sort_order.asc,created_at.asc",
        },
    )
    results: list[WorkspaceFolderRecord] = []
    for row in rows:
        parsed = _parse_folder_row(row, caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))
        if parsed is not None:
            results.append(parsed)
    return results


def get_workspace_folder(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    folder_id: uuid.UUID | str,
) -> WorkspaceFolderRecord | None:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    folder_uuid = _normalize_target_uuid(folder_id, "folder_id")
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_folders",
        params={
            "select": "id,owner_id,workspace_id,name,is_default,sort_order,created_at,updated_at",
            "id": f"eq.{folder_uuid}",
            "owner_id": f"eq.{caller_uuid}",
            "workspace_id": f"eq.{ws.workspace_id}",
            "limit": "1",
        },
    )
    if not rows:
        return None
    return _parse_folder_row(rows[0], caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))


def ensure_default_workspace_folders(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    *,
    mark_initialized: bool = True,
) -> list[WorkspaceFolderRecord]:
    """Ensure standard folders exist once per workspace without creating duplicates."""
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    existing = list_workspace_folders(caller, ws.workspace_id)
    if existing or ws.preferences.get("folders_initialized") is True:
        return existing

    project_url, publishable_key = _supabase_rpc_config()
    existing_names = {f.name.casefold() for f in existing}
    to_insert = [
        {
            "owner_id": caller_uuid,
            "workspace_id": str(ws.workspace_id),
            "name": fname,
            "is_default": True,
            "sort_order": idx,
        }
        for idx, fname in enumerate(DEFAULT_WORKSPACE_FOLDER_NAMES)
        if fname.casefold() not in existing_names
    ]
    if to_insert:
        _postgrest_request(
            "POST",
            project_url=project_url,
            publishable_key=publishable_key,
            access_token=token,
            resource="workspace_folders",
            json_body=to_insert,
            prefer="resolution=ignore-duplicates,return=minimal",
        )
    if mark_initialized:
        try:
            update_owned_workspace(caller, ws.workspace_id, preferences={"folders_initialized": True})
        except PaperIdentityError:
            pass
    return list_workspace_folders(caller, ws.workspace_id)


def create_workspace_folder(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    *,
    name: str,
) -> WorkspaceFolderRecord:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    cleaned_name = _validate_folder_name(name)
    existing = list_workspace_folders(caller, ws.workspace_id)
    if any(f.name.casefold() == cleaned_name.casefold() for f in existing):
        raise WorkspaceConflictError(f"Folder '{cleaned_name}' already exists in this workspace.")

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "POST",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_folders",
        json_body={
            "owner_id": caller_uuid,
            "workspace_id": str(ws.workspace_id),
            "name": cleaned_name,
            "is_default": False,
            "sort_order": len(existing),
        },
        prefer="return=representation",
    )
    if not rows:
        raise PaperIdentityError("Supabase failed to return created folder.")
    parsed = _parse_folder_row(rows[0], caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))
    if parsed is None:
        raise PaperIdentityError("Supabase returned an unauthorized folder record.")
    return parsed


def rename_workspace_folder(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    folder_id: uuid.UUID | str,
    *,
    name: str,
) -> WorkspaceFolderRecord:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    folder_uuid = _normalize_target_uuid(folder_id, "folder_id")
    cleaned_name = _validate_folder_name(name)
    existing = list_workspace_folders(caller, ws.workspace_id)
    target = next((f for f in existing if str(f.folder_id) == folder_uuid), None)
    if target is None:
        raise WorkspaceResourceNotFoundError("Folder not found.")
    if any(str(f.folder_id) != folder_uuid and f.name.casefold() == cleaned_name.casefold() for f in existing):
        raise WorkspaceConflictError(f"Folder '{cleaned_name}' already exists in this workspace.")

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "PATCH",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_folders",
        params={"id": f"eq.{folder_uuid}", "owner_id": f"eq.{caller_uuid}", "workspace_id": f"eq.{ws.workspace_id}"},
        json_body={"name": cleaned_name},
        prefer="return=representation",
    )
    if not rows:
        raise WorkspaceResourceNotFoundError("Folder not found.")
    parsed = _parse_folder_row(rows[0], caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))
    if parsed is None:
        raise WorkspaceResourceNotFoundError("Folder not found.")
    return parsed


def delete_workspace_folder(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    folder_id: uuid.UUID | str,
) -> None:
    """Safely delete a folder by moving its workspace papers to Unfiled (folder_id = NULL)."""
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    folder_uuid = _normalize_target_uuid(folder_id, "folder_id")
    existing = get_workspace_folder(caller, ws.workspace_id, folder_uuid)
    if existing is None:
        raise WorkspaceResourceNotFoundError("Folder not found.")

    project_url, publishable_key = _supabase_rpc_config()
    # Explicitly clear folder_id on attached papers before deleting folder
    _postgrest_request(
        "PATCH",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_papers",
        params={
            "owner_id": f"eq.{caller_uuid}",
            "workspace_id": f"eq.{ws.workspace_id}",
            "folder_id": f"eq.{folder_uuid}",
        },
        json_body={"folder_id": None},
        prefer="return=minimal",
    )
    _postgrest_request(
        "DELETE",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_folders",
        params={"id": f"eq.{folder_uuid}", "owner_id": f"eq.{caller_uuid}", "workspace_id": f"eq.{ws.workspace_id}"},
        prefer="return=minimal",
    )


def _parse_workspace_paper_state_row(
    row: dict[str, Any],
    *,
    caller_uuid: str,
    workspace_uuid: str,
) -> WorkspacePaperStateRecord | None:
    try:
        oid = normalize_uuid(str(row.get("owner_id") or ""))
        wid = normalize_uuid(str(row.get("workspace_id") or ""))
        pid = normalize_uuid(str(row.get("paper_id") or ""))
        raw_fid = row.get("folder_id")
        fid = uuid.UUID(normalize_uuid(str(raw_fid))) if raw_fid else None
    except InvalidIdentifierError as exc:
        raise PaperIdentityError("Supabase workspace_papers query returned an invalid UUID.") from exc
    if oid != caller_uuid or wid != workspace_uuid:
        return None
    raw_status = str(row.get("reading_status") or "to_read").strip().lower()
    reading_status = raw_status if raw_status in WORKSPACE_ALLOWED_READING_STATUSES else "to_read"
    return WorkspacePaperStateRecord(
        workspace_id=uuid.UUID(wid),
        paper_id=uuid.UUID(pid),
        owner_id=uuid.UUID(oid),
        folder_id=fid,
        reading_status=reading_status,
        notes=str(row.get("notes") or "") if isinstance(row.get("notes"), str) else "",
        added_at=row.get("added_at") if isinstance(row.get("added_at"), str) else None,
        updated_at=row.get("updated_at") if isinstance(row.get("updated_at"), str) else None,
    )


def list_workspace_paper_states(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
) -> list[WorkspacePaperStateRecord]:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_papers",
        params={
            "select": "owner_id,workspace_id,paper_id,folder_id,reading_status,notes,added_at,updated_at",
            "owner_id": f"eq.{caller_uuid}",
            "workspace_id": f"eq.{ws.workspace_id}",
            "order": "added_at.desc",
        },
    )
    results: list[WorkspacePaperStateRecord] = []
    for row in rows:
        parsed = _parse_workspace_paper_state_row(row, caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))
        if parsed is not None:
            results.append(parsed)
    return results


def update_workspace_paper_state(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    paper_id: uuid.UUID | str,
    *,
    folder_id: uuid.UUID | str | None = None,
    clear_folder: bool = False,
    reading_status: str | None = None,
    notes: str | None = None,
) -> WorkspacePaperStateRecord:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    paper_uuid = _normalize_target_uuid(paper_id, "paper_id")
    owned_paper = get_owned_paper(caller, paper_uuid)
    if owned_paper is None:
        raise WorkspaceResourceNotFoundError("Paper not found.")

    patch: dict[str, Any] = {}
    if clear_folder:
        patch["folder_id"] = None
    elif folder_id is not None and str(folder_id).strip():
        folder = get_workspace_folder(caller, ws.workspace_id, folder_id)
        if folder is None:
            raise WorkspaceResourceNotFoundError("Folder not found in this workspace.")
        patch["folder_id"] = str(folder.folder_id)

    if reading_status is not None:
        cleaned_status = reading_status.strip().lower()
        if cleaned_status not in WORKSPACE_ALLOWED_READING_STATUSES:
            raise IdentityValidationError("reading_status must be 'to_read', 'reading', or 'completed'.")
        patch["reading_status"] = cleaned_status

    if notes is not None:
        patch["notes"] = notes[:50_000]

    if not patch:
        states = list_workspace_paper_states(caller, ws.workspace_id)
        existing = next((s for s in states if str(s.paper_id) == paper_uuid), None)
        if existing is None:
            raise WorkspaceResourceNotFoundError("Paper is not in this workspace.")
        return existing

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "PATCH",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_papers",
        params={
            "owner_id": f"eq.{caller_uuid}",
            "workspace_id": f"eq.{ws.workspace_id}",
            "paper_id": f"eq.{paper_uuid}",
        },
        json_body=patch,
        prefer="return=representation",
    )
    if not rows:
        raise WorkspaceResourceNotFoundError("Paper is not in this workspace.")
    parsed = _parse_workspace_paper_state_row(rows[0], caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))
    if parsed is None:
        raise WorkspaceResourceNotFoundError("Paper is not in this workspace.")
    return parsed


def _parse_milestone_row(
    row: dict[str, Any],
    *,
    caller_uuid: str,
    workspace_uuid: str,
) -> WorkspaceMilestoneRecord | None:
    try:
        mid = normalize_uuid(str(row.get("id") or ""))
        oid = normalize_uuid(str(row.get("owner_id") or ""))
        wid = normalize_uuid(str(row.get("workspace_id") or ""))
    except InvalidIdentifierError as exc:
        raise PaperIdentityError("Supabase workspace_milestones query returned an invalid UUID.") from exc
    if oid != caller_uuid or wid != workspace_uuid:
        return None
    title = row.get("title")
    if not isinstance(title, str) or not title.strip():
        raise PaperIdentityError("Supabase workspace_milestones query returned an invalid title.")
    return WorkspaceMilestoneRecord(
        milestone_id=uuid.UUID(mid),
        workspace_id=uuid.UUID(wid),
        owner_id=uuid.UUID(oid),
        title=title.strip(),
        description=str(row.get("description") or "") if isinstance(row.get("description"), str) else "",
        target_date=row.get("target_date") if isinstance(row.get("target_date"), str) else None,
        completed=bool(row.get("completed", False)),
        completed_at=row.get("completed_at") if isinstance(row.get("completed_at"), str) else None,
        sort_order=int(row.get("sort_order") or 0),
        created_at=row.get("created_at") if isinstance(row.get("created_at"), str) else None,
        updated_at=row.get("updated_at") if isinstance(row.get("updated_at"), str) else None,
    )


def list_workspace_milestones(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
) -> list[WorkspaceMilestoneRecord]:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_milestones",
        params={
            "select": "id,owner_id,workspace_id,title,description,target_date,completed,completed_at,sort_order,created_at,updated_at",
            "owner_id": f"eq.{caller_uuid}",
            "workspace_id": f"eq.{ws.workspace_id}",
            "order": "completed.asc,sort_order.asc,created_at.asc",
        },
    )
    results: list[WorkspaceMilestoneRecord] = []
    for row in rows:
        parsed = _parse_milestone_row(row, caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))
        if parsed is not None:
            results.append(parsed)
    return results


def create_workspace_milestone(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    *,
    title: str,
    description: str = "",
    target_date: str | None = None,
) -> WorkspaceMilestoneRecord:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    cleaned_title = title.strip() if isinstance(title, str) else ""
    if not cleaned_title or len(cleaned_title) > 200:
        raise IdentityValidationError("Milestone title must be between 1 and 200 characters.")
    cleaned_desc = description.strip()[:2000] if isinstance(description, str) else ""
    cleaned_date: str | None = None
    if target_date is not None and str(target_date).strip():
        raw_date = str(target_date).strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date):
            raise IdentityValidationError("target_date must use YYYY-MM-DD format.")
        cleaned_date = raw_date

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "POST",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_milestones",
        json_body={
            "owner_id": caller_uuid,
            "workspace_id": str(ws.workspace_id),
            "title": cleaned_title,
            "description": cleaned_desc,
            "target_date": cleaned_date,
            "completed": False,
        },
        prefer="return=representation",
    )
    if not rows:
        raise PaperIdentityError("Supabase failed to return created milestone.")
    parsed = _parse_milestone_row(rows[0], caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))
    if parsed is None:
        raise PaperIdentityError("Supabase returned an unauthorized milestone record.")
    return parsed


def update_workspace_milestone(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    milestone_id: uuid.UUID | str,
    *,
    title: str | None = None,
    description: str | None = None,
    target_date: str | None = None,
    clear_target_date: bool = False,
    completed: bool | None = None,
) -> WorkspaceMilestoneRecord:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    milestone_uuid = _normalize_target_uuid(milestone_id, "milestone_id")
    patch: dict[str, Any] = {}
    if title is not None:
        cleaned_title = title.strip()
        if not cleaned_title or len(cleaned_title) > 200:
            raise IdentityValidationError("Milestone title must be between 1 and 200 characters.")
        patch["title"] = cleaned_title
    if description is not None:
        patch["description"] = description.strip()[:2000]
    if clear_target_date:
        patch["target_date"] = None
    elif target_date is not None:
        raw_date = target_date.strip()
        if raw_date:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date):
                raise IdentityValidationError("target_date must use YYYY-MM-DD format.")
            patch["target_date"] = raw_date
        else:
            patch["target_date"] = None
    if completed is not None:
        patch["completed"] = bool(completed)
        if completed:
            from datetime import datetime, timezone

            patch["completed_at"] = datetime.now(timezone.utc).isoformat()
        else:
            patch["completed_at"] = None

    if not patch:
        items = list_workspace_milestones(caller, ws.workspace_id)
        existing = next((m for m in items if str(m.milestone_id) == milestone_uuid), None)
        if existing is None:
            raise WorkspaceResourceNotFoundError("Milestone not found.")
        return existing

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "PATCH",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_milestones",
        params={"id": f"eq.{milestone_uuid}", "owner_id": f"eq.{caller_uuid}", "workspace_id": f"eq.{ws.workspace_id}"},
        json_body=patch,
        prefer="return=representation",
    )
    if not rows:
        raise WorkspaceResourceNotFoundError("Milestone not found.")
    parsed = _parse_milestone_row(rows[0], caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))
    if parsed is None:
        raise WorkspaceResourceNotFoundError("Milestone not found.")
    return parsed


def delete_workspace_milestone(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    milestone_id: uuid.UUID | str,
) -> None:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    milestone_uuid = _normalize_target_uuid(milestone_id, "milestone_id")
    project_url, publishable_key = _supabase_rpc_config()
    existing = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_milestones",
        params={"select": "id", "id": f"eq.{milestone_uuid}", "owner_id": f"eq.{caller_uuid}", "workspace_id": f"eq.{ws.workspace_id}", "limit": "1"},
    )
    if not existing:
        raise WorkspaceResourceNotFoundError("Milestone not found.")
    _postgrest_request(
        "DELETE",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_milestones",
        params={"id": f"eq.{milestone_uuid}", "owner_id": f"eq.{caller_uuid}", "workspace_id": f"eq.{ws.workspace_id}"},
        prefer="return=minimal",
    )


def _normalize_scoped_paper_uuids(
    caller: AuthenticatedCaller,
    paper_ids: Sequence[str] | None,
) -> tuple[str, ...]:
    if not paper_ids:
        return ()
    cleaned: list[str] = []
    for raw_pid in paper_ids:
        if not isinstance(raw_pid, str) or not raw_pid.strip():
            continue
        pid_uuid = _normalize_target_uuid(raw_pid.strip(), "scoped_paper_ids entry")
        if get_owned_paper(caller, pid_uuid) is None:
            raise WorkspaceResourceNotFoundError("Scoped paper not found.")
        if pid_uuid not in cleaned:
            cleaned.append(pid_uuid)
    return tuple(cleaned)


def _parse_chat_session_row(
    row: dict[str, Any],
    *,
    caller_uuid: str,
    workspace_uuid: str,
) -> WorkspaceChatSessionRecord | None:
    try:
        sid = normalize_uuid(str(row.get("id") or ""))
        oid = normalize_uuid(str(row.get("owner_id") or ""))
        wid = normalize_uuid(str(row.get("workspace_id") or ""))
    except InvalidIdentifierError as exc:
        raise PaperIdentityError("Supabase workspace_chat_sessions query returned an invalid UUID.") from exc
    if oid != caller_uuid or wid != workspace_uuid:
        return None
    title = row.get("title")
    if not isinstance(title, str) or not title.strip():
        raise PaperIdentityError("Supabase workspace_chat_sessions query returned an invalid title.")
    raw_scope = str(row.get("scope_mode") or "workspace").strip().lower()
    scope_mode = raw_scope if raw_scope in WORKSPACE_ALLOWED_CHAT_SCOPE_MODES else "workspace"
    raw_pids = row.get("scoped_paper_ids") or []
    scoped_pids = tuple(str(x) for x in raw_pids if isinstance(x, str) and is_valid_uuid(x))
    return WorkspaceChatSessionRecord(
        session_id=uuid.UUID(sid),
        workspace_id=uuid.UUID(wid),
        owner_id=uuid.UUID(oid),
        title=title.strip(),
        scope_mode=scope_mode,
        scoped_paper_ids=scoped_pids,
        pinned=bool(row.get("pinned", False)),
        created_at=row.get("created_at") if isinstance(row.get("created_at"), str) else None,
        updated_at=row.get("updated_at") if isinstance(row.get("updated_at"), str) else None,
    )


def list_workspace_chat_sessions(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
) -> list[WorkspaceChatSessionRecord]:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_chat_sessions",
        params={
            "select": "id,owner_id,workspace_id,title,scope_mode,scoped_paper_ids,pinned,created_at,updated_at",
            "owner_id": f"eq.{caller_uuid}",
            "workspace_id": f"eq.{ws.workspace_id}",
            "order": "pinned.desc,updated_at.desc",
        },
    )
    results: list[WorkspaceChatSessionRecord] = []
    for row in rows:
        parsed = _parse_chat_session_row(row, caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))
        if parsed is not None:
            results.append(parsed)
    return results


def get_workspace_chat_session(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    session_id: uuid.UUID | str,
) -> WorkspaceChatSessionRecord | None:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    session_uuid = _normalize_target_uuid(session_id, "session_id")
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_chat_sessions",
        params={
            "select": "id,owner_id,workspace_id,title,scope_mode,scoped_paper_ids,pinned,created_at,updated_at",
            "id": f"eq.{session_uuid}",
            "owner_id": f"eq.{caller_uuid}",
            "workspace_id": f"eq.{ws.workspace_id}",
            "limit": "1",
        },
    )
    if not rows:
        return None
    return _parse_chat_session_row(rows[0], caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))


def create_workspace_chat_session(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    *,
    title: str = "New Research Session",
    scope_mode: str = "workspace",
    scoped_paper_ids: Sequence[str] = (),
) -> WorkspaceChatSessionRecord:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    cleaned_title = title.strip() if isinstance(title, str) else "New Research Session"
    if not cleaned_title or len(cleaned_title) > 200:
        raise IdentityValidationError("Session title must be between 1 and 200 characters.")
    cleaned_scope = scope_mode.strip().lower() if isinstance(scope_mode, str) else "workspace"
    if cleaned_scope not in WORKSPACE_ALLOWED_CHAT_SCOPE_MODES:
        raise IdentityValidationError("scope_mode must be 'workspace', 'folder', or 'selected'.")
    verified_paper_ids = list(_normalize_scoped_paper_uuids(caller, scoped_paper_ids))

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "POST",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_chat_sessions",
        json_body={
            "owner_id": caller_uuid,
            "workspace_id": str(ws.workspace_id),
            "title": cleaned_title,
            "scope_mode": cleaned_scope,
            "scoped_paper_ids": verified_paper_ids,
        },
        prefer="return=representation",
    )
    if not rows:
        raise PaperIdentityError("Supabase failed to return created chat session.")
    parsed = _parse_chat_session_row(rows[0], caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))
    if parsed is None:
        raise PaperIdentityError("Supabase returned an unauthorized chat session record.")
    return parsed


def update_workspace_chat_session(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    session_id: uuid.UUID | str,
    *,
    title: str | None = None,
    pinned: bool | None = None,
    scope_mode: str | None = None,
    scoped_paper_ids: Sequence[str] | None = None,
) -> WorkspaceChatSessionRecord:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    session_uuid = _normalize_target_uuid(session_id, "session_id")
    patch: dict[str, Any] = {}
    if title is not None:
        cleaned_title = title.strip()
        if not cleaned_title or len(cleaned_title) > 200:
            raise IdentityValidationError("Session title must be between 1 and 200 characters.")
        patch["title"] = cleaned_title
    if pinned is not None:
        patch["pinned"] = bool(pinned)
    if scope_mode is not None:
        cleaned_scope = scope_mode.strip().lower()
        if cleaned_scope not in WORKSPACE_ALLOWED_CHAT_SCOPE_MODES:
            raise IdentityValidationError("scope_mode must be 'workspace', 'folder', or 'selected'.")
        patch["scope_mode"] = cleaned_scope
    if scoped_paper_ids is not None:
        patch["scoped_paper_ids"] = list(_normalize_scoped_paper_uuids(caller, scoped_paper_ids))

    if not patch:
        existing = get_workspace_chat_session(caller, ws.workspace_id, session_uuid)
        if existing is None:
            raise WorkspaceResourceNotFoundError("Chat session not found.")
        return existing

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "PATCH",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_chat_sessions",
        params={"id": f"eq.{session_uuid}", "owner_id": f"eq.{caller_uuid}", "workspace_id": f"eq.{ws.workspace_id}"},
        json_body=patch,
        prefer="return=representation",
    )
    if not rows:
        raise WorkspaceResourceNotFoundError("Chat session not found.")
    parsed = _parse_chat_session_row(rows[0], caller_uuid=caller_uuid, workspace_uuid=str(ws.workspace_id))
    if parsed is None:
        raise WorkspaceResourceNotFoundError("Chat session not found.")
    return parsed


def delete_workspace_chat_session(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    session_id: uuid.UUID | str,
) -> None:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    session_uuid = _normalize_target_uuid(session_id, "session_id")
    existing = get_workspace_chat_session(caller, ws.workspace_id, session_uuid)
    if existing is None:
        raise WorkspaceResourceNotFoundError("Chat session not found.")
    project_url, publishable_key = _supabase_rpc_config()
    _postgrest_request(
        "DELETE",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_chat_sessions",
        params={"id": f"eq.{session_uuid}", "owner_id": f"eq.{caller_uuid}", "workspace_id": f"eq.{ws.workspace_id}"},
        prefer="return=minimal",
    )


def _parse_chat_message_row(
    row: dict[str, Any],
    *,
    caller_uuid: str,
    workspace_uuid: str,
    session_uuid: str,
) -> WorkspaceChatMessageRecord | None:
    try:
        mid = normalize_uuid(str(row.get("id") or ""))
        sid = normalize_uuid(str(row.get("session_id") or ""))
        oid = normalize_uuid(str(row.get("owner_id") or ""))
        wid = normalize_uuid(str(row.get("workspace_id") or ""))
    except InvalidIdentifierError as exc:
        raise PaperIdentityError("Supabase workspace_chat_messages query returned an invalid UUID.") from exc
    if oid != caller_uuid or wid != workspace_uuid or sid != session_uuid:
        return None
    role = str(row.get("role") or "")
    if role not in {"user", "assistant"}:
        raise PaperIdentityError("Supabase workspace_chat_messages query returned an invalid role.")
    content = str(row.get("content") or "")
    raw_cits = row.get("citations")
    citations = [dict(c) for c in raw_cits if isinstance(c, dict)] if isinstance(raw_cits, list) else []
    raw_concepts = row.get("related_concepts")
    related_concepts = [str(c) for c in raw_concepts if isinstance(c, str)] if isinstance(raw_concepts, list) else []
    raw_pids = row.get("scoped_paper_ids") or []
    scoped_pids = tuple(str(x) for x in raw_pids if isinstance(x, str) and is_valid_uuid(x))
    return WorkspaceChatMessageRecord(
        message_id=uuid.UUID(mid),
        session_id=uuid.UUID(sid),
        workspace_id=uuid.UUID(wid),
        owner_id=uuid.UUID(oid),
        role=role,
        content=content,
        answer_type=row.get("answer_type") if isinstance(row.get("answer_type"), str) else None,
        citations=citations,
        related_concepts=related_concepts,
        scoped_paper_ids=scoped_pids,
        created_at=row.get("created_at") if isinstance(row.get("created_at"), str) else None,
    )


def list_workspace_chat_messages(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    session_id: uuid.UUID | str,
) -> list[WorkspaceChatMessageRecord]:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    session = get_workspace_chat_session(caller, ws.workspace_id, session_id)
    if session is None:
        raise WorkspaceResourceNotFoundError("Chat session not found.")
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_chat_messages",
        params={
            "select": "id,owner_id,workspace_id,session_id,role,content,answer_type,citations,related_concepts,scoped_paper_ids,created_at",
            "owner_id": f"eq.{caller_uuid}",
            "workspace_id": f"eq.{ws.workspace_id}",
            "session_id": f"eq.{session.session_id}",
            "order": "created_at.asc",
        },
    )
    results: list[WorkspaceChatMessageRecord] = []
    for row in rows:
        parsed = _parse_chat_message_row(
            row,
            caller_uuid=caller_uuid,
            workspace_uuid=str(ws.workspace_id),
            session_uuid=str(session.session_id),
        )
        if parsed is not None:
            results.append(parsed)
    return results


def append_workspace_chat_message(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
    session_id: uuid.UUID | str,
    *,
    role: str,
    content: str,
    answer_type: str | None = None,
    citations: Sequence[dict[str, Any]] = (),
    related_concepts: Sequence[str] = (),
    scoped_paper_ids: Sequence[str] = (),
) -> WorkspaceChatMessageRecord:
    caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
    session = get_workspace_chat_session(caller, ws.workspace_id, session_id)
    if session is None:
        raise WorkspaceResourceNotFoundError("Chat session not found.")
    cleaned_role = role.strip().lower()
    if cleaned_role not in {"user", "assistant"}:
        raise IdentityValidationError("role must be 'user' or 'assistant'.")
    cleaned_content = content.strip()
    if not cleaned_content:
        raise IdentityValidationError("Message content cannot be empty.")
    if answer_type is not None and answer_type not in {
        "grounded_generation",
        "retrieval_only",
        "insufficient_context",
        "error",
    }:
        raise IdentityValidationError("Invalid answer_type.")
    verified_paper_ids = list(_normalize_scoped_paper_uuids(caller, scoped_paper_ids))
    clean_citations = [dict(c) for c in citations if isinstance(c, dict)][:50]
    clean_concepts = [str(c) for c in related_concepts if isinstance(c, str) and c.strip()][:30]

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "POST",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_chat_messages",
        json_body={
            "owner_id": caller_uuid,
            "workspace_id": str(ws.workspace_id),
            "session_id": str(session.session_id),
            "role": cleaned_role,
            "content": cleaned_content,
            "answer_type": answer_type,
            "citations": clean_citations,
            "related_concepts": clean_concepts,
            "scoped_paper_ids": verified_paper_ids,
        },
        prefer="return=representation",
    )
    if not rows:
        raise PaperIdentityError("Supabase failed to return persisted chat message.")
    parsed = _parse_chat_message_row(
        rows[0],
        caller_uuid=caller_uuid,
        workspace_uuid=str(ws.workspace_id),
        session_uuid=str(session.session_id),
    )
    if parsed is None:
        raise PaperIdentityError("Supabase returned an unauthorized chat message record.")
    return parsed


def get_workspace_organizer_bundle(
    caller: AuthenticatedCaller,
    workspace_id: uuid.UUID | str,
) -> dict[str, Any]:
    """Load full authorized workspace organizer state in one request."""
    ws = get_owned_workspace(caller, workspace_id)
    if ws is None:
        raise WorkspaceNotFoundError("Workspace not found.")
    folders = ensure_default_workspace_folders(caller, ws.workspace_id)
    paper_states = list_workspace_paper_states(caller, ws.workspace_id)
    milestones = list_workspace_milestones(caller, ws.workspace_id)
    chat_sessions = list_workspace_chat_sessions(caller, ws.workspace_id)
    return {
        "workspace": ws,
        "folders": folders,
        "paper_states": paper_states,
        "milestones": milestones,
        "chat_sessions": chat_sessions,
    }


_WORKFLOW_DELIVERABLE_TYPES = {
    "literature_review",
    "paper_comparison",
    "research_gap_analysis",
    "research_question_analysis",
    "methodology_discovery",
    "dataset_discovery",
    "model_analysis",
}

_WORKFLOW_DELIVERABLE_STATUSES = {
    "completed",
    "partial",
    "insufficient_evidence",
    "failed",
}

_SAFE_WORKFLOW_EXECUTION_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,120}$")


def _normalize_workflow_execution_id(raw_value: Any) -> str | None:
    if not isinstance(raw_value, str):
        return None
    cleaned = raw_value.strip()
    if not cleaned or not _SAFE_WORKFLOW_EXECUTION_ID_RE.fullmatch(cleaned):
        return None
    return cleaned


def _parse_workflow_deliverable_row(
    row: dict[str, Any],
    *,
    caller_uuid: str,
) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    row_owner = str(row.get("owner_id") or "").strip().lower()
    if row_owner != caller_uuid:
        return None
    output_payload = row.get("output_payload") if isinstance(row.get("output_payload"), dict) else {}
    execution_id = _normalize_workflow_execution_id(
        row.get("workflow_execution_id") or output_payload.get("workflow_execution_id")
    )
    return {
        "id": str(row.get("id") or ""),
        "owner_id": row_owner,
        "workspace_id": row.get("workspace_id"),
        "workflow_type": row.get("workflow_type"),
        "title": row.get("title") or "",
        "question": row.get("question") or "",
        "status": row.get("status") or "completed",
        "scoped_paper_ids": list(row.get("scoped_paper_ids") or []),
        "output_payload": output_payload,
        "citations": list(row.get("citations") or []),
        "workflow_execution_id": execution_id,
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def create_workflow_deliverable(
    caller: AuthenticatedCaller,
    *,
    workflow_type: str,
    title: str,
    question: str = "",
    status: str = "completed",
    workspace_id: uuid.UUID | str | None = None,
    scoped_paper_ids: Sequence[str] = (),
    output_payload: dict[str, Any] | None = None,
    citations: Sequence[dict[str, Any]] = (),
    workflow_execution_id: str | None = None,
) -> dict[str, Any]:
    if workflow_type not in _WORKFLOW_DELIVERABLE_TYPES:
        raise IdentityValidationError(f"Unsupported workflow_type '{workflow_type}'.")
    if status not in _WORKFLOW_DELIVERABLE_STATUSES:
        raise IdentityValidationError(f"Unsupported status '{status}'.")
    clean_title = " ".join(str(title or "").split())[:240]
    if not clean_title:
        raise IdentityValidationError("Deliverable title cannot be empty.")

    ws_uuid: str | None = None
    if workspace_id is not None and str(workspace_id).strip():
        caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
        ws_uuid = str(ws.workspace_id)
    else:
        caller_uuid, token = _validate_caller(caller)

    verified_papers = list(_normalize_scoped_paper_uuids(caller, scoped_paper_ids))
    clean_payload = dict(output_payload) if isinstance(output_payload, dict) else {}
    clean_citations = [dict(c) for c in citations if isinstance(c, dict)][:50]
    exec_id = _normalize_workflow_execution_id(
        workflow_execution_id or clean_payload.get("workflow_execution_id")
    )

    if not exec_id and workflow_type in {"literature_review", "paper_comparison"}:
        # Manual saves have no workflow run ID. Deduplicate identical versions only.
        version = json.dumps(
            [clean_title, question, status, verified_papers, clean_payload, clean_citations],
            sort_keys=True, separators=(",", ":"),
        )
        exec_id = str(uuid.uuid5(uuid.NAMESPACE_URL, version))

    project_url, publishable_key = _supabase_rpc_config()
    if exec_id:
        clean_payload["workflow_execution_id"] = exec_id
        dup_params: dict[str, str] = {
            "select": "id,owner_id,workspace_id,workflow_type,title,question,status,scoped_paper_ids,output_payload,citations,created_at,updated_at",
            "owner_id": f"eq.{caller_uuid}",
            "workflow_type": f"eq.{workflow_type}",
            "output_payload->>workflow_execution_id": f"eq.{exec_id}",
            "limit": "1",
        }
        dup_params["workspace_id"] = f"eq.{ws_uuid}" if ws_uuid else "is.null"
        existing_rows = _postgrest_get(
            project_url=project_url,
            publishable_key=publishable_key,
            access_token=token,
            resource="research_workflow_deliverables",
            params=dup_params,
        )
        if existing_rows:
            existing_parsed = _parse_workflow_deliverable_row(existing_rows[0], caller_uuid=caller_uuid)
            if existing_parsed is not None:
                return existing_parsed

    # A stable primary key closes the race between the legacy lookup and insert.
    execution_key = uuid.uuid5(uuid.NAMESPACE_URL, f"researchgraph/deliverables/{caller_uuid}/{ws_uuid}/{workflow_type}/{exec_id}")
    try:
        rows = _postgrest_request(
            "POST",
            project_url=project_url,
            publishable_key=publishable_key,
            access_token=token,
            resource="research_workflow_deliverables",
            json_body={
                **({"id": str(execution_key)} if exec_id else {}),
                "owner_id": caller_uuid,
                "workspace_id": ws_uuid,
                "workflow_type": workflow_type,
                "title": clean_title,
                "question": str(question or "")[:2000],
                "status": status,
                "scoped_paper_ids": verified_papers,
                "output_payload": clean_payload,
                "citations": clean_citations,
            },
            prefer="return=representation",
        )
    except AliasConflictError:
        if not exec_id:
            raise
        rows = _postgrest_get(
            project_url=project_url, publishable_key=publishable_key, access_token=token,
            resource="research_workflow_deliverables", params={**dup_params, "id": f"eq.{execution_key}"},
        )
        if not rows:
            raise
    if not rows:
        raise PaperIdentityError("Supabase failed to return saved deliverable record.")
    parsed = _parse_workflow_deliverable_row(rows[0], caller_uuid=caller_uuid)
    if parsed is None:
        raise PaperIdentityError("Supabase returned an unauthorized deliverable record.")
    return parsed


def list_workflow_deliverables(
    caller: AuthenticatedCaller,
    *,
    workspace_id: uuid.UUID | str | None = None,
    workflow_type: str | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    ws_uuid: str | None = None
    if workspace_id is not None and str(workspace_id).strip():
        caller_uuid, token, ws = _require_owned_workspace(caller, workspace_id)
        ws_uuid = str(ws.workspace_id)
    else:
        caller_uuid, token = _validate_caller(caller)

    params: dict[str, str] = {
        "select": "id,owner_id,workspace_id,workflow_type,title,question,status,scoped_paper_ids,output_payload,citations,created_at,updated_at",
        "owner_id": f"eq.{caller_uuid}",
        "order": "updated_at.desc",
        "limit": str(max(1, min(int(limit), 100))),
    }
    if ws_uuid:
        params["workspace_id"] = f"eq.{ws_uuid}"
    if workflow_type and workflow_type in _WORKFLOW_DELIVERABLE_TYPES:
        params["workflow_type"] = f"eq.{workflow_type}"

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="research_workflow_deliverables",
        params=params,
    )
    results: list[dict[str, Any]] = []
    for row in rows:
        parsed = _parse_workflow_deliverable_row(row, caller_uuid=caller_uuid)
        if parsed is not None:
            results.append(parsed)
    return results


def get_workflow_deliverable(
    caller: AuthenticatedCaller,
    deliverable_id: uuid.UUID | str,
) -> dict[str, Any]:
    caller_uuid, token = _validate_caller(caller)
    target_uuid = _normalize_target_uuid(deliverable_id, "deliverable_id")
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_get(
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="research_workflow_deliverables",
        params={
            "select": "id,owner_id,workspace_id,workflow_type,title,question,status,scoped_paper_ids,output_payload,citations,created_at,updated_at",
            "id": f"eq.{target_uuid}",
            "owner_id": f"eq.{caller_uuid}",
            "limit": "1",
        },
    )
    if not rows:
        raise WorkspaceResourceNotFoundError("Workflow deliverable not found.")
    parsed = _parse_workflow_deliverable_row(rows[0], caller_uuid=caller_uuid)
    if parsed is None:
        raise WorkspaceResourceNotFoundError("Workflow deliverable not found.")
    return parsed


def delete_workflow_deliverable(
    caller: AuthenticatedCaller,
    deliverable_id: uuid.UUID | str,
) -> None:
    caller_uuid, token = _validate_caller(caller)
    target_uuid = _normalize_target_uuid(deliverable_id, "deliverable_id")
    _ = get_workflow_deliverable(caller, target_uuid)
    project_url, publishable_key = _supabase_rpc_config()
    _postgrest_request(
        "DELETE",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="research_workflow_deliverables",
        params={"id": f"eq.{target_uuid}", "owner_id": f"eq.{caller_uuid}"},
        prefer="return=minimal",
    )
