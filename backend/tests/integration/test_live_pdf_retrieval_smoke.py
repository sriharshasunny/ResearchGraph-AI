"""Opt-in live external PDF retrieval smoke tests (real HTTPS requests, no mocks).

Explicitly gated behind ``RG_RUN_LIVE_PDF_SMOKE=1`` so normal CI stays deterministic
and never depends on external network availability. Uses only legitimate, public
open-access scholarly PDFs and zero database or user credentials.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
import tempfile
import time

import pytest
import requests

from backend import pdf_retrieval

_LIVE_PDF_SMOKE_ENABLED = os.getenv("RG_RUN_LIVE_PDF_SMOKE", "").strip().lower() in {"1", "true", "yes"}

pytestmark = pytest.mark.skipif(
    not _LIVE_PDF_SMOKE_ENABLED,
    reason="[SKIPPED - OPT-IN LIVE] Set RG_RUN_LIVE_PDF_SMOKE=1 to run real external scholarly PDF smoke tests.",
)

ARXIV_REDIRECT_PDF_URL = "https://arxiv.org/pdf/1706.03762.pdf"
ARXIV_DIRECT_PDF_URL = "https://arxiv.org/pdf/2512.09492"
ALT_PMLR_PDF_URL = "https://proceedings.mlr.press/v48/gal16.pdf"
ALT_ACL_PDF_URL = "https://aclanthology.org/N19-1423.pdf"
MAX_SMOKE_PDF_BYTES = 15 * 1024 * 1024
FAKE_SECRET_TOKEN = "RG_SMOKE_REDACTED_TOKEN_987654"


def _list_rg_temp_pdfs() -> set[Path]:
    return set(Path(tempfile.gettempdir()).glob("researchgraph-*.pdf"))


def _assert_valid_pdf_bytes_and_cleanup(path: Path | None) -> int:
    assert path is not None and path.exists()
    try:
        size = path.stat().st_size
        assert 1024 < size <= MAX_SMOKE_PDF_BYTES
        with path.open("rb") as fh:
            head = fh.read(16)
            fh.seek(max(0, size - 4096))
            tail = fh.read(4096)
        assert head.startswith(b"%PDF-"), f"Expected %PDF- header, got {head!r}"
        assert b"%%EOF" in tail, "Expected %%EOF marker near end of PDF"
        return size
    finally:
        path.unlink(missing_ok=True)
        assert not path.exists()


class _RedirectObservingSession(requests.Session):
    """Real requests.Session subclass that records HTTP status codes and hops without mocking I/O."""

    def __init__(self) -> None:
        super().__init__()
        self.headers.update(
            {
                "User-Agent": pdf_retrieval.DEFAULT_USER_AGENT,
                "Accept": "application/pdf,application/octet-stream;q=0.8,*/*;q=0.1",
            }
        )
        self.hops: list[tuple[str, int, str]] = []

    def get(self, url: str, **kwargs):
        resp = super().get(url, **kwargs)
        self.hops.append((url, resp.status_code, resp.headers.get("Location", "")))
        return resp


def test_live_arxiv_pdf_retrieval_with_tls_signature_and_cleanup(caplog):
    before_tmp = _list_rg_temp_pdfs()
    started = time.monotonic()
    with caplog.at_level(logging.INFO, logger="researchgraph.pdf_retrieval"):
        path = pdf_retrieval.download_pdf_from_url(
            ARXIV_DIRECT_PDF_URL,
            connect_timeout=10.0,
            read_timeout=30.0,
            total_deadline=time.monotonic() + 60.0,
            max_bytes=MAX_SMOKE_PDF_BYTES,
        )
    elapsed = time.monotonic() - started
    size = _assert_valid_pdf_bytes_and_cleanup(path)
    assert size > 100_000
    assert elapsed < 60.0
    assert _list_rg_temp_pdfs() == before_tmp
    assert FAKE_SECRET_TOKEN not in caplog.text


def test_live_arxiv_redirect_handling_and_real_tls_verification():
    before_tmp = _list_rg_temp_pdfs()
    session = _RedirectObservingSession()
    try:
        path = pdf_retrieval.download_pdf_from_url(
            ARXIV_REDIRECT_PDF_URL,
            session_factory=lambda: session,
            connect_timeout=10.0,
            read_timeout=30.0,
            total_deadline=time.monotonic() + 60.0,
            max_bytes=MAX_SMOKE_PDF_BYTES,
        )
    finally:
        session.close()

    _assert_valid_pdf_bytes_and_cleanup(path)
    assert _list_rg_temp_pdfs() == before_tmp
    # Confirm an actual redirect hop was followed cleanly or direct 200 if arXiv serves directly.
    statuses = [status for _, status, _ in session.hops]
    assert statuses[-1] == 200
    assert all(url.startswith("https://") for url, _, _ in session.hops)


def test_live_alternate_oa_repository_retrieval_and_recovery_without_secret_logs(caplog):
    before_tmp = _list_rg_temp_pdfs()
    metadata = {
        "id": "https://openalex.org/W-LIVE-SMOKE",
        "source": "OpenAlex",
        # Deliberately non-existent path on a real public host carrying a fake query token.
        "pdf_url": f"https://proceedings.mlr.press/v48/does-not-exist-smoke-404.pdf?token={FAKE_SECRET_TOKEN}",
        "oa_locations": [
            {
                "pdf_url": ALT_PMLR_PDF_URL,
                "landing_page_url": "https://proceedings.mlr.press/v48/gal16.html",
                "source_name": "PMLR",
                "is_repository": True,
            },
            {
                "pdf_url": ALT_ACL_PDF_URL,
                "landing_page_url": "https://aclanthology.org/N19-1423/",
                "source_name": "ACL Anthology",
                "is_repository": True,
            },
        ],
    }

    with caplog.at_level(logging.INFO, logger="researchgraph.pdf_retrieval"):
        result = pdf_retrieval.retrieve_open_access_pdf(
            metadata,
            owner_id="live-smoke-owner",
            paper_key="live-smoke-paper-alt",
            max_bytes=MAX_SMOKE_PDF_BYTES,
            max_retries_per_source=1,
            total_timeout_seconds=60.0,
        )

    assert result.ok is True, result.to_diagnostics()
    assert result.recovered_from_alternate is True
    assert result.retrieval_status == "recovered_alternate"
    assert result.winning_provider in {"PMLR", "ACL Anthology"}
    assert len(result.attempts) >= 2
    assert result.attempts[0].error_code == "SOURCE_NOT_FOUND"

    _assert_valid_pdf_bytes_and_cleanup(result.path)
    assert _list_rg_temp_pdfs() == before_tmp

    # Verify logs contain zero query tokens, credentials, or Authorization secrets.
    log_text = caplog.text
    assert FAKE_SECRET_TOKEN not in log_text
    assert "token=" not in log_text
    assert "authorization" not in log_text.lower()
    assert "sig=" not in log_text.lower()


def test_live_bounded_file_size_rejects_oversized_pdf_and_cleans_temp_file():
    before_tmp = _list_rg_temp_pdfs()
    with pytest.raises(pdf_retrieval.PdfRetrievalError) as exc_info:
        pdf_retrieval.download_pdf_from_url(
            ALT_ACL_PDF_URL,
            connect_timeout=10.0,
            read_timeout=30.0,
            total_deadline=time.monotonic() + 30.0,
            max_bytes=16 * 1024,  # 16 KB cap forces real size-limit rejection on ~786 KB PDF
        )
    assert exc_info.value.code == "FILE_TOO_LARGE"
    assert _list_rg_temp_pdfs() == before_tmp
