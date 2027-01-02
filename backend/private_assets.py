"""Private PDF validation, caller-scoped Supabase Storage operations, and asset metadata persistence."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Sequence
from urllib.parse import quote, unquote
import uuid

from fastapi import UploadFile
import requests

try:
    from .auth import AuthenticatedCaller
    from .identifiers import (
        InvalidIdentifierError,
        is_valid_uuid,
        normalize_uuid,
    )
    from .paper_identity import (
        IdentityAuthenticationError,
        IdentityServiceUnavailable,
        IdentityValidationError,
        PaperIdentityError,
        StoredPaperRecord,
        WorkspaceResourceNotFoundError,
        _PAPERS_SELECT_COLUMNS,
        _parse_stored_paper_row,
        _postgrest_request,
        _supabase_rpc_config,
        _validate_caller,
    )
except ImportError:  # Supports backend-root execution: uvicorn main:app
    from auth import AuthenticatedCaller
    from identifiers import (
        InvalidIdentifierError,
        is_valid_uuid,
        normalize_uuid,
    )
    from paper_identity import (
        IdentityAuthenticationError,
        IdentityServiceUnavailable,
        IdentityValidationError,
        PaperIdentityError,
        StoredPaperRecord,
        WorkspaceResourceNotFoundError,
        _PAPERS_SELECT_COLUMNS,
        _parse_stored_paper_row,
        _postgrest_request,
        _supabase_rpc_config,
        _validate_caller,
    )

PRIVATE_STORAGE_BUCKET = (
    os.getenv("SUPABASE_PRIVATE_BUCKET", "research-papers").strip() or "research-papers"
)
MAX_PRIVATE_PDF_BYTES = int(os.getenv("MAX_PDF_BYTES", str(40 * 1024 * 1024)))
MAX_PRIVATE_PDF_PAGES = max(1, int(os.getenv("MAX_PDF_PAGES", "250")))
_STREAM_CHUNK_BYTES = 64 * 1024
_ALLOWED_PDF_MIME_TYPES = {"application/pdf", "application/x-pdf"}
_ALLOWED_PROCESSING_STATUSES = {"uploaded", "processing", "indexed", "failed"}
_OBJECT_FILENAME_RE = re.compile(r"^[0-9a-fA-F-]{16,120}\.pdf$")

_PAPER_ASSETS_SELECT_COLUMNS = (
    "id,owner_id,paper_id,asset_kind,storage_bucket,storage_path,"
    "file_name,content_type,byte_size,checksum_sha256,version_number,"
    "processing_status,published_generation_id,error_message,created_at,updated_at"
)


class PrivateAssetValidationError(IdentityValidationError):
    """Raised when an uploaded PDF, MIME type, size, or path fails validation."""

    def __init__(self, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


class PrivateAssetStorageError(PaperIdentityError):
    """Raised when caller-authenticated Supabase Storage operations fail."""

    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class PrivateAssetNotFoundError(WorkspaceResourceNotFoundError):
    """Raised when an owned paper asset record or Storage object cannot be accessed."""


@dataclass(frozen=True, slots=True)
class PaperAssetRecord:
    asset_id: uuid.UUID
    owner_id: uuid.UUID
    paper_id: uuid.UUID
    asset_kind: str
    storage_bucket: str
    storage_path: str
    file_name: str
    content_type: str
    byte_size: int
    checksum_sha256: str
    version_number: int
    processing_status: str
    published_generation_id: str | None = None
    error_message: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


@dataclass(slots=True)
class StagedPdfUpload:
    temp_path: Path
    file_name: str
    content_type: str
    byte_size: int
    checksum_sha256: str
    page_count: int
    title_hint: str | None = None
    authors_hint: tuple[str, ...] = ()
    preview_text: str = ""
    abstract_hint: str | None = None
    abstract_provenance: dict[str, Any] | None = None

    def cleanup(self) -> None:
        if self.temp_path and self.temp_path.exists():
            self.temp_path.unlink(missing_ok=True)


def sanitize_pdf_filename(raw_name: str | None) -> str:
    """Return a safe display basename ending in .pdf without path components."""
    candidate = (raw_name or "").replace("\\", "/").split("/")[-1].strip()
    cleaned = "".join(ch for ch in candidate if ord(ch) >= 32 and ord(ch) != 127).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)[:240]
    if not cleaned:
        raise PrivateAssetValidationError("A PDF filename is required.", status_code=400)
    if not cleaned.lower().endswith(".pdf"):
        raise PrivateAssetValidationError(
            "Only PDF files (.pdf extension) are allowed.",
            status_code=400,
        )
    return cleaned


def validate_declared_pdf_mime(raw_content_type: str | None) -> str:
    """Validate uploaded multipart MIME type strictly against allowed PDF types."""
    mime = (raw_content_type or "").split(";")[0].strip().lower()
    if mime not in _ALLOWED_PDF_MIME_TYPES:
        raise PrivateAssetValidationError(
            "Invalid MIME type. Only application/pdf documents are accepted.",
            status_code=415,
        )
    return "application/pdf"


def build_private_storage_path(
    owner_id: uuid.UUID | str,
    paper_id: uuid.UUID | str,
    *,
    object_uuid: str | None = None,
) -> str:
    """Generate a deterministic-structure, unpredictable server-side owner/paper object key."""
    try:
        owner_uuid = normalize_uuid(str(owner_id))
        paper_uuid = normalize_uuid(str(paper_id))
        obj_uuid = normalize_uuid(object_uuid) if object_uuid else str(uuid.uuid4())
    except InvalidIdentifierError as exc:
        raise PrivateAssetValidationError("Invalid owner or paper UUID for storage path.") from exc
    return f"{owner_uuid}/{paper_uuid}/{obj_uuid}.pdf"


def validate_private_storage_path(
    owner_id: uuid.UUID | str,
    paper_id: uuid.UUID | str | None,
    storage_path: str,
) -> str:
    """Validate owner-scoped <owner_uuid>/<paper_uuid>/<object>.pdf storage paths against traversal."""
    if not isinstance(storage_path, str):
        raise PrivateAssetValidationError("Invalid storage object path.", status_code=400)
    raw = storage_path.strip()
    decoded = unquote(raw)
    if (
        not raw
        or ".." in raw
        or ".." in decoded
        or "\\" in raw
        or "\\" in decoded
        or raw.startswith("/")
        or raw.endswith("/")
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw)
    ):
        raise PrivateAssetValidationError("Invalid storage object path.", status_code=400)

    parts = raw.split("/")
    if len(parts) != 3:
        raise PrivateAssetValidationError("Storage object path must be owner-scoped.", status_code=400)

    try:
        expected_owner = normalize_uuid(str(owner_id))
        seg_owner = normalize_uuid(parts[0])
        seg_paper = normalize_uuid(parts[1])
        expected_paper = normalize_uuid(str(paper_id)) if paper_id is not None else None
    except InvalidIdentifierError as exc:
        raise PrivateAssetValidationError("Invalid UUID segment in storage path.", status_code=400) from exc

    if seg_owner != expected_owner:
        raise PrivateAssetValidationError("Cross-owner storage path access is forbidden.", status_code=403)
    if expected_paper is not None and seg_paper != expected_paper:
        raise PrivateAssetValidationError("Cross-paper storage path access is forbidden.", status_code=403)
    if not _OBJECT_FILENAME_RE.fullmatch(parts[2]):
        raise PrivateAssetValidationError("Invalid storage object filename.", status_code=400)
    return f"{seg_owner}/{seg_paper}/{parts[2].lower()}"


_GENERIC_AUTHOR_LABELS = frozenset({
    "author",
    "authors",
    "the author",
    "the authors",
    "unknown",
    "anonymous",
    "anon",
    "admin",
    "administrator",
    "user",
    "owner",
    "default",
    "guest",
    "test",
    "none",
    "null",
    "n/a",
    "na",
    "latex",
    "overleaf",
    "microsoft",
    "microsoft word",
    "word",
    "adobe",
    "adobe acrobat",
    "acrobat",
    "google docs",
    "pandoc",
    "pypdf",
    "reportlab",
    "editorial board",
    "researchgraph ai",
    "researchgraph ai authors",
    "unknown author",
    "publisher",
    "pdf producer",
    "producer",
    "creator",
})
_NON_PERSON_AUTHOR_RE = re.compile(
    r"(?:\bauthors?\b|\bpublisher\b|\bproducer\b|\bcreator\b|\bteam\b|\bgroup\b|\bconsortium\b|\bcommittee\b|\beditorial\b|"
    r"\buniversity\b|\bcollege\b|\binstitute\b|\bdepartment\b|\bfaculty\b|\blaboratory\b|"
    r"\bschool\s+of\b|\bcenter\s+for\b|\bcentre\s+for\b|https?://|www\.|@|\d)",
    re.I,
)
_PERSON_TOKEN_RE = re.compile(r"^[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'.-]*$")
_FRONTMATTER_STOP_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+|[IVX]+\.\s+)?(?:abstract|summary|keywords|index\s+terms|introduction|background)\b",
    re.I,
)
_ABSTRACT_START_RE = re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+|[IVX]+\.\s+)?(?:abstract|summary)\b[\s:—–-]*", re.I)
_POST_ABSTRACT_STOP_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+|[IVX]+\.\s+)?(?:keywords|key\s+words|index\s+terms|introduction|background|related\s+work|methodology|methods?|overview|preliminaries|theoretical\s+framework)\b",
    re.I,
)


def is_plausible_individual_author_name(
    candidate: str,
    *,
    allow_single_token: bool = False,
) -> bool:
    """Reject generic labels, placeholders, tools, emails, and affiliations while keeping individual person names."""
    cleaned = " ".join(str(candidate or "").replace("\u00a0", " ").split()).strip(" ,;:-•*")
    min_len = 2 if allow_single_token else 3
    if len(cleaned) < min_len or len(cleaned) > 80:
        return False
    lowered = cleaned.casefold()
    if lowered in _GENERIC_AUTHOR_LABELS or lowered.endswith(" authors"):
        return False
    if _NON_PERSON_AUTHOR_RE.search(cleaned):
        return False
    tokens = [tok for tok in cleaned.split() if tok]
    min_tokens = 1 if allow_single_token else 2
    if len(tokens) < min_tokens or len(tokens) > 6:
        return False
    return all(_PERSON_TOKEN_RE.match(tok) for tok in tokens)


def is_generic_author_placeholder(candidate: str) -> bool:
    """Return True for known generic/tool/publisher author placeholders while permitting synthetic structured names like 'Author 1'."""
    cleaned = " ".join(str(candidate or "").replace("\u00a0", " ").split()).strip(" ,;:-•*")
    if not cleaned:
        return True
    lowered = cleaned.casefold()
    if lowered in _GENERIC_AUTHOR_LABELS or lowered.endswith(" authors"):
        return True
    if any(tok in lowered for tok in ("unknown author", "pdf producer", "publisher", "https://", "http://", "@")):
        return True
    return False


def filter_verified_author_names(
    raw_candidates: Sequence[Any],
    *,
    allow_single_token: bool = False,
) -> list[str]:
    """Return deduplicated individual author names, dropping generic PDF metadata strings."""
    kept: list[str] = []
    seen: set[str] = set()
    for item in raw_candidates:
        raw_name = item.get("name") if isinstance(item, dict) else str(item or "")
        cleaned = " ".join(str(raw_name or "").replace("\u00a0", " ").split()).strip(" ,;:-")
        if not is_plausible_individual_author_name(cleaned, allow_single_token=allow_single_token):
            continue
        fold = cleaned.casefold()
        if fold not in seen:
            seen.add(fold)
            kept.append(cleaned[:120])
    return kept


def extract_authors_from_pdf_text(
    pages_or_first_page: Sequence[Any] | str,
    *,
    title_hint: str | None = None,
) -> list[str]:
    """Extract plausible individual author names from front-matter lines above Abstract/Introduction."""
    if isinstance(pages_or_first_page, str):
        first_text = pages_or_first_page
    elif pages_or_first_page:
        first_item = pages_or_first_page[0]
        first_text = str(first_item.get("text") if isinstance(first_item, dict) else first_item or "")
    else:
        return []

    title_norm = " ".join(str(title_hint or "").split()).casefold()
    front_lines: list[str] = []
    for raw_ln in first_text.splitlines()[:40]:
        ln = " ".join(raw_ln.split()).strip()
        if not ln:
            continue
        if _FRONTMATTER_STOP_RE.match(ln):
            break
        front_lines.append(ln)

    if not front_lines:
        return []

    # Skip leading title line(s) before looking for author lines.
    candidate_lines: list[str] = []
    for idx, ln in enumerate(front_lines):
        if idx == 0 and (not title_norm or ln.casefold() in title_norm or title_norm in ln.casefold()):
            continue
        if _NON_PERSON_AUTHOR_RE.search(ln) and "," not in ln and " and " not in ln.lower():
            continue
        candidate_lines.append(ln)

    parsed: list[str] = []
    for ln in candidate_lines[:10]:
        # Strip inline superscript footnote markers (e.g., "Alice Smith1*, Bob Jones2")
        stripped = re.sub(r"(?<=[A-Za-zÀ-ÖØ-öø-ÿ])[\d*†‡§]+(?=[,\s;&]|$)", "", ln)
        stripped = re.sub(r"\band\b|&", ",", stripped, flags=re.I)
        for part in re.split(r"[,;|\n]", stripped):
            part_clean = " ".join(part.split()).strip(" .,-*†‡§")
            if is_plausible_individual_author_name(part_clean):
                parsed.append(part_clean)
    return filter_verified_author_names(parsed)[:12]


def extract_abstract_from_pdf_pages(
    pages: Sequence[dict[str, Any] | str],
) -> tuple[str | None, dict[str, Any] | None]:
    """Identify an explicit Abstract section from early PDF pages with page/section provenance."""
    for idx, entry in enumerate(list(pages)[:3]):
        page_num = entry.get("page", idx + 1) if isinstance(entry, dict) else idx + 1
        raw_text = str(entry.get("text") if isinstance(entry, dict) else entry or "")
        if not raw_text.strip():
            continue
        lines = raw_text.splitlines()
        for line_idx, raw_ln in enumerate(lines):
            ln = " ".join(raw_ln.split()).strip()
            if not ln:
                continue
            match = _ABSTRACT_START_RE.match(ln)
            if not match:
                continue
            collected: list[str] = []
            inline_rest = ln[match.end():].strip(" :—–-")
            if inline_rest:
                collected.append(inline_rest)
            for follow in lines[line_idx + 1 : line_idx + 45]:
                clean_f = " ".join(follow.split()).strip()
                if not clean_f:
                    if collected and len(" ".join(collected)) >= 120:
                        break
                    continue
                if _POST_ABSTRACT_STOP_RE.match(clean_f) or (len(clean_f) < 60 and re.match(r"^(?:1\.?\s+|[IVX]+\.\s+)[A-Z]", clean_f)):
                    break
                collected.append(clean_f)
            joined = re.sub(r"-\s+", "", " ".join(collected))
            joined = " ".join(joined.split()).strip()
            if len(joined) >= 60 and len(joined.split()) >= 10:
                return joined[:6000], {
                    "page": page_num if isinstance(page_num, int) and not isinstance(page_num, bool) else idx + 1,
                    "section": "Abstract",
                    "source": "pdf_text",
                }
    return None, None


_GENERIC_PDF_TITLE_PATTERNS = re.compile(
    r"^(?:"
    r"untitled(?:\s+document)?|"
    r"microsoft\s+word.*|"
    r"powerpoint\s+presentation|"
    r"document\s*\d*|"
    r"paper\s*\d*|"
    r"manuscript\s*\d*|"
    r"preprint\s*\d*|"
    r"draft\s*\d*|"
    r"slides?\s*\d*|"
    r"presentation\s*\d*|"
    r"export\s*\d*|"
    r"scan(?:ned)?\s*(?:document)?\s*\d*|"
    r"pdf\s*(?:document)?\s*\d*|"
    r"full\s*text|"
    r"article|"
    r"research\s+paper|"
    r"template|"
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r")$",
    re.I,
)

_TITLE_STOP_LINE_RE = re.compile(
    r"^(?:"
    r"abstract\b|"
    r"a\s+b\s+s\s+t\s+r\s+a\s+c\s+t\b|"
    r"keywords?\b|"
    r"index\s+terms\b|"
    r"1[\.\)]\s*introduction\b|"
    r"i\.\s*introduction\b|"
    r"introduction\b"
    r")",
    re.I,
)

_TITLE_BOILERPLATE_LINE_RE = re.compile(
    r"(?:"
    r"\bdoi\s*:|"
    r"\barxiv\s*:|"
    r"https?://|"
    r"www\.|"
    r"@[a-z0-9.-]+\.[a-z]{2,}|"
    r"\bissn\b|\bisbn\b|"
    r"\bcopyright\b|©|\ball\s+rights\s+reserved\b|"
    r"\bproceedings\s+of\b|"
    r"^(?:international\s+)?journal\s+of\b|"
    r"^(?:ieee|acm)\s+transactions\b|"
    r"^transactions\s+on\b|"
    r"^conference\s+on\b|"
    r"\bpublished\s+(?:in|online|by)\b|"
    r"\baccepted\s+(?:for|by|manuscript)\b|"
    r"\bpreprint\s+(?:submitted|available)\b|"
    r"\bvol(?:ume)?\.\s*\d+|\bno\.\s*\d+|\bpp\.\s*\d+|"
    r"\buniversity\b|\bdepartment\s+of\b|\binstitute\s+of\b|\bschool\s+of\b|\blaboratory\b|"
    r"^\d{1,4}$|"
    r"^page\s+\d+\s*(?:of\s+\d+)?$"
    r")",
    re.I,
)

_PDF_FILE_EXT_RE = re.compile(r"\.(?:pdf|docx?|pptx?|tex|ps)$", re.I)


def _normalize_title_tokens(value: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", (value or "").casefold())
    return {tok for tok in cleaned.split() if len(tok) >= 3}


def is_suspicious_pdf_title(
    raw_title: str | None,
    *,
    from_page_one: bool = False,
) -> bool:
    """Return True when a PDF title candidate is invalid, generic, or author-like.

    Preserves legitimate uppercase academic titles such as ``DEEP LEARNING`` and
    (when verified on page 1) ``TRANSFORMERS``. Continues to reject concatenated
    author-name metadata such as ``SHUJUANZHANG``.
    """
    if not isinstance(raw_title, str):
        return True
    cleaned = re.sub(r"\s+", " ", raw_title).strip()
    if len(cleaned) < 4 or len(cleaned) > 260:
        return True
    if _PDF_FILE_EXT_RE.search(cleaned):
        return True
    if _GENERIC_PDF_TITLE_PATTERNS.match(cleaned):
        return True
    words = cleaned.split()
    if len(words) == 1:
        if "_" in cleaned or "-" in cleaned:
            return True
        if not from_page_one:
            # Unverified single-word PDF /Title metadata (e.g. "SHUJUANZHANG") is
            # suspicious unless confirmed against the actual first page.
            if cleaned.isupper() and len(cleaned) >= 6:
                return True
            if len(cleaned) >= 10:
                return True
    alpha_chars = sum(1 for ch in cleaned if ch.isalpha())
    if alpha_chars < 4 or (alpha_chars / max(len(cleaned), 1)) < 0.45:
        return True
    return False


def _looks_like_author_line(line: str) -> bool:
    text = line.strip()
    if not text:
        return True
    if "@" in text or re.search(r"\b(?:orcid|corresponding|email|e-mail)\b", text, re.I):
        return True
    if re.search(r"[\*\†\‡\§¶]|\d+$", text) and "," in text:
        return True
    if "," in text and len(text.split(",")) >= 2 and not re.search(r":", text):
        parts = [p.strip() for p in re.split(r"[,&]|\band\b", text) if p.strip()]
        if len(parts) >= 2 and all(1 <= len(p.split()) <= 4 and p[0].isupper() for p in parts[:3]):
            return True
    return False


def _first_page_entry(sample_pages: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """Return ONLY page 1. Never fall back to page 2 body text."""
    if not sample_pages:
        return None
    for page in sample_pages:
        if page.get("page") == 1:
            return page
    # If callers omitted the explicit page key, inspect only index 0.
    first = sample_pages[0]
    if "page" not in first:
        return first
    return None


def extract_title_from_pdf_pages(sample_pages: Sequence[dict[str, Any]]) -> str | None:
    """Conservatively extract the academic paper title from page 1 ONLY.

    If page 1 has no extractable text, returns ``None`` and never infers a title
    from page 2 body text.
    """
    first_page = _first_page_entry(sample_pages)
    if not first_page:
        return None
    raw_text = str(first_page.get("text") or "")
    if not raw_text.strip():
        return None

    candidate_lines: list[str] = []
    for raw_line in raw_text.splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            if candidate_lines:
                break
            continue
        if _TITLE_STOP_LINE_RE.match(line):
            break
        if _TITLE_BOILERPLATE_LINE_RE.search(line):
            if candidate_lines:
                break
            continue
        if _looks_like_author_line(line):
            if candidate_lines:
                break
            continue
        if len(line) < 4:
            continue
        candidate_lines.append(line)
        if len(candidate_lines) >= 4 or len(" ".join(candidate_lines)) >= 200:
            break

    if not candidate_lines:
        return None
    merged = re.sub(r"-\s+", "", " ".join(candidate_lines))
    merged = re.sub(r"\s+", " ", merged).strip(" .;,")[:220]
    words = merged.split()
    if len(words) < 1 or len(merged) < 4:
        return None
    # Single-word titles on page 1 must be substantial alphabetic academic words
    if len(words) == 1 and (not merged.isalpha() or len(merged) < 6):
        return None
    if is_suspicious_pdf_title(merged, from_page_one=True):
        return None
    return merged


def resolve_pdf_title_hint(
    raw_meta_title: str | None,
    sample_pages: Sequence[dict[str, Any]],
) -> str | None:
    """Validate PDF metadata /Title against page 1 only.

    - Preserves valid metadata titles when page 1 has no extractable title.
    - Preserves legitimate uppercase titles such as ``DEEP LEARNING`` and
      (when confirmed on page 1) ``TRANSFORMERS``.
    - Rejects concatenated author-name metadata such as ``SHUJUANZHANG``.
    - Never infers a title from page 2 body text.
    """
    meta_clean = (
        re.sub(r"\s+", " ", raw_meta_title).strip()[:220]
        if isinstance(raw_meta_title, str) and raw_meta_title.strip()
        else None
    )
    page_title = extract_title_from_pdf_pages(sample_pages)

    if meta_clean:
        # If page 1 explicitly confirms a suspicious-looking single-word uppercase title
        # (such as "TRANSFORMERS"), accept it.
        if page_title and meta_clean.casefold() == page_title.casefold():
            return page_title
        if not is_suspicious_pdf_title(meta_clean, from_page_one=False):
            if not page_title:
                return meta_clean
            meta_tokens = _normalize_title_tokens(meta_clean)
            page_tokens = _normalize_title_tokens(page_title)
            if not meta_tokens or not page_tokens:
                return page_title
            overlap = len(meta_tokens & page_tokens) / max(min(len(meta_tokens), len(page_tokens)), 1)
            if overlap >= 0.45:
                return meta_clean
            return page_title

    return page_title


def suggest_paper_title_repair(
    stored_title: str | None,
    sample_pages: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Read-only repair recommendation for an existing paper record with a suspicious title."""
    current = re.sub(r"\s+", " ", str(stored_title or "")).strip()
    page_title = extract_title_from_pdf_pages(sample_pages)
    if not page_title:
        return {
            "should_repair": False,
            "current_title": current or None,
            "suggested_title": None,
            "reason": "no_verified_page_title",
        }
    if not current or is_suspicious_pdf_title(current, from_page_one=False):
        if current and current.casefold() == page_title.casefold():
            return {
                "should_repair": False,
                "current_title": current,
                "suggested_title": None,
                "reason": "stored_title_confirmed_on_page_one",
            }
        return {
            "should_repair": True,
            "current_title": current or None,
            "suggested_title": page_title,
            "reason": "stored_title_suspicious_or_missing",
        }
    cur_tokens = _normalize_title_tokens(current)
    page_tokens = _normalize_title_tokens(page_title)
    if cur_tokens and page_tokens:
        overlap = len(cur_tokens & page_tokens) / max(min(len(cur_tokens), len(page_tokens)), 1)
        if overlap < 0.35 and len(page_tokens) >= 2:
            return {
                "should_repair": True,
                "current_title": current,
                "suggested_title": page_title,
                "reason": "stored_title_contradicts_first_page",
            }
    return {
        "should_repair": False,
        "current_title": current,
        "suggested_title": None,
        "reason": "stored_title_looks_valid",
    }

