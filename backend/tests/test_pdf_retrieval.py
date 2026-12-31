"""Deterministic unit & pipeline integration tests for reliable OA PDF retrieval & recovery."""
from __future__ import annotations

import socket
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import requests

from backend import pdf_retrieval, pipeline

USER_A = "00000000-0000-4000-8000-000000000001"
USER_B = "00000000-0000-4000-8000-000000000002"
VALID_PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
PUBLIC_ADDR = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
PRIVATE_ADDR = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.12", 443))]
METADATA_ADDR = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))]


class _FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        chunks: list[bytes] | None = None,
        location: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers = dict(headers or {})
        if location is not None:
            self.headers["Location"] = location
        self.is_redirect = status_code in {301, 302, 303, 307, 308}
        self._chunks = chunks if chunks is not None else [VALID_PDF]
        self.closed = False

    def iter_content(self, _chunk_size: int = 65536):
        yield from self._chunks

    def close(self) -> None:
        self.closed = True


class _FakeSession:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[str] = []
        self.closed = False

    def get(self, url: str, **_kwargs):
        self.calls.append(url)
        return self._handler(url)

    def close(self) -> None:
        self.closed = True


def _public_resolver(_host, _port, **_kwargs):
    return PUBLIC_ADDR


def _make_pdf_file(tmp_path: Path, name: str = "ok.pdf", data: bytes = VALID_PDF) -> Path:
    p = tmp_path / name
    p.write_bytes(data)
    return p


def test_1_primary_pdf_succeeds():
    session = _FakeSession(
        lambda _u: _FakeResponse(headers={"Content-Type": "application/pdf", "Content-Length": str(len(VALID_PDF))})
    )
    res = pdf_retrieval.retrieve_open_access_pdf(
        {"id": "https://openalex.org/W1", "source": "OpenAlex", "pdf_url": "https://repo.example.org/paper.pdf"},
        session_factory=lambda: session,
        resolver=_public_resolver,
        sleep_fn=lambda _s: None,
    )
    try:
        assert res.ok is True
        assert res.recovered_from_alternate is False
        assert res.retrieval_status == "downloaded"
        assert res.path is not None and res.path.exists()
        assert res.path.read_bytes() == VALID_PDF
        assert len(res.attempts) == 1
    finally:
        if res.path:
            res.path.unlink(missing_ok=True)


def test_2_primary_fails_alternate_repository_succeeds():
    def handler(url: str):
        if "broken.example.org" in url:
            return _FakeResponse(status_code=404, headers={"Content-Type": "text/html"}, chunks=[b"not found"])
        return _FakeResponse(headers={"Content-Type": "application/pdf"})

    session = _FakeSession(handler)
    meta = {
        "id": "https://openalex.org/W2",
        "source": "OpenAlex",
        "pdf_url": "https://broken.example.org/paper.pdf",
        "oa_locations": [
            {
                "pdf_url": "https://good-repo.example.edu/bitstream/paper.pdf",
                "landing_page_url": "https://good-repo.example.edu/handle/123",
                "source_name": "University Repository",
                "is_repository": True,
            }
        ],
    }
    res = pdf_retrieval.retrieve_open_access_pdf(
        meta,
        session_factory=lambda: session,
        resolver=_public_resolver,
        sleep_fn=lambda _s: None,
    )
    try:
        assert res.ok is True
        assert res.recovered_from_alternate is True
        assert res.retrieval_status == "recovered_alternate"
        assert res.winning_provider == "University Repository"
        assert res.winning_url == "https://good-repo.example.edu/bitstream/paper.pdf"
        assert [a.error_code for a in res.attempts] == ["SOURCE_NOT_FOUND", None]
    finally:
        if res.path:
            res.path.unlink(missing_ok=True)


