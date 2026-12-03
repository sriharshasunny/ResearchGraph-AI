"""Transactional Supabase paper identity resolution service."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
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
        normalize_identifier,
        normalize_uuid,
        serialize_identifier_records,
    )
except ImportError:  # Supports backend-root execution: uvicorn main:app
    from identifiers import (
        ALLOWED_SOURCE_PROVIDERS,
        InvalidIdentifierError,
        NormalizedIdentifier,
        SUPPORTED_IDENTIFIER_TYPES,
        normalize_identifier,
        normalize_uuid,
        serialize_identifier_records,
    )

SourceProvider = Literal["openalex", "arxiv", "crossref", "manual_upload", "other"]
AccessType = Literal["open_access_pdf", "abstract_only", "metadata_only", "private_upload", "unknown"]
PaperIdentifier = NormalizedIdentifier

ALLOWED_ACCESS_TYPES = {"open_access_pdf", "abstract_only", "metadata_only", "private_upload", "unknown"}
_LOOKUP_BATCH_SIZE = 20
_PAPERS_SELECT_COLUMNS = (
    "id,owner_id,title,abstract,publication_year,venue,"
    "source_provider,source_url,pdf_url,open_access,access_type,"
    "metadata,created_at,updated_at"
)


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


def _postgrest_get(
    *,
    project_url: str,
    publishable_key: str,
    access_token: str,
    resource: str,
    params: dict[str, str],
) -> list[dict[str, Any]]:
    try:
        response = requests.get(
            f"{project_url}/rest/v1/{resource}",
            params=params,
            headers={
                "apikey": publishable_key,
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json",
            },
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
        raise PaperIdentityError("Supabase read endpoint was not found.")
    if response.status_code >= 400:
        raise _map_rpc_error(response.status_code, _parse_json_dict(response))

    try:
        payload = response.json()
    except ValueError as exc:
        raise PaperIdentityError("Supabase query returned malformed JSON.") from exc

    if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
        raise PaperIdentityError("Supabase query returned an unexpected response structure.")
    return payload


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

    row = rows[0]
    try:
        row_paper_uuid = normalize_uuid(str(row.get("id") or ""))
        row_owner_uuid = normalize_uuid(str(row.get("owner_id") or ""))
    except InvalidIdentifierError as exc:
        raise PaperIdentityError("Supabase papers query returned an invalid UUID.") from exc

    # Defense-in-depth owner guard alongside RLS: never disclose another owner's row.
    if row_owner_uuid != caller_uuid:
        return None
    if row_paper_uuid != target_uuid:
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
