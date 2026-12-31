"""Reliable, SSRF-hardened Open-Access PDF retrieval with intelligent fallback.

Resolves legitimate direct PDF candidates across existing academic metadata
integrations (OpenAlex primary/best/alternate locations and official arXiv PDF
endpoints), distinguishes direct PDFs from landing pages, validates every
downloaded file (%PDF- signature, content type, size, completeness), retries
only transient failures with bounded exponential backoff + jitter, guards
against duplicate concurrent downloads per (owner, paper), and emits structured
diagnostics without ever logging tokens, signed URLs, or credentials.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import ipaddress
import logging
import math
import os
import random
import re
import socket
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Literal
from urllib.parse import urljoin, urlparse, urlunparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPSConnection as _Urllib3HTTPSConnection
from urllib3.connectionpool import HTTPSConnectionPool as _Urllib3HTTPSConnectionPool
from urllib3.util import connection as _urllib3_conn_util

LOGGER = logging.getLogger("researchgraph.pdf_retrieval")

SourceKind = Literal[
    "direct_pdf",
    "repository_landing_page",
    "publisher_article_page",
    "metadata_only",
]

RetrievalErrorCode = Literal[
    "SOURCE_NOT_FOUND",
    "ACCESS_DENIED",
    "RATE_LIMITED",
    "SOURCE_TIMEOUT",
    "NETWORK_ERROR",
    "INVALID_PDF_RESPONSE",
    "FILE_TOO_LARGE",
    "NO_ALTERNATE_SOURCE",
    "DOWNLOAD_CANCELLED",
    "SECURITY_REJECTED",
]

DEFAULT_CONNECT_TIMEOUT_SECONDS = 8.0
DEFAULT_READ_TIMEOUT_SECONDS = 35.0
DEFAULT_TOTAL_TIMEOUT_SECONDS = 90.0
DEFAULT_MAX_REDIRECTS = 5
DEFAULT_MAX_CANDIDATES = 6
DEFAULT_MAX_RETRIES_PER_SOURCE = 2
DEFAULT_BACKOFF_BASE_SECONDS = 0.5
DEFAULT_BACKOFF_MAX_SECONDS = 4.0
DEFAULT_MAX_PDF_BYTES = 50 * 1024 * 1024
DEFAULT_USER_AGENT = "ResearchGraphAI/1.0 (https://researchgraph-ai.vercel.app; mailto:support@researchgraph.ai)"

_RETRYABLE_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})
_ACCEPTED_PDF_CONTENT_TYPES = frozenset({"application/pdf", "application/x-pdf"})
_AMBIGUOUS_BINARY_TYPES = frozenset({"application/octet-stream", "binary/octet-stream", "unknown"})
_REJECTED_PAGE_TYPES = frozenset({"text/html", "application/xhtml+xml", "application/json", "text/xml", "application/xml"})
_LANDING_PAGE_HOSTS = frozenset({"doi.org", "dx.doi.org", "openalex.org", "api.openalex.org"})
_NAT64_WELL_KNOWN_PREFIX = ipaddress.IPv6Network("64:ff9b::/96")
_ARXIV_ID_PATTERN = re.compile(r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[a-z-]+)?/\d{7})(?:v\d+)?$", re.IGNORECASE)
_ARXIV_DOI_PATTERN = re.compile(r"^10\.48550/arxiv\.(.+)$", re.IGNORECASE)


@dataclass(frozen=True)
class PdfSourceCandidate:
    url: str
    provider: str
    source_kind: SourceKind
    priority: int
    label: str = ""

    def to_public_dict(self) -> dict[str, Any]:
        parsed = urlparse(self.url)
        return {
            "url": self.url,
            "provider": self.provider,
            "host": (parsed.hostname or "").lower(),
            "source_kind": self.source_kind,
            "label": self.label or self.provider,
        }


@dataclass(frozen=True)
class RetrievalAttempt:
    provider: str
    host: str
    source_kind: SourceKind
    attempt_number: int
    http_status: int | None
    error_code: RetrievalErrorCode | None
    duration_ms: int
    recovered: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "host": self.host,
            "source_kind": self.source_kind,
            "attempt_number": self.attempt_number,
            "http_status": self.http_status,
            "error_code": self.error_code,
            "duration_ms": self.duration_ms,
            "recovered": self.recovered,
        }


@dataclass
class PdfRetrievalResult:
    ok: bool
    path: Path | None = None
    retrieval_status: str = "failed"
    recovered_from_alternate: bool = False
    winning_url: str | None = None
    winning_provider: str | None = None
    winning_source_kind: SourceKind | None = None
    failure_code: RetrievalErrorCode | None = None
    user_message: str = ""
    attempts: list[RetrievalAttempt] = field(default_factory=list)
    pdf_candidates: list[PdfSourceCandidate] = field(default_factory=list)
    source_article_url: str | None = None
    repository_urls: list[str] = field(default_factory=list)

    def to_diagnostics(self) -> dict[str, Any]:
        return {
            "retrieval_status": self.retrieval_status,
            "retrieval_error_code": self.failure_code,
            "retrieval_message": self.user_message,
            "recovered_from_alternate": self.recovered_from_alternate,
            "winning_provider": self.winning_provider,
            "winning_source_kind": self.winning_source_kind,
            "attempt_count": len(self.attempts),
            "attempts": [a.to_dict() for a in self.attempts],
            "source_article_url": self.source_article_url,
            "repository_urls": list(self.repository_urls),
            "pdf_candidates": [c.to_public_dict() for c in self.pdf_candidates],
        }


class PdfRetrievalError(Exception):
    """Structured error raised for a single PDF download failure."""

    def __init__(
        self,
        message: str,
        *,
        code: RetrievalErrorCode,
        http_status: int | None = None,
        retryable: bool = False,
        retry_after: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status
        self.retryable = retryable
        self.retry_after = retry_after


def _sanitize_content_type(raw_header: str | None) -> str:
    if not isinstance(raw_header, str) or not raw_header.strip():
        return "unknown"
    return raw_header.split(";", 1)[0].strip().lower()[:80] or "unknown"


def _canonical_url(raw_url: Any) -> str | None:
    if not isinstance(raw_url, str):
        return None
    cleaned = raw_url.strip()
    if not cleaned:
        return None
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username or parsed.password:
        return None
    host = parsed.hostname.lower().rstrip(".")
    return urlunparse(("https", host if parsed.port in (None, 443) else f"{host}:{parsed.port}", parsed.path, parsed.params, parsed.query, ""))


def _safe_host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "unknown").lower().rstrip(".")
    except ValueError:
        return "unknown"


def _parse_retry_after(header_value: str | None) -> float | None:
    if not isinstance(header_value, str) or not header_value.strip():
        return None
    raw = header_value.strip()
    try:
        delay = float(raw)
        if math.isfinite(delay):
            return max(0.0, min(delay, DEFAULT_BACKOFF_MAX_SECONDS))
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        return max(0.0, min(delta, DEFAULT_BACKOFF_MAX_SECONDS))
    except (TypeError, ValueError, OverflowError):
        return None


def _compute_backoff_seconds(attempt: int, retry_after: str | None = None, jitter_fn: Callable[[], float] = random.random) -> float:
    parsed = _parse_retry_after(retry_after)
    if parsed is not None:
        return parsed
    base = min(DEFAULT_BACKOFF_MAX_SECONDS, DEFAULT_BACKOFF_BASE_SECONDS * (2 ** max(attempt, 0)))
    jitter = base * 0.25 * max(0.0, min(1.0, jitter_fn()))
    return min(DEFAULT_BACKOFF_MAX_SECONDS, base + jitter)


class _PinnedPublicHTTPSConnection(_Urllib3HTTPSConnection):
    """HTTPS connection pinned to a pre-validated public IP while keeping full TLS cert & SNI validation."""

    def __init__(self, *args: Any, pinned_ip: str | None = None, **kwargs: Any) -> None:
        self._pinned_ip = pinned_ip
        super().__init__(*args, **kwargs)

    def _new_conn(self) -> socket.socket:
        target_host = self._pinned_ip or self.host
        extra_kw: dict[str, Any] = {}
        if self.source_address:
            extra_kw["source_address"] = self.source_address
        if self.socket_options:
            extra_kw["socket_options"] = self.socket_options
        try:
            return _urllib3_conn_util.create_connection(
                (target_host, self.port),
                self.timeout,
                **extra_kw,
            )
        except OSError as exc:
            raise exc


class _PinnedPublicHTTPSConnectionPool(_Urllib3HTTPSConnectionPool):
    ConnectionCls = _PinnedPublicHTTPSConnection

    def __init__(self, *args: Any, pinned_ip: str | None = None, **kwargs: Any) -> None:
        self._pinned_ip = pinned_ip
        super().__init__(*args, **kwargs)

    def _new_conn(self) -> _PinnedPublicHTTPSConnection:
        conn = super()._new_conn()
        assert isinstance(conn, _PinnedPublicHTTPSConnection)
        conn._pinned_ip = self._pinned_ip
        return conn


class _PinnedPublicHTTPSAdapter(HTTPAdapter):
    """HTTPAdapter that binds outbound sockets strictly to a validated public IP with SNI intact."""

    def __init__(self, pinned_ip: str, **kwargs: Any) -> None:
        self._pinned_ip = pinned_ip
        super().__init__(**kwargs)

    def _make_pool(self, url: str) -> _PinnedPublicHTTPSConnectionPool:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        port = parsed.port or 443
        return _PinnedPublicHTTPSConnectionPool(
            host=host,
            port=port,
            pinned_ip=self._pinned_ip,
            assert_hostname=host,
            server_hostname=host,
            cert_reqs="CERT_REQUIRED",
        )

    def get_connection_with_tls_context(self, request: Any, verify: Any, proxies: Any = None, cert: Any = None) -> Any:
        # Always return a pool pinned to the pre-validated public IP for this exact hostname.
        return self._make_pool(request.url)

    def get_connection(self, url: str, proxies: Any = None) -> Any:
        return self._make_pool(url)


def _is_public_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_nat64_public_v4: bool = False,
) -> bool:
    """Return True only for strictly public, globally routable IP addresses.

    On NAT64/DNS64 networks (RFC 6052, 64:ff9b::/96), DNS synthesizes AAAA records
    embedding the target IPv4 address in the low 32 bits, which Python marks
    is_reserved=True. When ``allow_nat64_public_v4`` is enabled for DNS results,
    extract and strictly validate the embedded IPv4 address so non-public targets
    (loopback, private, link-local, metadata, reserved, multicast) stay rejected.
    """
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return _is_public_ip(ip_obj.ipv4_mapped, allow_nat64_public_v4=False)
    if allow_nat64_public_v4 and isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj in _NAT64_WELL_KNOWN_PREFIX:
        embedded_v4 = ipaddress.IPv4Address(int(ip_obj) & 0xFFFFFFFF)
        return _is_public_ip(embedded_v4, allow_nat64_public_v4=False)
    return (
        ip_obj.is_global
        and not ip_obj.is_private
        and not ip_obj.is_loopback
        and not ip_obj.is_link_local
        and not ip_obj.is_reserved
        and not ip_obj.is_multicast
    )


def validate_scholarly_download_url(
    url: str,
    *,
    resolver: Callable[..., list[Any]] | None = None,
) -> list[str]:
    """Reject insecure, credential-bearing, non-public, or mixed-DNS URLs.

    Returns the sorted list of validated public IP addresses so outbound connections
    can pin directly to them and prevent DNS-rebinding (TOCTOU) attacks.
    """
    try:
        parsed = urlparse((url or "").strip())
    except ValueError as exc:
        raise PdfRetrievalError("The PDF URL is malformed.", code="SECURITY_REJECTED") from exc

    if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise PdfRetrievalError(
            "Only secure public HTTPS PDF URLs without embedded credentials are allowed.",
            code="SECURITY_REJECTED",
        )
    if parsed.port not in (None, 443):
        raise PdfRetrievalError(
            "Only standard HTTPS port 443 is permitted for external PDF retrieval.",
            code="SECURITY_REJECTED",
        )
    host = parsed.hostname.lower().rstrip(".")
    blocked_suffixes = (".localhost", ".local", ".internal", ".home.arpa")
    if host in {"localhost", "127.0.0.1", "::1", "0.0.0.0", "metadata.google.internal"} or any(
        host.endswith(suffix) for suffix in blocked_suffixes
    ):
        raise PdfRetrievalError("The PDF host is not publicly accessible.", code="SECURITY_REJECTED")

    # Reject raw private/reserved IP literals directly before DNS lookup.
    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None
    if literal_ip is not None:
        if not _is_public_ip(literal_ip, allow_nat64_public_v4=False):
            raise PdfRetrievalError("The PDF host resolves to a non-public network address.", code="SECURITY_REJECTED")
        return [str(literal_ip)]

    dns_fn = resolver or socket.getaddrinfo
    try:
        infos = dns_fn(host, 443, type=socket.SOCK_STREAM)
        addresses = sorted({item[4][0] for item in infos})
        if not addresses:
            raise PdfRetrievalError("The PDF host could not be resolved.", code="NETWORK_ERROR", retryable=True)
        for address in addresses:
            ip_obj = ipaddress.ip_address(address)
            if not _is_public_ip(ip_obj, allow_nat64_public_v4=True):
                raise PdfRetrievalError("The PDF host resolves to a non-public network address.", code="SECURITY_REJECTED")
        return addresses
    except PdfRetrievalError:
        raise
    except (socket.gaierror, OSError, ValueError) as exc:
        raise PdfRetrievalError(
            "The PDF host could not be validated as publicly reachable.",
            code="NETWORK_ERROR",
            retryable=True,
        ) from exc


def _extract_arxiv_id(metadata: dict[str, Any]) -> str | None:
    """Conservatively extract a validated arXiv identifier from canonical metadata."""
    def _from_value(raw: Any) -> str | None:
        if not isinstance(raw, str):
            return None
        text = raw.strip()
        if not text:
            return None
        low = text.lower()
        if low.startswith("arxiv:"):
            candidate = text.split(":", 1)[1].strip()
            return candidate if _ARXIV_ID_PATTERN.fullmatch(candidate) else None
        m = _ARXIV_DOI_PATTERN.fullmatch(text.removeprefix("https://doi.org/").removeprefix("http://doi.org/"))
        if m:
            candidate = m.group(1).strip()
            return candidate if _ARXIV_ID_PATTERN.fullmatch(candidate) else None
        if "arxiv.org/" in low:
            parsed = urlparse(text)
            parts = [p for p in parsed.path.split("/") if p]
            if len(parts) >= 2 and parts[0].lower() in {"abs", "pdf"}:
                candidate = parts[1].removesuffix(".pdf")
                return candidate if _ARXIV_ID_PATTERN.fullmatch(candidate) else None
        return None

    for key in ("id", "doi", "source_url", "pdf_url"):
        found = _from_value(metadata.get(key))
        if found:
            return found
    ids = metadata.get("ids")
    if isinstance(ids, dict):
        for k in ("arxiv", "doi"):
            found = _from_value(ids.get(k))
            if found:
                return found
    identifiers = metadata.get("identifiers")
    if isinstance(identifiers, list):
        for item in identifiers:
            if not isinstance(item, dict):
                continue
            itype = str(item.get("identifier_type") or item.get("type") or "").lower()
            if itype in {"arxiv", "doi"}:
                found = _from_value(item.get("normalized_value") or item.get("original_value") or item.get("value"))
                if found:
                    return found
    return None


def classify_source_url(url: str, *, explicitly_pdf: bool = False) -> SourceKind:
    """Distinguish likely direct PDF URLs from repository/publisher landing pages."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    path_low = (parsed.path or "").lower()

    if host in _LANDING_PAGE_HOSTS:
        return "publisher_article_page" if "doi.org" in host else "metadata_only"
    if host.endswith("arxiv.org"):
        if path_low.startswith("/pdf/"):
            return "direct_pdf"
        if path_low.startswith("/abs/"):
            return "repository_landing_page"
    if explicitly_pdf:
        return "direct_pdf"
    if path_low.endswith(".pdf") or "/pdf/" in path_low or path_low.endswith("/pdf") or "/download" in path_low or "download=1" in (parsed.query or "").lower():
        return "direct_pdf"
    if any(token in host for token in ("repository", "dspace", "eprints", "zenodo", "figshare", "hal.", "pmc.ncbi.nlm.nih.gov", "europepmc.org")):
        return "repository_landing_page"
    return "publisher_article_page"