def _inspect_pdf_file_details(
    temp_path: Path,
) -> tuple[int, str | None, tuple[str, ...], str, str | None, dict[str, Any] | None]:
    """Validate PDF signature, pypdf structure, non-encrypted state, and extract verified front matter."""
    try:
        with temp_path.open("rb") as fh:
            header = fh.read(5)
        if header != b"%PDF-":
            raise PrivateAssetValidationError(
                "Uploaded file does not have a valid %PDF- signature.",
                status_code=400,
            )

        from pypdf import PdfReader

        reader = PdfReader(str(temp_path), strict=True)
        if getattr(reader, "is_encrypted", False):
            raise PrivateAssetValidationError(
                "Encrypted or password-protected PDFs are not supported.",
                status_code=422,
            )
        page_count = len(reader.pages)
        if page_count < 1:
            raise PrivateAssetValidationError(
                "PDF contains zero readable pages.",
                status_code=422,
            )
        if page_count > MAX_PRIVATE_PDF_PAGES:
            raise PrivateAssetValidationError(
                f"PDF exceeds the configured maximum of {MAX_PRIVATE_PDF_PAGES} pages.",
                status_code=413,
            )

        sample_pages: list[dict[str, Any]] = []
        sample_chunks: list[str] = []
        for idx, page in enumerate(reader.pages[:5], start=1):
            extracted = (page.extract_text() or "").strip()
            if extracted:
                sample_chunks.append(extracted)
                sample_pages.append({"page": idx, "text": extracted})

        preview_text = re.sub(r"\s+", " ", " ".join(sample_chunks)).strip()[:1200]

        meta = getattr(reader, "metadata", None) or {}
        raw_title = meta.get("/Title") if hasattr(meta, "get") else None
        raw_author = meta.get("/Author") if hasattr(meta, "get") else None
        title_hint = resolve_pdf_title_hint(
            str(raw_title) if isinstance(raw_title, str) else None,
            sample_pages,
        )
        raw_meta_authors: list[str] = []
        if isinstance(raw_author, str) and raw_author.strip():
            raw_meta_authors = [
                part.strip()[:120]
                for part in re.split(r"[,;]", raw_author)
                if part.strip()
            ][:12]
        verified_authors = filter_verified_author_names(raw_meta_authors)
        if not verified_authors and sample_pages:
            verified_authors = extract_authors_from_pdf_text(sample_pages, title_hint=title_hint)

        abstract_hint, abstract_prov = extract_abstract_from_pdf_pages(sample_pages)
        return page_count, title_hint, tuple(verified_authors), preview_text, abstract_hint, abstract_prov
    except PrivateAssetValidationError:
        raise
    except Exception as exc:
        raise PrivateAssetValidationError(
            "Malformed or unreadable PDF document; text extraction could not verify this file.",
            status_code=422,
        ) from exc