def test_3_landing_page_not_treated_as_direct_pdf():
    work = {
        "id": "https://openalex.org/W3",
        "title": "Landing Page Only Paper",
        "authorships": [{"author": {"display_name": "Jane Doe"}}],
        "primary_location": {
            "landing_page_url": "https://publisher.example.com/article/12345",
            "pdf_url": None,
            "source": {"display_name": "Example Journal"},
        },
        "open_access": {"is_oa": True, "oa_url": "https://publisher.example.com/article/12345"},
        "locations": [
            {
                "landing_page_url": "https://repository.example.edu/record/99",
                "pdf_url": None,
                "source": {"display_name": "Edu Repo", "type": "repository"},
            }
        ],
    }
    norm = pipeline._normalize_openalex(work)
    assert norm["pdf_url"] is None
    assert norm["landing_page_url"] == "https://publisher.example.com/article/12345"
    assert "https://repository.example.edu/record/99" in norm["repository_urls"]

    res = pdf_retrieval.retrieve_open_access_pdf(norm, sleep_fn=lambda _s: None)
    assert res.ok is False
    assert res.failure_code == "NO_ALTERNATE_SOURCE"
    assert res.retrieval_status == "direct_pdf_unavailable"
    assert res.source_article_url == "https://publisher.example.com/article/12345"
    assert "open-access article or repository page is available" in res.user_message


def test_4_arxiv_alternate_pdf_retrieval_succeeds():
    def handler(url: str):
        if "arxiv.org/pdf/2512.09492" in url:
            return _FakeResponse(headers={"Content-Type": "application/pdf"})
        return _FakeResponse(status_code=403, headers={"Content-Type": "text/html"}, chunks=[b"denied"])

    session = _FakeSession(handler)
    meta = {
        "id": "https://openalex.org/W4",
        "source": "OpenAlex",
        "doi": "10.48550/arXiv.2512.09492",
        "pdf_url": "https://publisher.example.com/blocked.pdf",
    }
    res = pdf_retrieval.retrieve_open_access_pdf(
        meta,
        session_factory=lambda: session,
        resolver=_public_resolver,
        sleep_fn=lambda _s: None,
    )
    try:
        assert res.ok is True
        assert res.recovered_from_alternate is True
        assert res.winning_provider == "arXiv"
        assert res.winning_url == "https://arxiv.org/pdf/2512.09492"
    finally:
        if res.path:
            res.path.unlink(missing_ok=True)


def test_5_and_6_multiple_sources_fail_403_404_no_retries():
    calls: list[str] = []

    def handler(url: str):
        calls.append(url)
        if "a.example.org" in url:
            return _FakeResponse(status_code=403, headers={"Content-Type": "text/html"}, chunks=[b"forbidden"])
        return _FakeResponse(status_code=404, headers={"Content-Type": "text/html"}, chunks=[b"missing"])

    meta = {
        "id": "https://openalex.org/W5",
        "source": "OpenAlex",
        "pdf_url": "https://a.example.org/paper.pdf",
        "landing_page_url": "https://publisher.example.org/article/5",
        "oa_locations": [{"pdf_url": "https://b.example.org/paper.pdf", "source_name": "AltB"}],
    }
    res = pdf_retrieval.retrieve_open_access_pdf(
        meta,
        session_factory=lambda: _FakeSession(handler),
        resolver=_public_resolver,
        sleep_fn=lambda _s: None,
    )
    assert res.ok is False
    assert res.retrieval_status == "direct_pdf_unavailable"
    assert res.failure_code == "SOURCE_NOT_FOUND"
    # Permanent 403/404 must NOT be retried!
    assert len(calls) == 2
    assert [a.error_code for a in res.attempts] == ["ACCESS_DENIED", "SOURCE_NOT_FOUND"]
    assert res.source_article_url == "https://publisher.example.org/article/5"