def resolve_pdf_candidates(
    metadata: dict[str, Any],
    *,
    preferred_source_url: str | None = None,
) -> tuple[list[PdfSourceCandidate], str | None, list[str]]:
    """Return ``(direct_pdf_candidates, source_article_url, repository_urls)`` without fabricating URLs."""
    candidates: list[PdfSourceCandidate] = []
    seen_pdf: set[str] = set()
    repository_urls: list[str] = []
    seen_repo: set[str] = set()
    source_article_url: str | None = None

    def _add_landing(raw: Any, kind: SourceKind | None = None) -> None:
        nonlocal source_article_url
        canon = _canonical_url(raw)
        if not canon:
            return
        detected = kind or classify_source_url(canon, explicitly_pdf=False)
        if detected == "repository_landing_page":
            if canon not in seen_repo:
                seen_repo.add(canon)
                repository_urls.append(canon)
        elif source_article_url is None:
            source_article_url = canon

    def _add_pdf(raw: Any, *, provider: str, priority: int, label: str, explicitly_pdf: bool = True) -> None:
        canon = _canonical_url(raw)
        if not canon or canon in seen_pdf:
            return
        kind = classify_source_url(canon, explicitly_pdf=explicitly_pdf)
        if kind != "direct_pdf":
            _add_landing(canon, kind)
            return
        seen_pdf.add(canon)
        candidates.append(PdfSourceCandidate(url=canon, provider=provider, source_kind="direct_pdf", priority=priority, label=label))

    # User-selected alternate PDF source takes top priority if present in valid HTTPS form.
    if preferred_source_url:
        _add_pdf(preferred_source_url, provider="selected_source", priority=0, label="Selected PDF source", explicitly_pdf=True)

    # 1. Primary verified PDF URL from metadata.
    primary_pdf = metadata.get("pdf_url")
    if isinstance(primary_pdf, str) and primary_pdf.strip():
        _add_pdf(
            primary_pdf,
            provider=str(metadata.get("source") or "primary"),
            priority=10,
            label=f"Primary ({metadata.get('source') or 'source'})",
            explicitly_pdf=False,
        )

    # 2. Structured alternate Open-Access locations (from OpenAlex locations / best_oa_location / primary_location).
    oa_locations = metadata.get("oa_locations")
    if isinstance(oa_locations, list):
        for idx, loc in enumerate(oa_locations):
            if not isinstance(loc, dict):
                continue
            loc_source = str(loc.get("source_name") or loc.get("provider") or "Repository").strip() or "Repository"
            loc_pdf = loc.get("pdf_url")
            loc_landing = loc.get("landing_page_url") or loc.get("oa_url")
            if loc_pdf:
                _add_pdf(loc_pdf, provider=loc_source, priority=20 + idx, label=f"Alternate ({loc_source})", explicitly_pdf=True)
            if loc_landing:
                _add_landing(loc_landing, "repository_landing_page" if loc.get("is_repository") else None)

    # 3. Official arXiv PDF endpoint when a validated arXiv ID or arXiv DOI exists.
    arxiv_id = _extract_arxiv_id(metadata)
    if arxiv_id:
        _add_pdf(
            f"https://arxiv.org/pdf/{arxiv_id}",
            provider="arXiv",
            priority=15,
            label=f"arXiv ({arxiv_id})",
            explicitly_pdf=True,
        )
        _add_landing(f"https://arxiv.org/abs/{arxiv_id}", "repository_landing_page")

    # 4. Article / DOI landing page provenance.
    doi = metadata.get("doi")
    if isinstance(doi, str) and doi.strip():
        norm_doi = doi.strip().removeprefix("https://doi.org/").removeprefix("http://doi.org/")
        if norm_doi.startswith("10."):
            _add_landing(f"https://doi.org/{norm_doi}", "publisher_article_page")
    for key in ("landing_page_url", "source_url"):
        val = metadata.get(key)
        if val:
            _add_landing(val)
    extra_repos = metadata.get("repository_urls")
    if isinstance(extra_repos, list):
        for url in extra_repos:
            _add_landing(url, "repository_landing_page")

    # If no landing article URL was captured yet, keep the first repository URL as secondary fallback reference.
    candidates.sort(key=lambda c: c.priority)
    return candidates[:DEFAULT_MAX_CANDIDATES], source_article_url, repository_urls