def _inspect_pdf_file(temp_path: Path) -> tuple[int, str | None, tuple[str, ...], str]:
    """Validate PDF signature, pypdf structure, non-encrypted state, and extract sample metadata."""
    page_count, title_hint, authors_hint, preview_text, _abs, _prov = _inspect_pdf_file_details(temp_path)
    return page_count, title_hint, authors_hint, preview_text


async def stage_and_validate_pdf_upload(upload_file: UploadFile) -> StagedPdfUpload:
    """Stream multipart UploadFile into a bounded temporary file and validate PDF contents."""
    safe_name = sanitize_pdf_filename(getattr(upload_file, "filename", None))
    mime = validate_declared_pdf_mime(getattr(upload_file, "content_type", None))

    temp_path: Path | None = None
    hasher = hashlib.sha256()
    total_bytes = 0
    try:
        fd, raw_path = tempfile.mkstemp(prefix="rg-private-upload-", suffix=".pdf")
        os.close(fd)
        temp_path = Path(raw_path)

        with temp_path.open("wb") as output:
            while True:
                chunk = await upload_file.read(_STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_PRIVATE_PDF_BYTES:
                    raise PrivateAssetValidationError(
                        f"Uploaded PDF exceeds the {MAX_PRIVATE_PDF_BYTES // (1024 * 1024)} MB maximum size limit.",
                        status_code=413,
                    )
                hasher.update(chunk)
                output.write(chunk)

        if total_bytes == 0:
            raise PrivateAssetValidationError("Uploaded PDF file is empty.", status_code=400)

        page_count, title_hint, authors_hint, preview_text, abstract_hint, abstract_prov = _inspect_pdf_file_details(temp_path)
        return StagedPdfUpload(
            temp_path=temp_path,
            file_name=safe_name,
            content_type=mime,
            byte_size=total_bytes,
            checksum_sha256=hasher.hexdigest(),
            page_count=page_count,
            title_hint=title_hint,
            authors_hint=authors_hint,
            preview_text=preview_text,
            abstract_hint=abstract_hint,
            abstract_provenance=abstract_prov,
        )
    except Exception:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise


def _storage_object_url(project_url: str, bucket: str, object_path: str, *, mode: str = "object") -> str:
    encoded_path = quote(object_path.lstrip("/"), safe="/")
    encoded_bucket = quote(bucket, safe="")
    if mode == "sign":
        return f"{project_url}/storage/v1/object/sign/{encoded_bucket}/{encoded_path}"
    if mode == "authenticated":
        return f"{project_url}/storage/v1/object/authenticated/{encoded_bucket}/{encoded_path}"
    return f"{project_url}/storage/v1/object/{encoded_bucket}/{encoded_path}"


def upload_private_pdf_object(
    caller: AuthenticatedCaller,
    *,
    bucket: str,
    object_path: str,
    file_path: Path,
    content_type: str = "application/pdf",
) -> None:
    """Upload a validated temporary PDF file to private Supabase Storage using caller JWT."""
    caller_uuid, token = _validate_caller(caller)
    if bucket != PRIVATE_STORAGE_BUCKET:
        raise PrivateAssetValidationError("Unsupported private storage bucket.", status_code=400)
    safe_path = validate_private_storage_path(caller_uuid, None, object_path)
    project_url, publishable_key = _supabase_rpc_config()
    url = _storage_object_url(project_url, bucket, safe_path, mode="object")
    headers = {
        "apikey": publishable_key,
        "Authorization": f"Bearer {token}",
        "Content-Type": content_type,
        "x-upsert": "false",
    }
    try:
        with file_path.open("rb") as fh:
            response = requests.post(url, data=fh, headers=headers, timeout=(10, 60))
    except requests.RequestException as exc:
        raise PrivateAssetStorageError(
            "Private document storage service is temporarily unreachable.",
            status_code=503,
        ) from exc

    if response.status_code in (401, 403):
        raise IdentityAuthenticationError("Storage upload rejected by authentication or RLS policy.")
    if response.status_code == 409:
        raise PrivateAssetStorageError("A storage object already exists at the generated path.", status_code=409)
    if response.status_code >= 400:
        raise PrivateAssetStorageError(
            f"Private PDF storage upload failed (status {response.status_code}).",
            status_code=502,
        )


def delete_private_pdf_object(
    caller: AuthenticatedCaller,
    *,
    bucket: str,
    object_path: str,
) -> None:
    """Delete an owner-scoped object from private Supabase Storage using caller JWT."""
    caller_uuid, token = _validate_caller(caller)
    if bucket != PRIVATE_STORAGE_BUCKET:
        raise PrivateAssetValidationError("Unsupported private storage bucket.", status_code=400)
    safe_path = validate_private_storage_path(caller_uuid, None, object_path)
    project_url, publishable_key = _supabase_rpc_config()
    url = _storage_object_url(project_url, bucket, safe_path, mode="object")
    headers = {
        "apikey": publishable_key,
        "Authorization": f"Bearer {token}",
    }
    try:
        response = requests.delete(url, headers=headers, timeout=(5, 20))
    except requests.RequestException as exc:
        raise PrivateAssetStorageError("Could not reach private document storage.", status_code=503) from exc

    if response.status_code in (401, 403):
        raise IdentityAuthenticationError("Storage deletion rejected by authentication or RLS policy.")
    if response.status_code >= 400 and response.status_code != 404:
        raise PrivateAssetStorageError(
            f"Private PDF storage deletion failed (status {response.status_code}).",
            status_code=502,
        )


def create_private_pdf_signed_url(
    caller: AuthenticatedCaller,
    *,
    bucket: str,
    object_path: str,
    expires_in: int = 120,
) -> str:
    """Request a short-lived signed URL for an owner-authorized Storage object. Never persist or log."""
    caller_uuid, token = _validate_caller(caller)
    if bucket != PRIVATE_STORAGE_BUCKET:
        raise PrivateAssetValidationError("Unsupported private storage bucket.", status_code=400)
    safe_path = validate_private_storage_path(caller_uuid, None, object_path)
    bounded_ttl = max(30, min(600, int(expires_in)))
    project_url, publishable_key = _supabase_rpc_config()
    url = _storage_object_url(project_url, bucket, safe_path, mode="sign")
    headers = {
        "apikey": publishable_key,
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    try:
        response = requests.post(
            url,
            json={"expiresIn": bounded_ttl},
            headers=headers,
            timeout=(5, 15),
        )
    except requests.RequestException as exc:
        raise PrivateAssetStorageError("Could not reach private document storage.", status_code=503) from exc

    if response.status_code in (401, 403):
        raise IdentityAuthenticationError("Signed URL issuance rejected by authentication or RLS policy.")
    if response.status_code == 404:
        raise PrivateAssetNotFoundError("Private PDF object not found in storage.")
    if response.status_code >= 400:
        raise PrivateAssetStorageError("Failed to generate short-lived PDF access URL.", status_code=502)

    try:
        body = response.json()
    except ValueError as exc:
        raise PrivateAssetStorageError("Malformed signed URL response from storage.", status_code=502) from exc

    signed_rel = body.get("signedURL") or body.get("signedUrl") if isinstance(body, dict) else None
    if not isinstance(signed_rel, str) or not signed_rel.strip():
        raise PrivateAssetStorageError("Storage did not return a short-lived access path.", status_code=502)
    trimmed = signed_rel.strip()
    if trimmed.startswith("https://") or trimmed.startswith("http://"):
        return trimmed
    if trimmed.startswith("/"):
        return f"{project_url}/storage/v1{trimmed}" if not trimmed.startswith("/storage/v1") else f"{project_url}{trimmed}"
    return f"{project_url}/storage/v1/{trimmed}"


def download_private_pdf_to_temp(
    caller: AuthenticatedCaller,
    *,
    bucket: str,
    object_path: str,
) -> Path:
    """Download an owner-authorized PDF from private Storage to a bounded temporary file."""
    caller_uuid, token = _validate_caller(caller)
    if bucket != PRIVATE_STORAGE_BUCKET:
        raise PrivateAssetValidationError("Unsupported private storage bucket.", status_code=400)
    safe_path = validate_private_storage_path(caller_uuid, None, object_path)
    project_url, publishable_key = _supabase_rpc_config()
    url = _storage_object_url(project_url, bucket, safe_path, mode="authenticated")
    headers = {
        "apikey": publishable_key,
        "Authorization": f"Bearer {token}",
    }
    destination: Path | None = None
    try:
        with requests.get(url, headers=headers, stream=True, timeout=(10, 45)) as response:
            if response.status_code in (401, 403):
                raise IdentityAuthenticationError("Private PDF download rejected by authentication or RLS policy.")
            if response.status_code == 404:
                raise PrivateAssetNotFoundError("Private PDF object not found in storage.")
            if response.status_code >= 400:
                raise PrivateAssetStorageError(
                    f"Private PDF retrieval failed (status {response.status_code}).",
                    status_code=502,
                )

            fd, raw_path = tempfile.mkstemp(prefix="rg-private-read-", suffix=".pdf")
            os.close(fd)
            destination = Path(raw_path)
            size = 0
            with destination.open("wb") as output:
                for block in response.iter_content(_STREAM_CHUNK_BYTES):
                    if not block:
                        continue
                    size += len(block)
                    if size > MAX_PRIVATE_PDF_BYTES:
                        raise PrivateAssetValidationError(
                            "Stored PDF exceeds the maximum allowed byte size.",
                            status_code=413,
                        )
                    output.write(block)
        if size == 0:
            raise PrivateAssetStorageError("Retrieved private PDF object is empty.", status_code=502)
        with destination.open("rb") as check:
            if check.read(5) != b"%PDF-":
                raise PrivateAssetStorageError("Retrieved storage object is not a valid PDF.", status_code=502)
        return destination
    except Exception:
        if destination is not None:
            destination.unlink(missing_ok=True)
        raise


def _parse_paper_asset_row(
    row: dict[str, Any],
    *,
    caller_uuid: str,
    expected_paper_uuid: str | None = None,
) -> PaperAssetRecord | None:
    try:
        asset_id = normalize_uuid(str(row.get("id") or ""))
        owner_id = normalize_uuid(str(row.get("owner_id") or ""))
        paper_id = normalize_uuid(str(row.get("paper_id") or ""))
    except InvalidIdentifierError as exc:
        raise PaperIdentityError("Supabase paper_assets query returned an invalid UUID.") from exc

    if owner_id != caller_uuid:
        return None
    if expected_paper_uuid is not None and paper_id != expected_paper_uuid:
        return None

    raw_status = str(row.get("processing_status") or "uploaded").strip().lower()
    processing_status = raw_status if raw_status in _ALLOWED_PROCESSING_STATUSES else "uploaded"
    raw_bucket = str(row.get("storage_bucket") or PRIVATE_STORAGE_BUCKET).strip()
    raw_path = str(row.get("storage_path") or "").strip()
    raw_file = str(row.get("file_name") or "document.pdf").strip()
    raw_checksum = str(row.get("checksum_sha256") or "").strip().lower()
    raw_size = row.get("byte_size")
    byte_size = int(raw_size) if isinstance(raw_size, int) and not isinstance(raw_size, bool) and raw_size > 0 else 0
    raw_ver = row.get("version_number")
    version_number = int(raw_ver) if isinstance(raw_ver, int) and not isinstance(raw_ver, bool) and raw_ver > 0 else 1

    return PaperAssetRecord(
        asset_id=uuid.UUID(asset_id),
        owner_id=uuid.UUID(owner_id),
        paper_id=uuid.UUID(paper_id),
        asset_kind=str(row.get("asset_kind") or "original_pdf"),
        storage_bucket=raw_bucket,
        storage_path=raw_path,
        file_name=raw_file,
        content_type=str(row.get("content_type") or "application/pdf"),
        byte_size=byte_size,
        checksum_sha256=raw_checksum,
        version_number=version_number,
        processing_status=processing_status,
        published_generation_id=row.get("published_generation_id") if isinstance(row.get("published_generation_id"), str) else None,
        error_message=row.get("error_message") if isinstance(row.get("error_message"), str) else None,
        created_at=row.get("created_at") if isinstance(row.get("created_at"), str) else None,
        updated_at=row.get("updated_at") if isinstance(row.get("updated_at"), str) else None,
    )


def list_paper_assets(
    caller: AuthenticatedCaller,
    paper_id: uuid.UUID | str,
) -> list[PaperAssetRecord]:
    caller_uuid, token = _validate_caller(caller)
    try:
        paper_uuid = normalize_uuid(str(paper_id))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError("paper_id must be a valid canonical UUID.") from exc

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "GET",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="paper_assets",
        params={
            "select": _PAPER_ASSETS_SELECT_COLUMNS,
            "owner_id": f"eq.{caller_uuid}",
            "paper_id": f"eq.{paper_uuid}",
            "order": "version_number.desc,created_at.desc",
        },
    )
    results: list[PaperAssetRecord] = []
    for row in rows:
        parsed = _parse_paper_asset_row(row, caller_uuid=caller_uuid, expected_paper_uuid=paper_uuid)
        if parsed is not None:
            results.append(parsed)
    return results


def get_latest_paper_asset(
    caller: AuthenticatedCaller,
    paper_id: uuid.UUID | str,
) -> PaperAssetRecord | None:
    assets = list_paper_assets(caller, paper_id)
    return assets[0] if assets else None


def get_paper_asset_by_id(
    caller: AuthenticatedCaller,
    paper_id: uuid.UUID | str,
    asset_id: uuid.UUID | str,
) -> PaperAssetRecord | None:
    caller_uuid, token = _validate_caller(caller)
    try:
        paper_uuid = normalize_uuid(str(paper_id))
        asset_uuid = normalize_uuid(str(asset_id))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError("paper_id and asset_id must be valid canonical UUIDs.") from exc

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "GET",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="paper_assets",
        params={
            "select": _PAPER_ASSETS_SELECT_COLUMNS,
            "id": f"eq.{asset_uuid}",
            "owner_id": f"eq.{caller_uuid}",
            "paper_id": f"eq.{paper_uuid}",
            "limit": "1",
        },
    )
    if not rows:
        return None
    return _parse_paper_asset_row(rows[0], caller_uuid=caller_uuid, expected_paper_uuid=paper_uuid)