def test_7_rate_limit_429_retries_with_retry_after():
    seen = {"count": 0}
    sleeps: list[float] = []

    def handler(_url: str):
        seen["count"] += 1
        if seen["count"] == 1:
            return _FakeResponse(status_code=429, headers={"Retry-After": "2"}, chunks=[b"slow down"])
        return _FakeResponse(headers={"Content-Type": "application/pdf"})

    res = pdf_retrieval.retrieve_open_access_pdf(
        {"pdf_url": "https://repo.example.org/rl.pdf", "source": "Repo"},
        session_factory=lambda: _FakeSession(handler),
        resolver=_public_resolver,
        sleep_fn=sleeps.append,
    )
    try:
        assert res.ok is True
        assert seen["count"] == 2
        assert sleeps == [2.0]
        assert res.attempts[0].error_code == "RATE_LIMITED"
    finally:
        if res.path:
            res.path.unlink(missing_ok=True)


def test_8_transient_503_bounded_retries():
    seen = {"count": 0}
    sleeps: list[float] = []

    def handler(_url: str):
        seen["count"] += 1
        return _FakeResponse(status_code=503, headers={"Content-Type": "text/plain"}, chunks=[b"down"])

    res = pdf_retrieval.retrieve_open_access_pdf(
        {"pdf_url": "https://repo.example.org/503.pdf", "source": "Repo"},
        session_factory=lambda: _FakeSession(handler),
        resolver=_public_resolver,
        max_retries_per_source=2,
        sleep_fn=sleeps.append,
    )
    assert res.ok is False
    assert seen["count"] == 3  # 1 initial + 2 retries
    assert len(sleeps) == 2
    assert all(a.http_status == 503 for a in res.attempts)


def test_9_timeout_classified_and_retried():
    def handler(_url: str):
        raise requests.Timeout("timed out")

    res = pdf_retrieval.retrieve_open_access_pdf(
        {"pdf_url": "https://slow.example.org/paper.pdf", "source": "SlowRepo"},
        session_factory=lambda: _FakeSession(handler),
        resolver=_public_resolver,
        max_retries_per_source=1,
        sleep_fn=lambda _s: None,
    )
    assert res.ok is False
    assert res.failure_code == "SOURCE_TIMEOUT"
    assert len(res.attempts) == 2


@pytest.mark.parametrize(
    ("content_type", "chunks"),
    [
        ("text/html", [b"<html><body>Login</body></html>"]),
        ("application/pdf", [b"<html><body>Fake PDF error page</body></html>"]),  # HTTP 200 lying content-type
        ("application/pdf", [b"NOT-A-PDF-AT-ALL"]),
        ("application/pdf", []),  # empty response
        ("application/pdf", [b"%PDF-1.4\ntruncated without trailer"]),  # missing %%EOF
    ],
)
def test_10_11_12_rejects_html_invalid_empty_and_truncated_pdfs(content_type, chunks):
    with pytest.raises(pdf_retrieval.PdfRetrievalError) as exc_info:
        pdf_retrieval.download_pdf_from_url(
            "https://repo.example.org/bad.pdf",
            session_factory=lambda: _FakeSession(
                lambda _u: _FakeResponse(status_code=200, headers={"Content-Type": content_type}, chunks=chunks)
            ),
            resolver=_public_resolver,
        )
    assert exc_info.value.code == "INVALID_PDF_RESPONSE"


def test_13_max_file_size_enforced_header_and_stream():
    with pytest.raises(pdf_retrieval.PdfRetrievalError) as exc_hdr:
        pdf_retrieval.download_pdf_from_url(
            "https://repo.example.org/big.pdf",
            session_factory=lambda: _FakeSession(
                lambda _u: _FakeResponse(headers={"Content-Type": "application/pdf", "Content-Length": "999999"})
            ),
            resolver=_public_resolver,
            max_bytes=1024,
        )
    assert exc_hdr.value.code == "FILE_TOO_LARGE"

    with pytest.raises(pdf_retrieval.PdfRetrievalError) as exc_stream:
        pdf_retrieval.download_pdf_from_url(
            "https://repo.example.org/big-stream.pdf",
            session_factory=lambda: _FakeSession(
                lambda _u: _FakeResponse(headers={"Content-Type": "application/pdf"}, chunks=[b"%PDF-1.4\n", b"A" * 2048])
            ),
            resolver=_public_resolver,
            max_bytes=1024,
        )
    assert exc_stream.value.code == "FILE_TOO_LARGE"


