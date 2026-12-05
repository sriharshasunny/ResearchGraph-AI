"""Transactional Supabase paper identity resolution service."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
import re
from typing import Any, Literal, Sequence
from urllib.parse import urlparse
import uuid

import requests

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
_WORKSPACES_SELECT_COLUMNS = "id,owner_id,name,description,archived_at,created_at,updated_at"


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
    access_token: str,
    resource: str,
    params: dict[str, str] | None = None,
    json_body: dict[str, Any] | list[dict[str, Any]] | None = None,
    prefer: str | None = None,
) -> list[dict[str, Any]]:
    headers = {
        "apikey": publishable_key,
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }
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


def update_owned_paper_for_private_upload(
    caller: AuthenticatedCaller,
    *,
    paper_id: uuid.UUID | str,
    title: str,
    abstract: str | None,
    authors: Sequence[str],
    publication_year: int | None,
) -> StoredPaperRecord:
    """Update only the authenticated user's canonical paper row for a manual PDF upload."""
    caller_uuid, token = _validate_caller(caller)
    try:
        target_uuid = normalize_uuid(str(paper_id))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError("paper_id must be a valid canonical UUID.") from exc

    existing = get_owned_paper(caller, target_uuid)
    if existing is None:
        raise PaperIdentityError("Paper not found.")

    cleaned_title = title.strip()[:2000]
    if not cleaned_title:
        raise IdentityValidationError("Paper title is required.")
    if publication_year is not None and (
        isinstance(publication_year, bool)
        or not isinstance(publication_year, int)
        or not 1000 <= publication_year <= 3000
    ):
        raise IdentityValidationError("publication_year must be an integer between 1000 and 3000.")

    cleaned_authors = [
        item.strip()[:500]
        for item in authors
        if isinstance(item, str) and item.strip()
    ][:100]
    metadata = dict(existing.metadata or {})
    if cleaned_authors:
        metadata["authors"] = [{"name": item, "id": None} for item in cleaned_authors]
    payload: dict[str, Any] = {
        "title": cleaned_title,
        "abstract": abstract.strip()[:100_000] if isinstance(abstract, str) and abstract.strip() else existing.abstract,
        "source_provider": "manual_upload",
        "access_type": "private_upload",
        "open_access": False,
        "metadata": metadata,
        "publication_year": publication_year if publication_year is not None else existing.publication_year,
    }

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "PATCH",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="papers",
        params={
            "id": f"eq.{target_uuid}",
            "owner_id": f"eq.{caller_uuid}",
            "select": _PAPERS_SELECT_COLUMNS,
        },
        json_body=payload,
        prefer="return=representation",
    )
    if not rows:
        raise PaperIdentityError("Paper not found.")
    stored = _parse_stored_paper_row(
        rows[0],
        caller_uuid=caller_uuid,
        expected_paper_uuid=target_uuid,
    )
    if stored is None:
        raise PaperIdentityError("Paper not found.")
    return stored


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
        },
    )
    records: list[StoredPaperRecord] = []
    for row in rows:
        parsed = _parse_stored_paper_row(row, caller_uuid=caller_uuid)
        if parsed is not None:
            records.append(parsed)
    return records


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

    return {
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
    return WorkspaceRecord(
        workspace_id=uuid.UUID(row_ws_uuid),
        owner_id=uuid.UUID(row_owner_uuid),
        name=name.strip(),
        description=str(row.get("description") or "") if isinstance(row.get("description"), str) else "",
        archived_at=row.get("archived_at") if isinstance(row.get("archived_at"), str) else None,
        created_at=row.get("created_at") if isinstance(row.get("created_at"), str) else None,
        updated_at=row.get("updated_at") if isinstance(row.get("updated_at"), str) else None,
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
) -> WorkspaceRecord:
    caller_uuid, token = _validate_caller(caller)
    cleaned_name = name.strip() if isinstance(name, str) else ""
    if not cleaned_name or len(cleaned_name) > 120:
        raise IdentityValidationError("Workspace name must be between 1 and 120 characters.")
    cleaned_desc = description.strip() if isinstance(description, str) else ""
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
        },
        prefer="return=representation",
    )
    if not rows:
        raise PaperIdentityError("Supabase failed to return created workspace.")
    parsed = _parse_workspace_row(rows[0], caller_uuid=caller_uuid)
    if parsed is None:
        raise PaperIdentityError("Supabase returned an unauthorized workspace record.")
    return parsed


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
) -> str:
    caller_uuid, token = _validate_caller(caller)
    ws = get_owned_workspace(caller, workspace_id)
    if ws is None:
        raise WorkspaceNotFoundError("Workspace not found.")
    stored = get_owned_paper(caller, paper_id)
    if stored is None:
        raise PaperIdentityError("Paper not found.")
    project_url, publishable_key = _supabase_rpc_config()
    _postgrest_request(
        "POST",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="workspace_papers",
        params={"on_conflict": "workspace_id,paper_id"},
        json_body={
            "owner_id": caller_uuid,
            "workspace_id": str(ws.workspace_id),
            "paper_id": str(stored.paper_id),
        },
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