def find_matching_asset_by_checksum(
    caller: AuthenticatedCaller,
    paper_id: uuid.UUID | str,
    checksum_sha256: str,
) -> PaperAssetRecord | None:
    caller_uuid, token = _validate_caller(caller)
    try:
        paper_uuid = normalize_uuid(str(paper_id))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError("paper_id must be a valid canonical UUID.") from exc

    clean_checksum = checksum_sha256.strip().lower()
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "GET",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="paper_assets",
        params={
            "select": _PAPER_ASSETS_SELECT_COLUMNS,
            "owner_id": f"eq.{caller_uuid}",
            "paper_id": f"eq.{paper_uuid}",
            "checksum_sha256": f"eq.{clean_checksum}",
            "order": "version_number.desc",
            "limit": "1",
        },
    )
    if not rows:
        return None
    return _parse_paper_asset_row(rows[0], caller_uuid=caller_uuid, expected_paper_uuid=paper_uuid)


def create_paper_asset_record(
    caller: AuthenticatedCaller,
    *,
    paper_id: uuid.UUID | str,
    storage_path: str,
    file_name: str,
    byte_size: int,
    checksum_sha256: str,
    content_type: str = "application/pdf",
    version_number: int = 1,
    asset_kind: str = "original_pdf",
    processing_status: str = "uploaded",
) -> PaperAssetRecord:
    caller_uuid, token = _validate_caller(caller)
    try:
        paper_uuid = normalize_uuid(str(paper_id))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError("paper_id must be a valid canonical UUID.") from exc

    safe_path = validate_private_storage_path(caller_uuid, paper_uuid, storage_path)
    safe_name = sanitize_pdf_filename(file_name)
    cleaned_status = processing_status.strip().lower()
    if cleaned_status not in _ALLOWED_PROCESSING_STATUSES:
        cleaned_status = "uploaded"

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "POST",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="paper_assets",
        json_body={
            "owner_id": caller_uuid,
            "paper_id": paper_uuid,
            "asset_kind": asset_kind,
            "storage_bucket": PRIVATE_STORAGE_BUCKET,
            "storage_path": safe_path,
            "file_name": safe_name,
            "content_type": content_type,
            "byte_size": int(byte_size),
            "checksum_sha256": checksum_sha256.strip().lower(),
            "version_number": int(version_number),
            "processing_status": cleaned_status,
        },
        prefer="return=representation",
    )
    if not rows:
        raise PaperIdentityError("Supabase failed to store paper asset metadata.")
    parsed = _parse_paper_asset_row(rows[0], caller_uuid=caller_uuid, expected_paper_uuid=paper_uuid)
    if parsed is None:
        raise PaperIdentityError("Supabase returned an unauthorized paper asset record.")
    return parsed


