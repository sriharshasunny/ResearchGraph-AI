"""DOI-first authoritative bibliographic metadata resolution for ResearchGraph AI.

This module resolves paper metadata exclusively from normalized public
identifiers (DOI) against Crossref (primary) and OpenAlex (secondary), without
ever transmitting private PDF contents, extracted text, or credentials.

Precedence policy (applied consistently on upload and repair):
1. Explicitly user-confirmed valid metadata.
2. Exact DOI-matched bibliographic metadata from Crossref / OpenAlex.
3. Validated academic title/authors extracted from PDF page 1 only.
4. Safe filename-derived suggestion (only if non-suspicious/non-generic).
5. Explicit ``needs_review`` state with a safe fallback display title.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import html
import logging
import re
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import quote

import requests

try:
    from .identifiers import InvalidIdentifierError, normalize_doi
    from .private_assets import (
        _normalize_title_tokens,
        extract_authors_from_pdf_text,
        extract_title_from_pdf_pages,
        filter_verified_author_names,
        is_suspicious_pdf_title,
    )
except ImportError:  # Supports Render's backend-root command: uvicorn main:app
    from identifiers import InvalidIdentifierError, normalize_doi
    from private_assets import (
        _normalize_title_tokens,
        extract_authors_from_pdf_text,
        extract_title_from_pdf_pages,
        filter_verified_author_names,
        is_suspicious_pdf_title,
    )

logger = logging.getLogger("researchgraph.metadata_resolution")

METADATA_STATUS_VERIFIED = "verified"
METADATA_STATUS_EXTRACTED = "extracted_from_pdf"
METADATA_STATUS_NEEDS_REVIEW = "needs_review"

FALLBACK_DISPLAY_TITLE = "Title unavailable — metadata needs review"

CROSSREF_API_BASE = "https://api.crossref.org/works"
OPENALEX_API_BASE = "https://api.openalex.org/works"
DEFAULT_LOOKUP_TIMEOUT_SECONDS = 8.0
DEFAULT_USER_AGENT = "ResearchGraph-AI/1.0 (https://researchgraph-ai.vercel.app; mailto:support@researchgraph.ai)"

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_FILENAME_CLEAN_RE = re.compile(r"[_\-]+")
_DOI_PREFIX_RE = re.compile(r"^https?://(?:dx\.)?doi\.org/", re.IGNORECASE)

HttpGetCallable = Callable[[str, Mapping[str, str], float], Any]


@dataclass(frozen=True)
class ResolvedBibliographicMetadata:
    """Normalized bibliographic record returned by a public DOI provider."""

    doi: str
    title: str | None = None
    authors: tuple[str, ...] = ()
    publication_year: int | None = None
    venue: str | None = None
    abstract: str | None = None
    source_provider: str = "crossref"
    source_url: str | None = None
    raw_provenance: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MetadataResolutionResult:
    """Final merged metadata and provenance decision for upload or repair."""

    title: str
    authors: tuple[str, ...]
    publication_year: int | None
    venue: str | None
    abstract: str | None
    doi: str | None
    metadata_status: str
    metadata_source: str
    needs_review: bool
    conflict_detected: bool
    reason: str
    provenance: dict[str, Any] = field(default_factory=dict)


def _clean_text(value: Any, *, max_len: int = 2000) -> str | None:
    if not isinstance(value, str):
        return None
    unescaped = html.unescape(_HTML_TAG_RE.sub(" ", value))
    cleaned = _WHITESPACE_RE.sub(" ", unescaped).strip()
    if not cleaned:
        return None
    return cleaned[:max_len]


def _normalize_doi_strict(raw_doi: str | None) -> str | None:
    if not isinstance(raw_doi, str) or not raw_doi.strip():
        return None
    candidate = _DOI_PREFIX_RE.sub("", raw_doi.strip())
    try:
        return normalize_doi(candidate).normalized_value
    except InvalidIdentifierError:
        return None


def _valid_year(raw_year: Any) -> int | None:
    if isinstance(raw_year, bool) or raw_year is None:
        return None
    try:
        year = int(raw_year)
    except (TypeError, ValueError):
        return None
    if 1000 <= year <= 3000:
        return year
    return None


def _extract_year_from_crossref(message: Mapping[str, Any]) -> int | None:
    for key in ("published-print", "published-online", "published", "issued", "created"):
        part = message.get(key)
        if isinstance(part, Mapping):
            date_parts = part.get("date-parts")
            if isinstance(date_parts, list) and date_parts and isinstance(date_parts[0], list) and date_parts[0]:
                yr = _valid_year(date_parts[0][0])
                if yr is not None:
                    return yr
    return None


def _extract_authors_from_crossref(message: Mapping[str, Any]) -> tuple[str, ...]:
    raw_authors = message.get("author")
    if not isinstance(raw_authors, list):
        return ()
    names: list[str] = []
    for entry in raw_authors:
        if not isinstance(entry, Mapping):
            continue
        given = _clean_text(entry.get("given"), max_len=80) or ""
        family = _clean_text(entry.get("family"), max_len=80) or ""
        literal = _clean_text(entry.get("name"), max_len=120) or ""
        full = f"{given} {family}".strip() if (given or family) else literal
        if full:
            names.append(full[:120])
    return tuple(names)


def _reconstruct_openalex_abstract(inverted_index: Any) -> str | None:
    if not isinstance(inverted_index, Mapping) or not inverted_index:
        return None
    positions: dict[int, str] = {}
    for word, idxs in inverted_index.items():
        if not isinstance(word, str) or not isinstance(idxs, list):
            continue
        for idx in idxs:
            if isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < 10_000:
                positions[idx] = word
    if not positions:
        return None
    ordered = [positions[i] for i in sorted(positions.keys())]
    return _clean_text(" ".join(ordered), max_len=20000)


def _default_http_get(url: str, headers: Mapping[str, str], timeout: float) -> Any:
    return requests.get(
        url,
        headers=dict(headers),
        timeout=float(timeout),
        allow_redirects=True,
    )


def _safe_json_from_response(response: Any) -> dict[str, Any] | None:
    if response is None:
        return None
    status_code = getattr(response, "status_code", None)
    if status_code != 200:
        return None
    try:
        payload = response.json()
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


def fetch_crossref_doi_metadata(
    raw_doi: str | None,
    *,
    http_get: HttpGetCallable | None = None,
    timeout: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS,
) -> ResolvedBibliographicMetadata | None:
    """Fetch and strictly verify DOI metadata from Crossref.

    Only the normalized DOI is sent to Crossref. Responses whose DOI does not
    match ``requested_doi`` exactly after normalization are rejected.
    """
    requested_doi = _normalize_doi_strict(raw_doi)
    if not requested_doi:
        return None

    url = f"{CROSSREF_API_BASE}/{quote(requested_doi, safe='')}"
    headers = {"Accept": "application/json", "User-Agent": DEFAULT_USER_AGENT}
    getter = http_get or _default_http_get
    response = None
    try:
        response = getter(url, headers, float(timeout))
        payload = _safe_json_from_response(response)
    except Exception as exc:
        logger.debug("Crossref DOI lookup failed for %s: %s", requested_doi, type(exc).__name__)
        return None
    finally:
        close_fn = getattr(response, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass
    if not payload:
        return None
    message = payload.get("message")
    if not isinstance(message, Mapping):
        return None

    returned_doi = _normalize_doi_strict(message.get("DOI"))
    if returned_doi != requested_doi:
        logger.warning("Crossref DOI mismatch rejected: requested=%s returned=%s", requested_doi, returned_doi)
        return None

    titles = message.get("title")
    title = _clean_text(titles[0], max_len=2000) if isinstance(titles, list) and titles else None
    authors = _extract_authors_from_crossref(message)
    year = _extract_year_from_crossref(message)
    venues = message.get("container-title")
    venue = _clean_text(venues[0], max_len=400) if isinstance(venues, list) and venues else None
    abstract = _clean_text(message.get("abstract"), max_len=20000)
    source_url = _clean_text(message.get("URL"), max_len=500) or f"https://doi.org/{requested_doi}"

    return ResolvedBibliographicMetadata(
        doi=requested_doi,
        title=title,
        authors=authors,
        publication_year=year,
        venue=venue,
        abstract=abstract,
        source_provider="crossref",
        source_url=source_url,
        raw_provenance={
            "provider": "crossref",
            "doi_verified": True,
            "requested_doi": requested_doi,
            "returned_doi": returned_doi,
            "looked_up_at": datetime.now(timezone.utc).isoformat(),
        },
    )


def fetch_openalex_doi_metadata(
    raw_doi: str | None,
    *,
    http_get: HttpGetCallable | None = None,
    timeout: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS,
) -> ResolvedBibliographicMetadata | None:
    """Fetch and strictly verify DOI metadata from OpenAlex.

    Only the normalized DOI is sent to OpenAlex. Responses whose DOI does not
    match ``requested_doi`` exactly after normalization are rejected.
    """
    requested_doi = _normalize_doi_strict(raw_doi)
    if not requested_doi:
        return None

    doi_url = f"https://doi.org/{requested_doi}"
    url = f"{OPENALEX_API_BASE}/{quote(doi_url, safe=':/')}"
    headers = {"Accept": "application/json", "User-Agent": DEFAULT_USER_AGENT}
    getter = http_get or _default_http_get
    response = None
    try:
        response = getter(url, headers, float(timeout))
        payload = _safe_json_from_response(response)
    except Exception as exc:
        logger.debug("OpenAlex DOI lookup failed for %s: %s", requested_doi, type(exc).__name__)
        return None
    finally:
        close_fn = getattr(response, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass
    if not payload:
        return None

    returned_doi = _normalize_doi_strict(payload.get("doi"))
    if returned_doi != requested_doi:
        logger.warning("OpenAlex DOI mismatch rejected: requested=%s returned=%s", requested_doi, returned_doi)
        return None

    title = _clean_text(payload.get("title") or payload.get("display_name"), max_len=2000)
    authors_list: list[str] = []
    authorships = payload.get("authorships")
    if isinstance(authorships, list):
        for entry in authorships:
            if not isinstance(entry, Mapping):
                continue
            author_obj = entry.get("author")
            if isinstance(author_obj, Mapping):
                name = _clean_text(author_obj.get("display_name"), max_len=120)
                if name:
                    authors_list.append(name)
    year = _valid_year(payload.get("publication_year"))
    venue: str | None = None
    primary_loc = payload.get("primary_location")
    if isinstance(primary_loc, Mapping):
        source = primary_loc.get("source")
        if isinstance(source, Mapping):
            venue = _clean_text(source.get("display_name"), max_len=400)
    abstract = _reconstruct_openalex_abstract(payload.get("abstract_inverted_index"))
    source_url = _clean_text(payload.get("id"), max_len=500) or doi_url

    return ResolvedBibliographicMetadata(
        doi=requested_doi,
        title=title,
        authors=tuple(authors_list),
        publication_year=year,
        venue=venue,
        abstract=abstract,
        source_provider="openalex",
        source_url=source_url,
        raw_provenance={
            "provider": "openalex",
            "doi_verified": True,
            "requested_doi": requested_doi,
            "returned_doi": returned_doi,
            "looked_up_at": datetime.now(timezone.utc).isoformat(),
        },
    )


def lookup_doi_metadata(
    raw_doi: str | None,
    *,
    http_get: HttpGetCallable | None = None,
    timeout: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS,
) -> ResolvedBibliographicMetadata | None:
    """Resolve DOI metadata using Crossref (primary) and OpenAlex (secondary).

    If Crossref returns a verified exact-DOI record missing optional fields
    (such as venue, abstract, authors, or year), missing fields are filled
    only from an exact-DOI-matched OpenAlex record.
    """
    requested_doi = _normalize_doi_strict(raw_doi)
    if not requested_doi:
        return None

    crossref = fetch_crossref_doi_metadata(requested_doi, http_get=http_get, timeout=timeout)
    if crossref and crossref.title and crossref.authors and crossref.publication_year and crossref.venue and crossref.abstract:
        return crossref

    openalex = fetch_openalex_doi_metadata(requested_doi, http_get=http_get, timeout=timeout)
    if crossref is None:
        return openalex
    if openalex is None:
        return crossref

    merged_providers = ["crossref", "openalex"]
    return ResolvedBibliographicMetadata(
        doi=requested_doi,
        title=crossref.title or openalex.title,
        authors=crossref.authors or openalex.authors,
        publication_year=crossref.publication_year or openalex.publication_year,
        venue=crossref.venue or openalex.venue,
        abstract=crossref.abstract or openalex.abstract,
        source_provider="crossref",
        source_url=crossref.source_url or openalex.source_url,
        raw_provenance={
            **crossref.raw_provenance,
            "enriched_from": merged_providers,
            "doi_verified": True,
        },
    )


def detect_title_conflict(doi_title: str | None, pdf_page_one_title: str | None) -> bool:
    """Return True when a verified DOI title and page-1 PDF title sharply disagree."""
    if not doi_title or not pdf_page_one_title:
        return False
    if is_suspicious_pdf_title(pdf_page_one_title, from_page_one=True):
        return False
    doi_tokens = _normalize_title_tokens(doi_title)
    pdf_tokens = _normalize_title_tokens(pdf_page_one_title)
    if len(doi_tokens) < 2 or len(pdf_tokens) < 2:
        return False
    overlap = len(doi_tokens & pdf_tokens) / max(min(len(doi_tokens), len(pdf_tokens)), 1)
    return overlap < 0.20


def _clean_filename_suggestion(file_name: str | None) -> str | None:
    if not isinstance(file_name, str) or not file_name.strip():
        return None
    stem = file_name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if stem.lower().endswith(".pdf"):
        stem = stem[:-4]
    cleaned = _WHITESPACE_RE.sub(" ", _FILENAME_CLEAN_RE.sub(" ", stem)).strip()
    if not cleaned or is_suspicious_pdf_title(cleaned, from_page_one=False):
        return None
    return cleaned[:220]


def _extract_stored_author_names(metadata: Mapping[str, Any] | None) -> list[str]:
    if not isinstance(metadata, Mapping):
        return []
    raw_authors = metadata.get("authors")
    if not isinstance(raw_authors, list):
        return []
    out: list[str] = []
    for entry in raw_authors:
        if isinstance(entry, str) and entry.strip():
            out.append(entry.strip())
        elif isinstance(entry, Mapping):
            name = entry.get("name")
            if isinstance(name, str) and name.strip():
                out.append(name.strip())
    return out


def resolve_authoritative_paper_metadata(
    *,
    doi: str | None = None,
    user_title: str | None = None,
    title_confirmed: bool = False,
    user_authors: Sequence[str] = (),
    authors_confirmed: bool = False,
    user_year: int | None = None,
    year_confirmed: bool = False,
    user_abstract: str | None = None,
    pdf_title_hint: str | None = None,
    pdf_authors_hint: Sequence[str] = (),
    pdf_abstract_hint: str | None = None,
    sample_pages: Sequence[dict[str, Any]] = (),
    file_name: str | None = None,
    existing_title: str | None = None,
    existing_authors: Sequence[str] = (),
    existing_year: int | None = None,
    existing_venue: str | None = None,
    existing_abstract: str | None = None,
    existing_metadata_status: str | None = None,
    provider_record: ResolvedBibliographicMetadata | None = None,
    perform_lookup: bool = True,
    http_get: HttpGetCallable | None = None,
    timeout: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS,
) -> MetadataResolutionResult:
    """Apply the 5-tier metadata precedence policy safely and deterministically."""
    normalized_doi = _normalize_doi_strict(doi)
    resolved_provider = provider_record
    if resolved_provider is None and normalized_doi and perform_lookup:
        resolved_provider = lookup_doi_metadata(normalized_doi, http_get=http_get, timeout=timeout)

    page_one_title = extract_title_from_pdf_pages(sample_pages) if sample_pages else None
    valid_pdf_title = None
    if page_one_title and not is_suspicious_pdf_title(page_one_title, from_page_one=True):
        valid_pdf_title = page_one_title
    elif pdf_title_hint and not is_suspicious_pdf_title(pdf_title_hint, from_page_one=False):
        valid_pdf_title = _clean_text(pdf_title_hint, max_len=2000)

    pdf_authors = list(filter_verified_author_names(list(pdf_authors_hint), allow_single_token=False))
    if not pdf_authors and sample_pages:
        pdf_authors = list(extract_authors_from_pdf_text(sample_pages))

    clean_user_title = _clean_text(user_title, max_len=2000)
    clean_user_authors = filter_verified_author_names(list(user_authors), allow_single_token=True)
    clean_user_year = _valid_year(user_year)
    clean_existing_title = _clean_text(existing_title, max_len=2000)
    existing_title_valid = bool(clean_existing_title and not is_suspicious_pdf_title(clean_existing_title, from_page_one=False))
    clean_existing_authors = [a.strip() for a in existing_authors if isinstance(a, str) and a.strip()]
    clean_existing_year = _valid_year(existing_year)
    clean_existing_venue = _clean_text(existing_venue, max_len=400)
    clean_existing_abstract = _clean_text(existing_abstract, max_len=20000)

    conflict_detected = False
    if resolved_provider and resolved_provider.title and valid_pdf_title:
        conflict_detected = detect_title_conflict(resolved_provider.title, valid_pdf_title)

    # Tier 1: Explicitly user-confirmed valid metadata
    final_title: str | None = None
    title_source = "none"
    title_status = METADATA_STATUS_NEEDS_REVIEW
    reason = "no_authoritative_metadata"

    if title_confirmed and clean_user_title and not is_suspicious_pdf_title(clean_user_title, from_page_one=True):
        final_title = clean_user_title
        title_source = "user_confirmed"
        title_status = METADATA_STATUS_VERIFIED
        reason = "user_confirmed_title"
    # Tier 2: Exact DOI-matched bibliographic metadata (Crossref / OpenAlex)
    elif resolved_provider and resolved_provider.title:
        final_title = resolved_provider.title
        title_source = resolved_provider.source_provider
        title_status = METADATA_STATUS_NEEDS_REVIEW if conflict_detected else METADATA_STATUS_VERIFIED
        reason = "doi_pdf_title_conflict" if conflict_detected else f"doi_verified_{resolved_provider.source_provider}"
    # Preserve an existing verified canonical title rather than degrading it
    elif existing_title_valid and existing_metadata_status == METADATA_STATUS_VERIFIED:
        final_title = clean_existing_title
        title_source = "existing_verified"
        title_status = METADATA_STATUS_VERIFIED
        reason = "preserved_existing_verified_title"
    # Tier 3: Validated page-1 PDF title
    elif valid_pdf_title:
        final_title = valid_pdf_title
        title_source = "pdf_page_1"
        title_status = METADATA_STATUS_EXTRACTED
        reason = "extracted_from_pdf_page_1"
    # Preserve valid existing canonical title over filename/unconfirmed form input
    elif existing_title_valid:
        final_title = clean_existing_title
        title_source = "existing_canonical"
        title_status = METADATA_STATUS_EXTRACTED
        reason = "preserved_existing_canonical_title"
    # Unconfirmed user title only if non-suspicious
    elif clean_user_title and not is_suspicious_pdf_title(clean_user_title, from_page_one=False):
        final_title = clean_user_title
        title_source = "user_provided_unconfirmed"
        title_status = METADATA_STATUS_EXTRACTED
        reason = "unconfirmed_valid_user_title"
    # Tier 4: Safe filename-derived suggestion
    else:
        filename_suggestion = _clean_filename_suggestion(file_name)
        if filename_suggestion:
            final_title = filename_suggestion
            title_source = "filename_suggestion"
            title_status = METADATA_STATUS_NEEDS_REVIEW
            reason = "filename_suggestion_needs_review"
        else:
            # Tier 5: Safe fallback display title
            final_title = FALLBACK_DISPLAY_TITLE
            title_source = "fallback"
            title_status = METADATA_STATUS_NEEDS_REVIEW
            reason = "title_unavailable_needs_review"

    # Authors precedence
    if authors_confirmed and clean_user_authors:
        final_authors = tuple(clean_user_authors)
    elif resolved_provider and resolved_provider.authors:
        final_authors = resolved_provider.authors
    elif existing_metadata_status == METADATA_STATUS_VERIFIED and clean_existing_authors:
        final_authors = tuple(clean_existing_authors)
    elif pdf_authors:
        final_authors = tuple(pdf_authors)
    elif clean_existing_authors:
        final_authors = tuple(clean_existing_authors)
    elif clean_user_authors:
        final_authors = tuple(clean_user_authors)
    else:
        final_authors = ()

    # Publication year precedence (never replace a valid existing/DOI year with None or unverified current year)
    if year_confirmed and clean_user_year is not None:
        final_year = clean_user_year
    elif resolved_provider and resolved_provider.publication_year is not None:
        final_year = resolved_provider.publication_year
    elif clean_existing_year is not None:
        final_year = clean_existing_year
    elif clean_user_year is not None:
        final_year = clean_user_year
    else:
        final_year = None

    # Venue precedence
    final_venue = (
        (resolved_provider.venue if resolved_provider else None)
        or clean_existing_venue
        or None
    )

    # Abstract precedence
    clean_user_abstract = _clean_text(user_abstract, max_len=20000)
    clean_pdf_abstract = _clean_text(pdf_abstract_hint, max_len=20000)
    final_abstract = (
        clean_user_abstract
        or (resolved_provider.abstract if resolved_provider else None)
        or clean_existing_abstract
        or clean_pdf_abstract
        or None
    )

    provenance: dict[str, Any] = {
        "metadata_status": title_status,
        "metadata_source": title_source,
        "needs_review": title_status == METADATA_STATUS_NEEDS_REVIEW,
        "conflict_detected": conflict_detected,
        "reason": reason,
    }
    if resolved_provider is not None:
        provenance["provider_provenance"] = dict(resolved_provider.raw_provenance)
        provenance["doi_verified"] = True
        if resolved_provider.source_url:
            provenance["source_url"] = resolved_provider.source_url

    return MetadataResolutionResult(
        title=final_title,
        authors=final_authors,
        publication_year=final_year,
        venue=final_venue,
        abstract=final_abstract,
        doi=normalized_doi,
        metadata_status=title_status,
        metadata_source=title_source,
        needs_review=title_status == METADATA_STATUS_NEEDS_REVIEW,
        conflict_detected=conflict_detected,
        reason=reason,
        provenance=provenance,
    )


def extract_doi_from_paper_and_aliases(
    stored_metadata: Mapping[str, Any] | None,
    identifiers: Sequence[Any] = (),
) -> str | None:
    """Return the first strictly normalized DOI associated with a paper record."""
    if isinstance(stored_metadata, Mapping):
        direct = _normalize_doi_strict(stored_metadata.get("doi"))
        if direct:
            return direct
        ids = stored_metadata.get("ids")
        if isinstance(ids, Mapping):
            nested = _normalize_doi_strict(ids.get("doi"))
            if nested:
                return nested
    for ident in identifiers:
        ident_type = getattr(ident, "identifier_type", None)
        if ident_type == "doi":
            value = getattr(ident, "normalized_value", None) or getattr(ident, "original_value", None)
            norm = _normalize_doi_strict(value)
            if norm:
                return norm
    return None


def build_metadata_repair_plan(
    *,
    paper_id: str,
    stored_title: str | None,
    stored_metadata: Mapping[str, Any] | None,
    stored_year: int | None,
    stored_venue: str | None,
    stored_abstract: str | None,
    identifiers: Sequence[Any] = (),
    sample_pages: Sequence[dict[str, Any]] = (),
    provider_record: ResolvedBibliographicMetadata | None = None,
    perform_lookup: bool = True,
    http_get: HttpGetCallable | None = None,
    timeout: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Build a safe, idempotent repair plan for an existing paper record."""
    meta = dict(stored_metadata or {})
    old_authors = _extract_stored_author_names(meta)
    doi = extract_doi_from_paper_and_aliases(meta, identifiers)
    existing_status = meta.get("metadata_status") if isinstance(meta.get("metadata_status"), str) else None

    resolved = resolve_authoritative_paper_metadata(
        doi=doi,
        existing_title=stored_title,
        existing_authors=old_authors,
        existing_year=stored_year,
        existing_venue=stored_venue,
        existing_abstract=stored_abstract,
        existing_metadata_status=existing_status,
        sample_pages=sample_pages,
        provider_record=provider_record,
        perform_lookup=perform_lookup,
        http_get=http_get,
        timeout=timeout,
    )

    old_snapshot = {
        "title": stored_title,
        "authors": old_authors,
        "year": stored_year,
        "venue": stored_venue,
        "abstract": stored_abstract,
        "doi": doi,
        "metadata_status": existing_status,
    }
    proposed_snapshot = {
        "title": resolved.title,
        "authors": list(resolved.authors),
        "year": resolved.publication_year,
        "venue": resolved.venue,
        "abstract": resolved.abstract,
        "doi": resolved.doi,
        "metadata_status": resolved.metadata_status,
        "metadata_source": resolved.metadata_source,
    }

    changed_fields: list[str] = []
    if (stored_title or "") != (resolved.title or ""):
        changed_fields.append("title")
    if old_authors != list(resolved.authors):
        changed_fields.append("authors")
    if stored_year != resolved.publication_year and resolved.publication_year is not None:
        changed_fields.append("year")
    if (stored_venue or "") != (resolved.venue or "") and resolved.venue:
        changed_fields.append("venue")
    if not (stored_abstract or "").strip() and (resolved.abstract or "").strip():
        changed_fields.append("abstract")
    if existing_status != resolved.metadata_status:
        changed_fields.append("metadata_status")

    return {
        "paper_id": paper_id,
        "doi": doi,
        "old": old_snapshot,
        "proposed": proposed_snapshot,
        "changed_fields": changed_fields,
        "should_update": bool(changed_fields),
        "metadata_status": resolved.metadata_status,
        "metadata_source": resolved.metadata_source,
        "needs_review": resolved.needs_review,
        "conflict_detected": resolved.conflict_detected,
        "reason": resolved.reason,
        "provenance": resolved.provenance,
    }