@pytest.mark.parametrize(
    ("bad_url", "resolver"),
    [
        ("http://repo.example.org/paper.pdf", _public_resolver),
        ("https://user:pass@repo.example.org/paper.pdf", _public_resolver),
        ("https://repo.example.org:8443/paper.pdf", _public_resolver),
        ("https://localhost/paper.pdf", _public_resolver),
        ("https://127.0.0.1/paper.pdf", _public_resolver),
        ("https://169.254.169.254/latest/meta-data/", lambda _h, _p, **_k: METADATA_ADDR),
        ("https://internal.example.org/paper.pdf", lambda _h, _p, **_k: PRIVATE_ADDR),
    ],
)
def test_14_ssrf_and_redirect_validation(bad_url, resolver):
    with pytest.raises(pdf_retrieval.PdfRetrievalError) as exc_info:
        pdf_retrieval.validate_scholarly_download_url(bad_url, resolver=resolver)
    assert exc_info.value.code == "SECURITY_REJECTED"

    # Redirect to private IP must also be rejected!
    def redir_handler(url: str):
        if "public.example.org" in url:
            return _FakeResponse(status_code=302, location="https://127.0.0.1/secret.pdf")
        raise AssertionError("Must never follow redirect to private IP")

    with pytest.raises(pdf_retrieval.PdfRetrievalError) as exc_redir:
        pdf_retrieval.download_pdf_from_url(
            "https://public.example.org/start.pdf",
            session_factory=lambda: _FakeSession(redir_handler),
            resolver=_public_resolver,
        )
    assert exc_redir.value.code == "SECURITY_REJECTED"


def test_15_cancellation_stops_download():
    cancel = threading.Event()

    def _chunks():
        yield b"%PDF-1.4\n"
        cancel.set()
        yield b"more data\n%%EOF\n"

    class _CancelResp(_FakeResponse):
        def iter_content(self, _chunk_size: int = 65536):
            return _chunks()

    with pytest.raises(pdf_retrieval.PdfRetrievalError) as exc_info:
        pdf_retrieval.download_pdf_from_url(
            "https://repo.example.org/cancel.pdf",
            session_factory=lambda: _FakeSession(
                lambda _u: _CancelResp(headers={"Content-Type": "application/pdf"})
            ),
            resolver=_public_resolver,
            cancel_event=cancel,
        )
    assert exc_info.value.code == "DOWNLOAD_CANCELLED"


def test_16_and_17_single_flight_prevents_duplicates_and_isolates_owners():
    entered = threading.Event()
    proceed = threading.Event()
    results: dict[str, pdf_retrieval.PdfRetrievalResult] = {}

    def slow_dl(_url: str) -> Path:
        entered.set()
        proceed.wait(timeout=2)
        raise pdf_retrieval.PdfRetrievalError("failed", code="SOURCE_NOT_FOUND")

    meta = {"pdf_url": "https://repo.example.org/p.pdf", "source": "Repo"}

    t1 = threading.Thread(
        target=lambda: results.__setitem__(
            "a1",
            pdf_retrieval.retrieve_open_access_pdf(meta, owner_id=USER_A, paper_key="paper-1", downloader=slow_dl),
        )
    )
    t1.start()
    assert entered.wait(timeout=2)

    # Duplicate download for same (USER_A, paper-1) is blocked cleanly.
    dup = pdf_retrieval.retrieve_open_access_pdf(meta, owner_id=USER_A, paper_key="paper-1", downloader=slow_dl)
    assert dup.ok is False
    assert dup.retrieval_status == "already_in_progress"

    # Different user (USER_B) downloading same paper-1 is completely isolated and allowed!
    other_ok = pdf_retrieval.retrieve_open_access_pdf(
        meta,
        owner_id=USER_B,
        paper_key="paper-1",
        session_factory=lambda: _FakeSession(lambda _u: _FakeResponse(headers={"Content-Type": "application/pdf"})),
        resolver=_public_resolver,
    )
    try:
        assert other_ok.ok is True
    finally:
        if other_ok.path:
            other_ok.path.unlink(missing_ok=True)
        proceed.set()
        t1.join(timeout=2)