def update_paper_asset_status(
    caller: AuthenticatedCaller,
    asset_id: uuid.UUID | str,
    *,
    processing_status: str,
    published_generation_id: str | None = None,
    error_message: str | None = None,
    clear_error: bool = False,
) -> PaperAssetRecord | None:
    caller_uuid, token = _validate_caller(caller)
    try:
        asset_uuid = normalize_uuid(str(asset_id))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError("asset_id must be a valid canonical UUID.") from exc

    cleaned_status = processing_status.strip().lower()
    if cleaned_status not in _ALLOWED_PROCESSING_STATUSES:
        raise IdentityValidationError("Invalid paper asset processing_status.")

    patch: dict[str, Any] = {"processing_status": cleaned_status}
    if published_generation_id is not None:
        patch["published_generation_id"] = published_generation_id.strip() or None
    if clear_error:
        patch["error_message"] = None
    elif error_message is not None:
        patch["error_message"] = error_message.strip()[:1000]

    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "PATCH",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="paper_assets",
        params={"id": f"eq.{asset_uuid}", "owner_id": f"eq.{caller_uuid}"},
        json_body=patch,
        prefer="return=representation",
    )
    if not rows:
        return None
    return _parse_paper_asset_row(rows[0], caller_uuid=caller_uuid)


