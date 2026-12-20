"""Regression tests for backend.evaluation.run_real_eval."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import urllib.request

import pytest

from backend.evaluation import run_real_eval


def _write_manifest(tmp_path: Path, papers: list[dict]) -> Path:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps({"dataset_version": "test.v1", "papers": papers}),
        encoding="utf-8",
    )
    return manifest_path


def test_build_readiness_from_downloaded_staged_entries_clears_stale_blockers(tmp_path, monkeypatch):
    manifest_path = _write_manifest(
        tmp_path,
        [
            {
                "paper_key": "p1",
                "title": "Paper 1",
                "source_url": "https://arxiv.org/abs/0000.0001",
                "pdf_url": "https://arxiv.org/pdf/0000.0001",
            }
        ],
    )
    gold_path = tmp_path / "gold.json"
    gold_path.write_text(json.dumps({"queries": [{"id": "q1"}]}), encoding="utf-8")

    staged = [{"paper_key": "p1", "title": "Paper 1", "path": str(tmp_path / "p1.pdf"), "sha256": "abc", "checksum_verified": True}]

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    r_no_key = run_real_eval._build_readiness_from_staged(
        staged, manifest_path=manifest_path, gold_path=gold_path, downloaded_to_temp=True
    )
    assert r_no_key["staged_pdf_count"] == 1
    assert r_no_key["checksum_verified_count"] == 1
    assert r_no_key["downloaded_to_temp"] is True
    assert r_no_key["ready_for_full_real_eval"] is False
    assert all("PDF not locally staged" not in b for b in r_no_key["blockers"])
    assert any("GEMINI_API_KEY" in b for b in r_no_key["blockers"])

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-present")
    r_with_key = run_real_eval._build_readiness_from_staged(
        staged, manifest_path=manifest_path, gold_path=gold_path, downloaded_to_temp=True
    )
    assert r_with_key["ready_for_full_real_eval"] is True
    assert r_with_key["blockers"] == []


def test_download_manifest_pdfs_cleans_temp_dir_on_network_error(tmp_path, monkeypatch):
    manifest_path = _write_manifest(
        tmp_path,
        [
            {
                "paper_key": "p1",
                "pdf_url": "https://arxiv.org/pdf/0000.0001",
                "pdf_sha256": None,
            }
        ],
    )
    created_dir = tmp_path / "eval_temp_net_fail"
    created_dir.mkdir()
    monkeypatch.setattr(run_real_eval.tempfile, "mkdtemp", lambda prefix="": str(created_dir))

    def _boom(_req, timeout=30):
        raise OSError("network failed")

    monkeypatch.setattr(urllib.request, "urlopen", _boom)

    with pytest.raises(OSError, match="network failed"):
        run_real_eval._download_manifest_pdfs_to_temp(manifest_path)

    assert not created_dir.exists()


def test_download_manifest_pdfs_cleans_temp_dir_on_checksum_mismatch(tmp_path, monkeypatch):
    body = b"%PDF-1.4 fake test bytes"
    wrong_sha = hashlib.sha256(b"different").hexdigest()
    manifest_path = _write_manifest(
        tmp_path,
        [
            {
                "paper_key": "p1",
                "pdf_url": "https://arxiv.org/pdf/0000.0001",
                "pdf_sha256": wrong_sha,
            }
        ],
    )
    created_dir = tmp_path / "eval_temp_sha_fail"
    created_dir.mkdir()
    monkeypatch.setattr(run_real_eval.tempfile, "mkdtemp", lambda prefix="": str(created_dir))

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self):
            return body

    monkeypatch.setattr(urllib.request, "urlopen", lambda _req, timeout=30: _Resp())

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        run_real_eval._download_manifest_pdfs_to_temp(manifest_path)

    assert not created_dir.exists()


def test_run_full_real_eval_marks_unconfigured_live_stages_blocked(monkeypatch):
    for key in (
        "GEMINI_API_KEY",
        "TEST_POSTGRES_DSN",
        "RG_STAGING_PROJECT_ALLOWLIST",
        "TEST_NEO4J_URI",
        "TEST_NEO4J_USER",
        "TEST_NEO4J_PASSWORD",
    ):
        monkeypatch.delenv(key, raising=False)

    res = run_real_eval.run_full_real_eval([])
    for stage_name, info in res["stages"].items():
        assert info["status"] == "BLOCKED", f"{stage_name} must be BLOCKED when unconfigured"