def _validate_pdf_file(path: Path, *, max_bytes: int) -> None:
    """Validate non-empty, size-bounded, %PDF- signature, and non-truncated structure."""
    if not path.exists():
        raise PdfRetrievalError("Downloaded PDF file is missing.", code="INVALID_PDF_RESPONSE")
    size = path.stat().st_size
    if size <= 0:
        raise PdfRetrievalError("The source returned an empty file.", code="INVALID_PDF_RESPONSE")
    if size > max_bytes:
        raise PdfRetrievalError(
            f"The PDF exceeds the configured {max_bytes // (1024 * 1024)} MB size limit.",
            code="FILE_TOO_LARGE",
        )
    with path.open("rb") as fh:
        head = fh.read(16)
        if not head.startswith(b"%PDF-"):
            raise PdfRetrievalError(
                "The file returned by the source is not a valid PDF document.",
                code="INVALID_PDF_RESPONSE",
            )
        # Check tail for %%EOF marker to catch truncated/incomplete HTTP streams.
        tail_read = min(size, 4096)
        fh.seek(max(0, size - tail_read))
        tail = fh.read(tail_read)
        if b"%%EOF" not in tail:
            raise PdfRetrievalError(
                "The downloaded PDF appears incomplete or truncated.",
                code="INVALID_PDF_RESPONSE",
            )