def delete_paper_asset_record(
    caller: AuthenticatedCaller,
    paper_id: uuid.UUID | str,
    asset_id: uuid.UUID | str,
) -> PaperAssetRecord:
    """Verify asset ownership, delete private Storage object, and remove paper_assets row."""
    caller_uuid, token = _validate_caller(caller)
    existing = get_paper_asset_by_id(caller, paper_id, asset_id)
    if existing is None:
        raise PrivateAssetNotFoundError("Paper asset not found.")

    delete_private_pdf_object(
        caller,
        bucket=existing.storage_bucket,
        object_path=existing.storage_path,
    )
    project_url, publishable_key = _supabase_rpc_config()
    rows = _postgrest_request(
        "DELETE",
        project_url=project_url,
        publishable_key=publishable_key,
        access_token=token,
        resource="paper_assets",
        params={
            "id": f"eq.{existing.asset_id}",
            "owner_id": f"eq.{caller_uuid}",
            "paper_id": f"eq.{existing.paper_id}",
        },
        prefer="return=representation",
    )
    if len(rows) != 1 or str(rows[0].get("id")) != str(existing.asset_id):
        raise PrivateAssetNotFoundError("Private PDF asset deletion could not be confirmed.")
    return existing


def mark_paper_as_private_upload(
    caller: AuthenticatedCaller,
    paper_id: uuid.UUID | str,
    *,
    title: str | None = None,
    authors: list[str] | None = None,
    publication_year: int | None = None,
    venue: str | None = None,
    abstract: str | None = None,
    doi: str | None = None,
    metadata_status: str | None = None,
    metadata_source: str | None = None,
    metadata_provenance: dict[str, Any] | None = None,
    preserve_existing_valid: bool = True,
    existing_paper: StoredPaperRecord | None = None,
) -> StoredPaperRecord:
    """Ensure owned paper row uses access_type='private_upload' and open_access=False even if DOI matched.

    When ``preserve_existing_valid`` is True, never overwrite a valid existing
    canonical title with a suspicious PDF metadata value, and never clear an
    existing valid publication year or venue.
    """
    caller_uuid, token = _validate_caller(caller)
    try:
        paper_uuid = normalize_uuid(str(paper_id))
    except InvalidIdentifierError as exc:
        raise IdentityValidationError("paper_id must be a valid canonical UUID.") from exc

    merged_meta = dict(existing_paper.metadata) if existing_paper and isinstance(existing_paper.metadata, dict) else {}
    existing_authors = merged_meta.get("authors") if isinstance(merged_meta.get("authors"), list) else []
    existing_status = merged_meta.get("metadata_status") if isinstance(merged_meta.get("metadata_status"), str) else None
    existing_title = existing_paper.title.strip() if existing_paper and isinstance(existing_paper.title, str) else ""
    existing_title_valid = bool(existing_title and not is_suspicious_pdf_title(existing_title, from_page_one=False))

    if authors:
        should_set_authors = (
            not preserve_existing_valid
            or metadata_status == "verified"
            or not existing_authors
            or existing_status != "verified"
        )
        if should_set_authors:
            merged_meta["authors"] = [{"name": a, "id": None} for a in authors if a.strip()]
    if doi:
        merged_meta["doi"] = doi
    if metadata_status:
        merged_meta["metadata_status"] = metadata_status
    if metadata_source:
        merged_meta["metadata_source"] = metadata_source
    if isinstance(metadata_provenance, dict):
        merged_meta["metadata_provenance"] = dict(metadata_provenance)
    merged_meta["private_upload"] = True

    patch: dict[str, Any] = {
        "access_type": "private_upload",
        "open_access": False,
        "pdf_url": None,
        "metadata": merged_meta,
    }
    if title and title.strip():
        clean_title = title.strip()[:2000]
        incoming_suspicious = is_suspicious_pdf_title(clean_title, from_page_one=False)
        if not preserve_existing_valid:
            patch["title"] = clean_title
        elif metadata_status == "verified" and not incoming_suspicious:
            patch["title"] = clean_title
        elif not existing_title_valid:
            patch["title"] = clean_title
        elif existing_status != "verified" and not incoming_suspicious:
            patch["title"] = clean_title
    if publication_year is not None and 1000 <= int(publication_year) <= 3000:
        existing_year = existing_paper.publication_year if existing_paper else None
        if not preserve_existing_valid or metadata_status == "verified" or existing_year is None:
            patch["publication_year"] = int(publication_year)
    if venue and venue.strip():
        existing_venue = existing_paper.venue if existing_paper else None
        if not preserve_existing_valid or metadata_status == "verified" or not (existing_venue or "").strip():
            patch["venue"] = venue.strip()[:400]
    if abstract and abstract.strip():
        existing_abstract = existing_paper.abstract if existing_paper else None
        if not preserve_existing_valid or not (existing_abstract or "").strip():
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
        raise PrivateAssetNotFoundError("Owned paper record not found.")
    parsed = _parse_stored_paper_row(rows[0], caller_uuid=caller_uuid, expected_paper_uuid=paper_uuid)
    if parsed is None:
        raise PrivateAssetNotFoundError("Owned paper record not found.")
    return parsed
