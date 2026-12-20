from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from backend import pipeline


class _FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        text: str = "",
        headers: dict[str, str] | None = None,
        json_payload: Any = None,
        json_error: Exception | None = None,
        is_redirect: bool = False,
    ) -> None:
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}
        self._json_payload = json_payload
        self._json_error = json_error
        self.is_redirect = is_redirect
        self.closed = False

    def json(self) -> Any:
        if self._json_error is not None:
            raise self._json_error
        if self._json_payload is not None:
            return self._json_payload
        return json.loads(self.text)

    def close(self) -> None:
        self.closed = True

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeSession:
    def __init__(self, responses: list[_FakeResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def get(self, url: str, params: Any = None, timeout: Any = None, allow_redirects: bool = False) -> _FakeResponse:
        self.calls.append(
            {
                "url": url,
                "params": params,
                "timeout": timeout,
                "allow_redirects": allow_redirects,
            }
        )
        if not self._responses:
            raise AssertionError(f"Unexpected extra HTTP call to {url}")
        return self._responses.pop(0)


def _install_fake_session(monkeypatch, responses: list[_FakeResponse]) -> tuple[_FakeSession, list[float]]:
    session = _FakeSession(responses)
    sleeps: list[float] = []
    monkeypatch.setattr(pipeline, "_session", lambda: session)
    monkeypatch.setattr(pipeline.time, "sleep", lambda d: sleeps.append(float(d)))
    return session, sleeps


def test_request_json_success(monkeypatch):
    session, sleeps = _install_fake_session(
        monkeypatch,
        [
            _FakeResponse(
                status_code=200,
                text='{"id":"https://openalex.org/W1"}',
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
        ],
    )
    body = pipeline._request_json("https://api.openalex.org/works/W1")
    assert body == {"id": "https://openalex.org/W1"}
    assert len(session.calls) == 1
    assert session.calls[0]["allow_redirects"] is False
    assert sleeps == []


def test_request_json_malformed_json_retries_and_sanitizes_error(monkeypatch, caplog):
    session, sleeps = _install_fake_session(
        monkeypatch,
        [
            _FakeResponse(
                status_code=200,
                text="{secret-body-fragment",
                headers={"Content-Type": "application/json"},
            )
            for _ in range(3)
        ],
    )
    with caplog.at_level(logging.WARNING, logger="researchgraph.metadata"):
        with pytest.raises(pipeline.PipelineError) as exc_info:
            pipeline._request_json("https://api.openalex.org/works/W1")

    msg = str(exc_info.value)
    assert "JSONDecodeError" not in msg
    assert "secret-body-fragment" not in msg
    assert "malformed" in msg.lower()
    assert len(session.calls) == 3
    assert len(sleeps) == 2
    assert "api.openalex.org" in caplog.text
    assert "status=200" in caplog.text
    assert "content_type=application/json" in caplog.text
    assert "secret-body-fragment" not in caplog.text


def test_request_json_html_response_retries_and_sanitizes_error(monkeypatch, caplog):
    session, sleeps = _install_fake_session(
        monkeypatch,
        [
            _FakeResponse(
                status_code=200,
                text="<html><body>Edge challenge secret-token</body></html>",
                headers={"Content-Type": "text/html; charset=utf-8"},
            )
            for _ in range(3)
        ],
    )
    with caplog.at_level(logging.WARNING, logger="researchgraph.metadata"):
        with pytest.raises(pipeline.PipelineError) as exc_info:
            pipeline._request_json("https://api.openalex.org/works/W1")

    assert "unexpected response format" in str(exc_info.value).lower()
    assert len(session.calls) == 3
    assert len(sleeps) == 2
    assert "content_type=text/html" in caplog.text
    assert "secret-token" not in caplog.text


def test_request_json_empty_response_retries_and_sanitizes_error(monkeypatch):
    session, sleeps = _install_fake_session(
        monkeypatch,
        [
            _FakeResponse(
                status_code=200,
                text="   \n  ",
                headers={"Content-Type": "application/json"},
            )
            for _ in range(3)
        ],
    )
    with pytest.raises(pipeline.PipelineError) as exc_info:
        pipeline._request_json("https://api.openalex.org/works/W1")

    assert "empty response" in str(exc_info.value).lower()
    assert len(session.calls) == 3
    assert len(sleeps) == 2


def test_request_json_transient_503_then_success(monkeypatch):
    session, sleeps = _install_fake_session(
        monkeypatch,
        [
            _FakeResponse(
                status_code=503,
                text="Service Unavailable",
                headers={"Content-Type": "text/plain"},
            ),
            _FakeResponse(
                status_code=200,
                text='{"id":"https://openalex.org/W2"}',
                headers={"Content-Type": "application/json"},
            ),
        ],
    )
    body = pipeline._request_json("https://api.openalex.org/works/W2")
    assert body == {"id": "https://openalex.org/W2"}
    assert len(session.calls) == 2
    assert sleeps == [0.5]


def test_request_json_429_respects_retry_after(monkeypatch):
    session, sleeps = _install_fake_session(
        monkeypatch,
        [
            _FakeResponse(
                status_code=429,
                text="Too Many Requests",
                headers={"Content-Type": "text/plain", "Retry-After": "1.5"},
            ),
            _FakeResponse(
                status_code=200,
                text='{"id":"https://openalex.org/W3"}',
                headers={"Content-Type": "application/json"},
            ),
        ],
    )
    body = pipeline._request_json("https://api.openalex.org/works/W3")
    assert body == {"id": "https://openalex.org/W3"}
    assert len(session.calls) == 2
    assert sleeps == [1.5]


def test_request_json_permanent_404_does_not_retry(monkeypatch):
    session, sleeps = _install_fake_session(
        monkeypatch,
        [
            _FakeResponse(
                status_code=404,
                text='{"error":"not found"}',
                headers={"Content-Type": "application/json"},
            )
        ],
    )
    with pytest.raises(pipeline.PipelineError) as exc_info:
        pipeline._request_json("https://api.openalex.org/works/W404")

    assert "error response" in str(exc_info.value).lower()
    assert len(session.calls) == 1
    assert sleeps == []


def test_request_json_exhausted_502_returns_sanitized_error(monkeypatch):
    session, sleeps = _install_fake_session(
        monkeypatch,
        [
            _FakeResponse(status_code=502, text="Bad Gateway", headers={"Content-Type": "text/html"})
            for _ in range(3)
        ],
    )
    with pytest.raises(pipeline.PipelineError) as exc_info:
        pipeline._request_json("https://api.openalex.org/works/W502")

    assert "temporarily unavailable" in str(exc_info.value).lower()
    assert len(session.calls) == 3
    assert sleeps == [0.5, 1.0]


def test_request_json_rejects_invalid_redirect_host(monkeypatch):
    session, sleeps = _install_fake_session(
        monkeypatch,
        [
            _FakeResponse(
                status_code=302,
                is_redirect=True,
                headers={"Location": "https://evil.example.com/steal"},
            )
        ],
    )
    with pytest.raises(pipeline.PipelineError) as exc_info:
        pipeline._request_json("https://api.openalex.org/works/W999")

    assert "unsupported or insecure external host" in str(exc_info.value).lower()
    assert len(session.calls) == 1
    assert sleeps == []


def test_arxiv_doi_routes_to_arxiv_without_openalex_lookup(monkeypatch):
    atom_xml = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2301.12345v2</id>
    <title>Grounded Paper via arXiv DOI</title>
    <summary>Abstract text from arXiv Atom feed.</summary>
    <published>2023-01-30T00:00:00Z</published>
    <author><name>Ada Lovelace</name></author>
  </entry>
</feed>
"""
    session, _ = _install_fake_session(
        monkeypatch,
        [
            _FakeResponse(
                status_code=200,
                text=atom_xml,
                headers={"Content-Type": "application/atom+xml"},
            )
        ],
    )
    monkeypatch.setattr(
        pipeline,
        "_request_json",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("OpenAlex lookup must not be called for arXiv DOI")),
    )

    record = pipeline.get_paper_metadata("https://doi.org/10.48550/arXiv.2301.12345v2")
    assert record["source"] == "arXiv"
    assert record["id"] == "arxiv:2301.12345v2"
    assert record["doi"] == "10.48550/arxiv.2301.12345v2"
    assert record["ids"]["doi"] == "10.48550/arxiv.2301.12345v2"
    assert record["ids"]["arxiv"] == "arxiv:2301.12345v2"
    assert any(ident["identifier_type"] == "doi" for ident in record["identifiers"])
    assert any(ident["identifier_type"] == "arxiv" for ident in record["identifiers"])
    assert len(session.calls) == 1
    assert session.calls[0]["url"] == pipeline.ARXIV_API
    assert session.calls[0]["params"] == {"id_list": "2301.12345v2"}


def test_openalex_work_id_uses_api_endpoint_not_html_page(monkeypatch):
    payload = {
        "id": "https://openalex.org/W4417293470",
        "doi": "https://doi.org/10.48550/arxiv.2512.09492",
        "title": "StateSpace-SSL: Linear-Time Self-supervised Learning for Plant Disease Detection",
        "abstract_inverted_index": {"StateSpace-SSL": [0], "abstract.": [1]},
        "publication_year": 2025,
        "authorships": [
            {"author": {"display_name": "Abdullah Al Mamun", "id": "https://openalex.org/A1"}},
            {"author": {"display_name": "Miaohua Zhang", "id": "https://openalex.org/A2"}},
            {"author": {"display_name": "David Ahmedt-Aristizabal", "id": "https://openalex.org/A3"}},
            {"author": {"display_name": "Zeeshan Hayder", "id": "https://openalex.org/A4"}},
            {"author": {"display_name": "Mohammad Awrangjeb", "id": "https://openalex.org/A5"}},
        ],
        "open_access": {"is_oa": True, "oa_url": "https://arxiv.org/pdf/2512.09492"},
        "ids": {"openalex": "https://openalex.org/W4417293470", "doi": "https://doi.org/10.48550/arxiv.2512.09492"},
    }
    session, _ = _install_fake_session(
        monkeypatch,
        [
            _FakeResponse(
                status_code=200,
                text=json.dumps(payload),
                headers={"Content-Type": "application/json"},
            )
        ],
    )
    assert pipeline._openalex_id("https://openalex.org/W4417293470") == "https://api.openalex.org/works/W4417293470"
    assert pipeline._openalex_id("W4417293470") == "https://api.openalex.org/works/W4417293470"

    record = pipeline.get_paper_metadata("https://openalex.org/W4417293470")
    assert session.calls[0]["url"] == "https://api.openalex.org/works/W4417293470"
    assert record["id"] == "https://openalex.org/W4417293470"
    assert record["title"] == "StateSpace-SSL: Linear-Time Self-supervised Learning for Plant Disease Detection"
    assert record["year"] == 2025
    assert [a["name"] for a in record["authors"]] == [
        "Abdullah Al Mamun",
        "Miaohua Zhang",
        "David Ahmedt-Aristizabal",
        "Zeeshan Hayder",
        "Mohammad Awrangjeb",
    ]
    assert record["doi"] == "https://doi.org/10.48550/arxiv.2512.09492"