def _classify_http_status(status: int, retry_after: str | None = None) -> PdfRetrievalError:
    if status == 404 or status == 410:
        return PdfRetrievalError("The PDF was not found at this source.", code="SOURCE_NOT_FOUND", http_status=status, retryable=False)
    if status in (401, 403):
        return PdfRetrievalError("Access to this PDF source was denied.", code="ACCESS_DENIED", http_status=status, retryable=False)
    if status == 429:
        return PdfRetrievalError(
            "This source is temporarily rate-limiting downloads.",
            code="RATE_LIMITED",
            http_status=status,
            retryable=True,
            retry_after=retry_after,
        )
    if status in _RETRYABLE_HTTP_STATUSES:
        return PdfRetrievalError(
            "The PDF source is temporarily unavailable.",
            code="NETWORK_ERROR",
            http_status=status,
            retryable=True,
            retry_after=retry_after,
        )
    if 400 <= status < 500:
        return PdfRetrievalError("The PDF source rejected the request.", code="SOURCE_NOT_FOUND", http_status=status, retryable=False)
    return PdfRetrievalError("The PDF source returned an unexpected status.", code="NETWORK_ERROR", http_status=status, retryable=False)


def download_pdf_from_url(
    url: str,
    *,
    session_factory: Callable[[], requests.Session] | None = None,
    resolver: Callable[..., list[Any]] | None = None,
    max_bytes: int = DEFAULT_MAX_PDF_BYTES,
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
    read_timeout: float = DEFAULT_READ_TIMEOUT_SECONDS,
    total_deadline: float | None = None,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Download and strictly validate a single HTTPS PDF URL with SSRF checks and cleanup."""
    destination: Path | None = None
    response: requests.Response | None = None
    session = session_factory() if session_factory else requests.Session()
    if not session_factory:
        session.headers.update({"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/pdf,application/octet-stream;q=0.8,*/*;q=0.1"})

    try:
        current = url
        for _ in range(max_redirects + 1):
            if cancel_event is not None and cancel_event.is_set():
                raise PdfRetrievalError("Download was cancelled.", code="DOWNLOAD_CANCELLED")
            if total_deadline is not None and time.monotonic() >= total_deadline:
                raise PdfRetrievalError("Download timed out.", code="SOURCE_TIMEOUT", retryable=True)

            validated_ips = validate_scholarly_download_url(current, resolver=resolver)
            # Pin outbound TLS socket directly to the pre-validated public IP (prevents DNS-rebinding TOCTOU)
            # while keeping full certificate hostname verification and SNI intact.
            if isinstance(session, requests.Session) and validated_ips:
                session.trust_env = False
                hop_host = (urlparse(current).hostname or "").lower().rstrip(".")
                if hop_host:
                    session.mount(f"https://{hop_host}", _PinnedPublicHTTPSAdapter(validated_ips[0]))
            remaining = max(1.0, total_deadline - time.monotonic()) if total_deadline is not None else read_timeout
            eff_read = min(read_timeout, remaining)

            try:
                response = session.get(current, timeout=(connect_timeout, eff_read), stream=True, allow_redirects=False)
            except requests.Timeout as exc:
                raise PdfRetrievalError("Connection to the PDF source timed out.", code="SOURCE_TIMEOUT", retryable=True) from exc
            except requests.RequestException as exc:
                raise PdfRetrievalError("Could not connect to the PDF source.", code="NETWORK_ERROR", retryable=True) from exc

            if response.is_redirect:
                location = response.headers.get("Location")
                response.close()
                response = None
                if not location:
                    raise PdfRetrievalError("The PDF source returned an invalid redirect.", code="NETWORK_ERROR", retryable=False)
                current = urljoin(current, location)
                validate_scholarly_download_url(current, resolver=resolver)
                continue

            status = int(getattr(response, "status_code", 0) or 0)
            if status < 200 or status >= 300:
                retry_after = response.headers.get("Retry-After")
                response.close()
                response = None
                raise _classify_http_status(status, retry_after=retry_after)

            content_type = _sanitize_content_type(response.headers.get("Content-Type"))
            if content_type in _REJECTED_PAGE_TYPES:
                response.close()
                response = None
                raise PdfRetrievalError(
                    "The source returned a web page instead of a direct PDF document.",
                    code="INVALID_PDF_RESPONSE",
                )
            if content_type not in _ACCEPTED_PDF_CONTENT_TYPES and content_type not in _AMBIGUOUS_BINARY_TYPES:
                response.close()
                response = None
                raise PdfRetrievalError(
                    "The open-access source did not provide a PDF document.",
                    code="INVALID_PDF_RESPONSE",
                )

            raw_length = response.headers.get("Content-Length")
            try:
                declared_length = int(raw_length) if raw_length is not None and str(raw_length).strip() else 0
            except ValueError:
                declared_length = 0
            if declared_length > max_bytes:
                response.close()
                response = None
                raise PdfRetrievalError(
                    f"The PDF exceeds the configured {max_bytes // (1024 * 1024)} MB size limit.",
                    code="FILE_TOO_LARGE",
                )

            fd, tmp_name = tempfile.mkstemp(prefix="researchgraph-", suffix=".pdf")
            os.close(fd)
            destination = Path(tmp_name)
            total_size = 0
            first_chunk_checked = False
            with destination.open("wb") as output:
                for block in response.iter_content(64 * 1024):
                    if cancel_event is not None and cancel_event.is_set():
                        raise PdfRetrievalError("Download was cancelled.", code="DOWNLOAD_CANCELLED")
                    if total_deadline is not None and time.monotonic() >= total_deadline:
                        raise PdfRetrievalError("Download timed out.", code="SOURCE_TIMEOUT", retryable=True)
                    if not block:
                        continue
                    if not first_chunk_checked:
                        # Fail fast on HTML or non-PDF payload before buffering megabytes.
                        stripped = block.lstrip()
                        if stripped:
                            first_chunk_checked = True
                            if not block.startswith(b"%PDF-"):
                                raise PdfRetrievalError(
                                    "The file returned by the source is not a valid PDF document.",
                                    code="INVALID_PDF_RESPONSE",
                                )
                    total_size += len(block)
                    if total_size > max_bytes:
                        raise PdfRetrievalError(
                            f"The PDF exceeds the configured {max_bytes // (1024 * 1024)} MB size limit.",
                            code="FILE_TOO_LARGE",
                        )
                    output.write(block)

            response.close()
            response = None
            _validate_pdf_file(destination, max_bytes=max_bytes)
            return destination

        raise PdfRetrievalError("The PDF source redirected too many times.", code="NETWORK_ERROR", retryable=False)
    except PdfRetrievalError:
        if destination and destination.exists():
            destination.unlink(missing_ok=True)
        raise
    except requests.Timeout as exc:
        if destination and destination.exists():
            destination.unlink(missing_ok=True)
        raise PdfRetrievalError("Connection to the PDF source timed out.", code="SOURCE_TIMEOUT", retryable=True) from exc
    except requests.RequestException as exc:
        if destination and destination.exists():
            destination.unlink(missing_ok=True)
        raise PdfRetrievalError("The open-access PDF could not be downloaded.", code="NETWORK_ERROR", retryable=True) from exc
    except Exception:
        if destination and destination.exists():
            destination.unlink(missing_ok=True)
        raise
    finally:
        if response is not None:
            response.close()
        if not session_factory:
            session.close()


class _InFlightDownloadRegistry:
    """Thread-safe guard preventing duplicate concurrent downloads for the same (owner_id, paper_key)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: set[tuple[str, str]] = set()

    def try_acquire(self, owner_id: str, paper_key: str) -> bool:
        key = (str(owner_id or ""), str(paper_key or ""))
        with self._lock:
            if key in self._active:
                return False
            self._active.add(key)
            return True

    def release(self, owner_id: str, paper_key: str) -> None:
        key = (str(owner_id or ""), str(paper_key or ""))
        with self._lock:
            self._active.discard(key)


_IN_FLIGHT = _InFlightDownloadRegistry()


def retrieve_open_access_pdf(
    metadata: dict[str, Any],
    *,
    owner_id: str = "",
    paper_key: str = "",
    preferred_source_url: str | None = None,
    downloader: Callable[..., Path] | None = None,
    session_factory: Callable[[], requests.Session] | None = None,
    resolver: Callable[..., list[Any]] | None = None,
    max_bytes: int = DEFAULT_MAX_PDF_BYTES,
    max_retries_per_source: int = DEFAULT_MAX_RETRIES_PER_SOURCE,
    total_timeout_seconds: float = DEFAULT_TOTAL_TIMEOUT_SECONDS,
    sleep_fn: Callable[[float], None] = time.sleep,
    cancel_event: threading.Event | None = None,
    on_state: Callable[[str, str], None] | None = None,
    enforce_single_flight: bool = True,
) -> PdfRetrievalResult:
    """Try legitimate open-access PDF sources in priority order with bounded retries & fallback."""
    def _emit(status: str, message: str) -> None:
        if on_state is not None:
            try:
                on_state(status, message)
            except Exception:
                pass

    _emit("finding_sources", "Finding available PDF sources...")
    candidates, source_article_url, repository_urls = resolve_pdf_candidates(
        metadata,
        preferred_source_url=preferred_source_url,
    )

    if not candidates:
        has_landing = bool(source_article_url or repository_urls)
        return PdfRetrievalResult(
            ok=False,
            retrieval_status="direct_pdf_unavailable" if has_landing else "no_source",
            failure_code="NO_ALTERNATE_SOURCE",
            user_message=(
                "We couldn't retrieve the PDF directly from the available sources. "
                "However, the paper's open-access article or repository page is available."
                if has_landing
                else "No downloadable open-access PDF source was found for this paper."
            ),
            source_article_url=source_article_url,
            repository_urls=repository_urls,
            pdf_candidates=[],
        )

    acquired = False
    if enforce_single_flight and owner_id and paper_key:
        acquired = _IN_FLIGHT.try_acquire(owner_id, paper_key)
        if not acquired:
            return PdfRetrievalResult(
                ok=False,
                retrieval_status="already_in_progress",
                failure_code="NETWORK_ERROR",
                user_message="A PDF download for this paper is already in progress. Please wait.",
                source_article_url=source_article_url,
                repository_urls=repository_urls,
                pdf_candidates=candidates,
            )

    attempts: list[RetrievalAttempt] = []
    last_failure_code: RetrievalErrorCode = "NO_ALTERNATE_SOURCE"
    deadline = time.monotonic() + total_timeout_seconds
    dl_fn = downloader or download_pdf_from_url

    try:
        for idx, candidate in enumerate(candidates):
            if cancel_event is not None and cancel_event.is_set():
                return PdfRetrievalResult(
                    ok=False,
                    retrieval_status="cancelled",
                    failure_code="DOWNLOAD_CANCELLED",
                    user_message="PDF retrieval was cancelled.",
                    attempts=attempts,
                    source_article_url=source_article_url,
                    repository_urls=repository_urls,
                    pdf_candidates=candidates,
                )

            if idx == 0:
                _emit("downloading_primary", f"Downloading from primary source ({candidate.provider})...")
            else:
                _emit("trying_alternatives", f"Primary source unavailable; trying alternate source ({candidate.provider})...")

            host = _safe_host(candidate.url)
            for retry_idx in range(max_retries_per_source + 1):
                if cancel_event is not None and cancel_event.is_set():
                    return PdfRetrievalResult(
                        ok=False,
                        retrieval_status="cancelled",
                        failure_code="DOWNLOAD_CANCELLED",
                        user_message="PDF retrieval was cancelled.",
                        attempts=attempts,
                        source_article_url=source_article_url,
                        repository_urls=repository_urls,
                        pdf_candidates=candidates,
                    )

                started = time.monotonic()
                try:
                    if downloader is not None:
                        downloaded_path = dl_fn(candidate.url)
                    else:
                        downloaded_path = dl_fn(
                            candidate.url,
                            session_factory=session_factory,
                            resolver=resolver,
                            max_bytes=max_bytes,
                            total_deadline=deadline,
                            cancel_event=cancel_event,
                        )
                    elapsed_ms = int((time.monotonic() - started) * 1000)
                    recovered = idx > 0
                    attempts.append(
                        RetrievalAttempt(
                            provider=candidate.provider,
                            host=host,
                            source_kind=candidate.source_kind,
                            attempt_number=retry_idx + 1,
                            http_status=200,
                            error_code=None,
                            duration_ms=elapsed_ms,
                            recovered=recovered,
                        )
                    )
                    LOGGER.info(
                        "event=pdf_retrieval_success provider=%s host=%s attempt=%s duration_ms=%s recovered=%s",
                        candidate.provider,
                        host,
                        retry_idx + 1,
                        elapsed_ms,
                        recovered,
                    )
                    return PdfRetrievalResult(
                        ok=True,
                        path=downloaded_path,
                        retrieval_status="recovered_alternate" if recovered else "downloaded",
                        recovered_from_alternate=recovered,
                        winning_url=candidate.url,
                        winning_provider=candidate.provider,
                        winning_source_kind=candidate.source_kind,
                        user_message=(
                            f"PDF recovered from an alternate open-access source ({candidate.provider})."
                            if recovered
                            else "PDF available for ingestion."
                        ),
                        attempts=attempts,
                        source_article_url=source_article_url,
                        repository_urls=repository_urls,
                        pdf_candidates=candidates,
                    )
                except PdfRetrievalError as exc:
                    elapsed_ms = int((time.monotonic() - started) * 1000)
                    last_failure_code = exc.code
                    attempts.append(
                        RetrievalAttempt(
                            provider=candidate.provider,
                            host=host,
                            source_kind=candidate.source_kind,
                            attempt_number=retry_idx + 1,
                            http_status=exc.http_status,
                            error_code=exc.code,
                            duration_ms=elapsed_ms,
                            recovered=False,
                        )
                    )
                    LOGGER.warning(
                        "event=pdf_retrieval_attempt_failed provider=%s host=%s status=%s code=%s attempt=%s duration_ms=%s",
                        candidate.provider,
                        host,
                        exc.http_status,
                        exc.code,
                        retry_idx + 1,
                        elapsed_ms,
                    )
                    if exc.code == "DOWNLOAD_CANCELLED":
                        return PdfRetrievalResult(
                            ok=False,
                            retrieval_status="cancelled",
                            failure_code="DOWNLOAD_CANCELLED",
                            user_message="PDF retrieval was cancelled.",
                            attempts=attempts,
                            source_article_url=source_article_url,
                            repository_urls=repository_urls,
                            pdf_candidates=candidates,
                        )
                    if exc.retryable and retry_idx < max_retries_per_source and time.monotonic() < deadline:
                        delay = _compute_backoff_seconds(retry_idx, exc.retry_after)
                        sleep_fn(delay)
                        continue
                    break

        has_landing = bool(source_article_url or repository_urls)
        return PdfRetrievalResult(
            ok=False,
            retrieval_status="direct_pdf_unavailable" if has_landing else "failed",
            failure_code=last_failure_code,
            user_message=(
                "We couldn't retrieve the PDF directly from the available sources. "
                "However, the paper's open-access article or repository page is available."
                if has_landing
                else "We couldn't download a valid PDF from the available open-access sources. Please retry later."
            ),
            attempts=attempts,
            source_article_url=source_article_url,
            repository_urls=repository_urls,
            pdf_candidates=candidates,
        )
    finally:
        if acquired:
            _IN_FLIGHT.release(owner_id, paper_key)
