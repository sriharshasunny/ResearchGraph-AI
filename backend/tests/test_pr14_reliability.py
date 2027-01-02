from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from backend import metadata_resolution, observability, pipeline, postgres_status_store


def test_redact_sensitive_text_scrubs_gemini_key_and_postgres_dsn() -> None:
    fake_gemini = "AIza" + "AbCdEfGhIjKlMnOpQrStUvWx"
    raw = f"key={fake_gemini} dsn=postgresql://app_user:s3cr3tPass@db.example.com:5432/postgres"
    redacted = observability.redact_sensitive_text(raw)
    assert fake_gemini not in redacted
    assert "s3cr3tPass" not in redacted
    assert "[REDACTED_GEMINI_KEY]" in redacted
    assert "postgresql://app_user:[REDACTED]@db.example.com:5432/postgres" in redacted


def test_crossref_and_openalex_close_responses_and_ignore_close_errors() -> None:
    closed = {"crossref": 0, "openalex": 0}

    def crossref_get(_url, _headers, _timeout):
        resp = SimpleNamespace(
            status_code=200,
            json=lambda: {"message": {"DOI": "10.1000/test", "title": ["Test Paper"]}},
            close=lambda: (_ for _ in ()).throw(RuntimeError("close boom")),
        )
        closed["crossref"] += 1
        return resp

    def openalex_get(_url, _headers, _timeout):
        resp = SimpleNamespace(
            status_code=200,
            json=lambda: {"doi": "https://doi.org/10.1000/test", "title": "Test Paper"},
            close=lambda: (_ for _ in ()).throw(RuntimeError("close boom")),
        )
        closed["openalex"] += 1
        return resp

    cr = metadata_resolution.fetch_crossref_doi_metadata("10.1000/test", http_get=crossref_get)
    oa = metadata_resolution.fetch_openalex_doi_metadata("10.1000/test", http_get=openalex_get)
    assert cr is not None and cr.doi == "10.1000/test"
    assert oa is not None and oa.doi == "10.1000/test"
    assert closed == {"crossref": 1, "openalex": 1}


def test_arxiv_metadata_closes_response_even_when_close_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    close_calls = 0

    class _FakeResponse:
        text = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <id>http://arxiv.org/abs/2301.00001v1</id>
            <title>Sample ArXiv Paper</title>
            <summary>Short abstract.</summary>
            <published>2023-01-01T00:00:00Z</published>
            <author><name>Alice Example</name></author>
          </entry>
        </feed>"""

        def raise_for_status(self) -> None:
            return None

        def close(self) -> None:
            nonlocal close_calls
            close_calls += 1
            raise RuntimeError("socket close error")

    fake_session = MagicMock()
    fake_session.get.return_value = _FakeResponse()
    monkeypatch.setattr(pipeline, "_session", lambda: fake_session)

    record = pipeline._arxiv_metadata("2301.00001")
    assert record is not None and record["id"] == "arxiv:2301.00001"
    assert close_calls == 1


def test_postgres_status_pool_configures_resilience_options(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class _FakePool:
        @staticmethod
        def check_connection(_conn) -> None:
            return None

        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def close(self) -> None:
            return None

    import psycopg_pool
    monkeypatch.setattr(psycopg_pool, "ConnectionPool", _FakePool)
    monkeypatch.setattr(postgres_status_store, "_POOL", None)
    monkeypatch.setattr(postgres_status_store, "_POOL_DSN", None)
    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://user:pass@localhost:5432/postgres")
    monkeypatch.setenv("RG_STATUS_DB_POOL_TIMEOUT_SECONDS", "7.5")
    try:
        postgres_status_store._pool()
    finally:
        monkeypatch.setattr(postgres_status_store, "_POOL", None)
        monkeypatch.setattr(postgres_status_store, "_POOL_DSN", None)

    assert captured["timeout"] == 7.5
    assert captured["max_lifetime"] == 1800.0
    assert captured["max_idle"] == 300.0
    assert captured["check"] is _FakePool.check_connection


def test_lease_heartbeat_retries_transient_error_and_stops_on_lease_lost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}

    def fake_renew(*_args, **_kwargs) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("transient sqlite lock")
        if calls["n"] >= 3:
            raise pipeline.LeaseLostError("lease superseded")

    monkeypatch.setattr(pipeline, "_renew_lease", fake_renew)
    hb = pipeline._LeaseHeartbeat("owner-1", "paper-1", "job-1", lease_seconds=0.5, interval_seconds=0.05)
    with hb:
        deadline = time.monotonic() + 1.0
        while not hb._lost.is_set() and time.monotonic() < deadline:
            time.sleep(0.01)
    assert calls["n"] >= 3
    assert hb._lost.is_set()