def test_18_recovered_pdf_continues_through_existing_ingest_paper_and_fallback_to_abstract(monkeypatch, tmp_path):
    recovered_path = _make_pdf_file(tmp_path, "recovered.pdf")
    statuses: list[dict] = []

    monkeypatch.setattr(pipeline, "_save_status", lambda _owner, _pid, **fields: statuses.append(dict(fields)) or fields)
    monkeypatch.setattr(pipeline, "get_ingestion_status", lambda _owner, _pid: {})
    monkeypatch.setattr(pipeline, "_extract_pdf", lambda _path: [{"page": 1, "section": "Body", "text": "Recovered full text evidence."}])
    monkeypatch.setattr(pipeline, "_index_chunks", lambda _owner, _chunks: None)
    monkeypatch.setattr(pipeline, "_extract_graph", lambda _meta, _chunks: ([], []))
    monkeypatch.setattr(pipeline, "_write_graph", lambda _owner, _meta, _e, _r: None)

    fake_result = pdf_retrieval.PdfRetrievalResult(
        ok=True,
        path=recovered_path,
        retrieval_status="recovered_alternate",
        recovered_from_alternate=True,
        winning_url="https://arxiv.org/pdf/2512.09492",
        winning_provider="arXiv",
        winning_source_kind="direct_pdf",
        user_message="PDF recovered from an alternate open-access source (arXiv).",
    )
    monkeypatch.setattr(pdf_retrieval, "retrieve_open_access_pdf", lambda *_a, **_kw: fake_result)

    pipeline.ingest_paper(
        USER_A,
        "paper-rec-1",
        provider_metadata={
            "id": "https://openalex.org/W99",
            "title": "Recovered Paper",
            "doi": "10.48550/arXiv.2512.09492",
            "pdf_url": "https://broken.example.org/paper.pdf",
            "source": "OpenAlex",
        },
    )
    final_status = statuses[-1]
    assert final_status["status"] == "ready"
    assert final_status["recovered_from_alternate"] is True
    assert final_status["winning_provider"] == "arXiv"
    assert "PDF recovered from arXiv" in final_status["message"]

    # When all direct PDFs fail but abstract exists -> gracefully indexes abstract instead of hard failure!
    statuses.clear()
    fail_result = pdf_retrieval.PdfRetrievalResult(
        ok=False,
        retrieval_status="direct_pdf_unavailable",
        failure_code="ACCESS_DENIED",
        user_message="We couldn't retrieve the PDF directly from the available sources. However, the paper's open-access article or repository page is available.",
        source_article_url="https://publisher.example.org/article/99",
        repository_urls=["https://repo.example.edu/99"],
    )
    monkeypatch.setattr(pdf_retrieval, "retrieve_open_access_pdf", lambda *_a, **_kw: fail_result)

    pipeline.ingest_paper(
        USER_A,
        "paper-abs-fallback",
        provider_metadata={
            "id": "https://openalex.org/W100",
            "title": "Abstract Fallback Paper",
            "abstract": "Real scholarly abstract kept searchable.",
            "pdf_url": "https://blocked.example.org/paper.pdf",
            "source": "OpenAlex",
        },
    )
    fb_final = statuses[-1]
    assert fb_final["status"] == "abstract_only"
    assert fb_final["vector_ready"] is True
    assert fb_final["full_text_ready"] is False
    assert fb_final["indexed_scope"] == "abstract_only"
    assert fb_final["retrieval_status"] == "direct_pdf_unavailable"
    assert fb_final["source_article_url"] == "https://publisher.example.org/article/99"
    assert fb_final["repository_urls"] == ["https://repo.example.edu/99"]

    # Subsequent successful PDF recovery upgrades the EXACT SAME canonical paper UUID to full text!
    upgrade_path = _make_pdf_file(tmp_path, "upgraded.pdf")
    statuses.clear()
    indexed_chunks: list[dict] = []
    monkeypatch.setattr(pipeline, "_index_chunks", lambda _owner, chs: indexed_chunks.extend(chs))
    monkeypatch.setattr(
        pdf_retrieval,
        "retrieve_open_access_pdf",
        lambda *_a, **_kw: pdf_retrieval.PdfRetrievalResult(
            ok=True,
            path=upgrade_path,
            retrieval_status="recovered_alternate",
            recovered_from_alternate=True,
            winning_url="https://repo.example.edu/upgraded.pdf",
            winning_provider="University Repository",
            winning_source_kind="direct_pdf",
            user_message="PDF recovered from an alternate open-access source (University Repository).",
        ),
    )
    pipeline.ingest_paper(
        USER_A,
        "paper-abs-fallback",
        provider_metadata={
            "id": "https://openalex.org/W100",
            "title": "Abstract Fallback Paper",
            "abstract": "Real scholarly abstract kept searchable.",
            "pdf_url": "https://blocked.example.org/paper.pdf",
            "source": "OpenAlex",
        },
    )
    up_final = statuses[-1]
    assert up_final["status"] == "ready"
    assert up_final["full_text_ready"] is True
    assert up_final["indexed_scope"] == "full_text"
    assert up_final["paper"]["id"] == "https://openalex.org/W100"
    assert indexed_chunks and indexed_chunks[0]["metadata"]["section"] == "Body"


