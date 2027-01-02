"""Focused regression tests for structured ingestion failure diagnostics."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend import pipeline


def test_extract_graph_batch_raises_typed_codes_on_bad_json_and_schema() -> None:
    bad_json_provider = SimpleNamespace(complete=lambda *_a, **_kw: "not-json")
    with pytest.raises(pipeline.GraphExtractionResponseError) as exc_json:
        pipeline._extract_graph_batch(
            bad_json_provider,
            "Sample Paper",
            [{"chunk_id": "c1", "text": "hello world"}],
        )
    assert exc_json.value.code == "graph_response_invalid_json"

    bad_schema_provider = SimpleNamespace(complete=lambda *_a, **_kw: '{"entities": []}')
    with pytest.raises(pipeline.GraphExtractionResponseError) as exc_schema:
        pipeline._extract_graph_batch(
            bad_schema_provider,
            "Sample Paper",
            [{"chunk_id": "c1", "text": "hello world"}],
        )
    assert exc_schema.value.code == "graph_response_invalid_schema"


def test_ingest_paper_reports_structured_failure_diagnostic(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "sqlite")

    def fake_extract_graph(_meta, _chunks):
        raise pipeline.GraphExtractionResponseError(
            "graph_response_invalid_json",
            "Malformed JSON from extractor.",
        )

    monkeypatch.setattr(pipeline, "_index_chunks", lambda *_a, **_kw: None)
    monkeypatch.setattr(pipeline, "_extract_graph", fake_extract_graph)

    captured: list[dict] = []
    pipeline.ingest_paper(
        "00000000-0000-4000-8000-0000000000a1",
        "arxiv:2301.00001",
        provider_metadata={
            "id": "arxiv:2301.00001",
            "title": "Sample Paper",
            "abstract": "Real abstract content for failure diagnostic test.",
            "pdf_url": None,
            "source": "arXiv",
        },
        on_failure=captured.append,
    )

    assert len(captured) == 1
    diag = captured[0]
    assert diag["stage"] == "knowledge_graph"
    assert diag["operation"] == "graph_extract"
    assert diag["error_type"] == "GraphExtractionResponseError"
    assert diag["error_code"] == "graph_response_invalid_json"
    assert diag["lease_lost"] is False
    assert diag["graph_published"] is False


def test_ingest_paper_preserves_failure_diagnostic_for_unexpected_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "sqlite")

    monkeypatch.setattr(pipeline, "_index_chunks", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("boom")))

    captured: list[dict] = []
    pipeline.ingest_paper(
        "00000000-0000-4000-8000-0000000000a1",
        "arxiv:2301.00002",
        provider_metadata={
            "id": "arxiv:2301.00002",
            "title": "Unexpected Boom",
            "abstract": "Abstract text for unexpected error test.",
            "pdf_url": None,
            "source": "arXiv",
        },
        on_failure=captured.append,
    )

    assert len(captured) == 1
    diag = captured[0]
    assert diag["stage"] == "embeddings"
    assert diag["operation"] == "vector_index"
    assert diag["error_type"] == "RuntimeError"
    assert diag["error_code"] is None
    assert diag["lease_lost"] is False