def test_19_dns_rebinding_mixed_dns_preferred_url_and_log_redaction(monkeypatch, caplog):
    # 1. Mixed public + private DNS answer MUST be rejected.
    mixed_addrs = [PUBLIC_ADDR[0], PRIVATE_ADDR[0]]
    with pytest.raises(pdf_retrieval.PdfRetrievalError) as exc_mixed:
        pdf_retrieval.validate_scholarly_download_url(
            "https://dual-dns.example.org/paper.pdf",
            resolver=lambda _h, _p, **_k: mixed_addrs,
        )
    assert exc_mixed.value.code == "SECURITY_REJECTED"

    # 2. Pinned HTTPS adapter connects strictly to pre-validated public IP even if DNS later flips!
    dialed_targets: list[tuple[str, int]] = []
    monkeypatch.setattr(
        pdf_retrieval._urllib3_conn_util,
        "create_connection",
        lambda address, *_a, **_kw: (dialed_targets.append(address), (_ for _ in ()).throw(OSError("stop_after_capture")))[1],
    )
    adapter = pdf_retrieval._PinnedPublicHTTPSAdapter("93.184.216.34")
    pool = adapter._make_pool("https://rebinding.example.org/paper.pdf")
    assert pool.host == "rebinding.example.org"
    assert pool.assert_hostname == "rebinding.example.org"
    assert pool.conn_kw["server_hostname"] == "rebinding.example.org"
    assert pool.cert_reqs == "CERT_REQUIRED"
    conn = pool._new_conn()
    assert conn.host == "rebinding.example.org"
    assert conn.assert_hostname == "rebinding.example.org"
    assert conn.cert_reqs == "CERT_REQUIRED"
    with pytest.raises(OSError, match="stop_after_capture"):
        conn._new_conn()
    assert dialed_targets == [("93.184.216.34", 443)]

    # 3. preferred_source_url receives full SSRF validation.
    with caplog.at_level("WARNING", logger="researchgraph.pdf_retrieval"):
        bad_pref = pdf_retrieval.retrieve_open_access_pdf(
            {"id": "https://openalex.org/W200", "source": "OpenAlex"},
            preferred_source_url="https://internal.secret.local/private.pdf?token=TOPSECRET123",
            resolver=lambda _h, _p, **_k: PRIVATE_ADDR,
            sleep_fn=lambda _s: None,
        )
    assert bad_pref.ok is False
    assert bad_pref.failure_code == "SECURITY_REJECTED"
    # No credentials, query tokens, or internal IPs leak into logs!
    assert "TOPSECRET123" not in caplog.text
    assert "10.0.0.12" not in caplog.text
    assert "token=" not in caplog.text


def test_20_nat64_dns64_public_v4_allowed_and_non_public_v4_rejected():
    def _mk(ip: str):
        fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
        addr = (ip, 443, 0, 0) if fam == socket.AF_INET6 else (ip, 443)
        return [(fam, socket.SOCK_STREAM, 6, "", addr)]

    # DNS64 synthesized AAAA for public IPv4 (151.101.3.42) is permitted alongside IPv4.
    ips = pdf_retrieval.validate_scholarly_download_url(
        "https://arxiv.org/pdf/2512.09492",
        resolver=lambda _h, _p, **_k: _mk("151.101.3.42") + _mk("64:ff9b::9765:32a"),
    )
    assert ips[0] == "151.101.3.42"
    assert "64:ff9b::9765:32a" in ips

    # DNS64 embedding loopback, private, metadata, or local-use NAT64 prefix MUST be rejected.
    for bad_ip in (
        "64:ff9b::7f00:1",       # 127.0.0.1
        "64:ff9b::a00:1",        # 10.0.0.1
        "64:ff9b::a9fe:a9fe",    # 169.254.169.254
        "64:ff9b::c0a8:101",     # 192.168.1.1
        "64:ff9b:1::9765:32a",   # RFC 8215 local-use NAT64
        "::ffff:127.0.0.1",      # IPv4-mapped loopback
        "::ffff:169.254.169.254",
    ):
        with pytest.raises(pdf_retrieval.PdfRetrievalError) as exc_info:
            pdf_retrieval.validate_scholarly_download_url(
                "https://evil-dns64.example.org/paper.pdf",
                resolver=lambda _h, _p, _b=bad_ip, **_k: _mk(_b),
            )
        assert exc_info.value.code == "SECURITY_REJECTED", bad_ip

    # Raw literal NAT64 URL stays rejected.
    with pytest.raises(pdf_retrieval.PdfRetrievalError) as exc_lit:
        pdf_retrieval.validate_scholarly_download_url("https://[64:ff9b::9765:32a]/paper.pdf")
    assert exc_lit.value.code == "SECURITY_REJECTED"


def test_21_preferred_source_url_reclaims_abstract_only_for_upgrade(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path / "rg_claim_upgrade"))
    paper_uuid = "11111111-1111-4111-8111-111111111199"
    meta = {
        "id": "https://openalex.org/W999",
        "title": "Abstract Only Upgrade Test",
        "abstract": "Scholarly abstract.",
        "pdf_url": "https://broken.example.org/missing.pdf",
        "source": "OpenAlex",
    }
    first, should_run_1 = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta)
    assert should_run_1 is True
    pipeline._save_status_for_job(
        USER_A,
        paper_uuid,
        expected_job_id=first["job_id"],
        status="abstract_only",
        stage="indexed",
        progress=100,
        message="Abstract indexed; PDF unavailable.",
        vector_ready=True,
        graph_ready=False,
        full_text_ready=False,
        indexed_scope="abstract_only",
        paper=meta,
    )

    # Without preferred_source_url and unchanged metadata, claim stays idempotent (no churn).
    _, should_run_same = pipeline.claim_ingestion_status(USER_A, paper_uuid, provider_metadata=meta)
    assert should_run_same is False

    # With explicit preferred_source_url, claim MUST reclaim so the same canonical paper upgrades.
    upgraded, should_run_upgrade = pipeline.claim_ingestion_status(
        USER_A,
        paper_uuid,
        provider_metadata=meta,
        preferred_source_url="https://repo.example.edu/valid.pdf",
    )
    assert should_run_upgrade is True
    assert upgraded["job_id"] != first["job_id"]
    assert upgraded["paper_id"] == paper_uuid

