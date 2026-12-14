"""Unit and integration tests for mandatory background & CLI orphan reconciler (Phase 8C.3C)."""
from __future__ import annotations

import asyncio
import threading
import time
from types import SimpleNamespace

from backend import pipeline, reconciler

USER_A = "00000000-0000-4000-8000-000000000001"
USER_B = "00000000-0000-4000-8000-000000000002"


class _MockChromaForReconciler:
    def __init__(self) -> None:
        self.records: dict[str, dict] = {}
        self.metadata = {
            "hnsw:space": "cosine",
            "rg:embedding_model": "gemini-embedding-001",
            "rg:embedding_dimension": 4,
            "rg:schema_version": pipeline.CHROMA_SCHEMA_VERSION,
        }

    def count(self) -> int:
        return len(self.records)

    @classmethod
    def _matches(cls, meta: dict, where: dict | None) -> bool:
        if not where:
            return True
        if "$and" in where:
            return all(cls._matches(meta, c) for c in where["$and"])
        if "$or" in where:
            return any(cls._matches(meta, c) for c in where["$or"])
        for k, v in where.items():
            if meta.get(k) != v:
                return False
        return True

    def get(self, *, where=None, limit=200, offset=0, include=None):
        matched = [r for r in self.records.values() if self._matches(r["metadata"], where)][offset:offset + limit]
        return {
            "ids": [r["id"] for r in matched],
            "metadatas": [dict(r["metadata"]) for r in matched],
            "documents": [r["document"] for r in matched],
        }

    def delete(self, *, where=None):
        for rid in [k for k, v in self.records.items() if self._matches(v["metadata"], where)]:
            self.records.pop(rid, None)


def _reset_telemetry() -> None:
    pipeline.update_reconciler_telemetry(
        running=False,
        last_sweep_at=None,
        last_success_at=None,
        last_error=None,
        consecutive_failures=0,
        reclaimed_vectors_total=0,
        reclaimed_graphs_total=0,
    )


def test_reconciler_enumerates_targets_survives_restart_and_reclaims_without_ingestion(monkeypatch, tmp_path):
    _reset_telemetry()
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NEO4J_URI", raising=False)
    monkeypatch.delenv("NEO4J_USERNAME", raising=False)
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)

    paper_1 = "11111111-1111-4111-8111-111111111111"
    paper_2 = "22222222-2222-4222-8222-222222222222"
    coll = _MockChromaForReconciler()

    pipeline._save_status(
        USER_A,
        paper_1,
        status="ready",
        vector_ready=True,
        vector_generation_seq=2,
        vector_generation_id="vgen_000002_live000000000001",
    )
    pipeline._save_status(
        USER_B,
        paper_2,
        status="ready",
        vector_ready=True,
        vector_generation_seq=2,
        vector_generation_id="vgen_000002_live000000000002",
    )
    # Seed non-UUID legacy alias row to confirm list_reconciliation_targets skips non-UUID rows cleanly
    pipeline._save_status(USER_A, "https://openalex.org/W_LEGACY", status="ready")

    # Seed orphan A1 alongside live B1
    coll.records["orphan-1"] = {
        "id": "orphan-1",
        "document": "orphan",
        "metadata": {
            "owner_id": USER_A,
            "paper_uuid": paper_1,
            "generation_id": "vgen_000001_orphan0000000001",
            "generation_seq": 1,
        },
    }
    coll.records["live-1"] = {
        "id": "live-1",
        "document": "live",
        "metadata": {
            "owner_id": USER_A,
            "paper_uuid": paper_1,
            "generation_id": "vgen_000002_live000000000001",
            "generation_seq": 2,
        },
    }
    coll.records["orphan-2"] = {
        "id": "orphan-2",
        "document": "orphan2",
        "metadata": {
            "owner_id": USER_B,
            "paper_uuid": paper_2,
            "generation_id": "vgen_000001_orphan0000000002",
            "generation_seq": 1,
        },
    }

    targets = pipeline.list_reconciliation_targets()
    assert sorted(targets) == sorted([(USER_A, paper_1), (USER_B, paper_2)])

    # Simulate fresh ReconciliationRunner after process restart (zero in-memory queue state)
    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: coll)
    exit_code = reconciler.main(["--once", "--grace-seconds", "0"])
    assert exit_code == 0
    assert "orphan-1" not in coll.records
    assert "orphan-2" not in coll.records
    assert "live-1" in coll.records

    tel = pipeline.get_reconciler_telemetry()
    assert tel["consecutive_failures"] == 0
    assert tel["reclaimed_vectors_total"] == 2
    assert tel["last_success_at"] is not None


def test_reconciler_visible_error_telemetry_and_fault_isolation(monkeypatch, tmp_path, caplog):
    _reset_telemetry()
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("RG_RECONCILE_ALERT_THRESHOLD", "2")
    monkeypatch.delenv("NEO4J_URI", raising=False)
    monkeypatch.setattr(
        pipeline,
        "_collect_dependency_health",
        lambda _cfg: {
            "ready": True,
            "reconciler": pipeline.get_reconciler_telemetry(),
            "services": {},
            "private_uploads": False,
        },
    )

    paper_fail = "33333333-3333-4333-8333-333333333331"
    paper_ok = "33333333-3333-4333-8333-333333333332"
    pipeline._save_status(USER_A, paper_fail, status="ready", vector_ready=True, vector_generation_seq=2, vector_generation_id="vgen_000002_ok")
    pipeline._save_status(USER_A, paper_ok, status="ready", vector_ready=True, vector_generation_seq=2, vector_generation_id="vgen_000002_ok2")

    visited: list[str] = []

    def stub_reconcile(owner_id, paper_uuid, **_kwargs):
        visited.append(paper_uuid)
        if paper_uuid == paper_fail:
            raise pipeline.PipelineError("Simulated Chroma outage on paper_fail")
        return {"deleted_generations": ["vgen_000001_old"]}

    monkeypatch.setattr(pipeline, "_chroma_collection", lambda **_kw: _MockChromaForReconciler())
    monkeypatch.setattr(pipeline, "reconcile_vector_generations", stub_reconcile)

    with caplog.at_level("ERROR"):
        res1 = reconciler.run_reconciliation_sweep(grace_seconds=0.0)
        res2 = reconciler.run_reconciliation_sweep(grace_seconds=0.0)

    # Second paper was NOT starved by the failure on the first paper
    assert set(visited) == {paper_fail, paper_ok}
    assert len(res1["errors"]) == 1 and res1["reclaimed_vectors"] == 1
    assert "event=reconcile_sweep_error" in caplog.text

    health = pipeline.health_status()
    assert health["status"] == "degraded"
    assert health["reconciler"]["consecutive_failures"] == 2
    assert "Simulated Chroma outage" in str(health["reconciler"]["last_error"])

    # Successful sweep resets degraded state back to ok
    visited.clear()
    monkeypatch.setattr(pipeline, "reconcile_vector_generations", lambda *_a, **_kw: {"deleted_generations": []})
    res3 = reconciler.run_reconciliation_sweep(grace_seconds=0.0)
    assert res3["errors"] == []
    assert pipeline.health_status()["status"] == "ok"
    assert pipeline.health_status()["reconciler"]["consecutive_failures"] == 0


def test_reconciler_runner_prevents_overlapping_sweeps_and_runs_periodic_loop(monkeypatch, tmp_path):
    _reset_telemetry()
    monkeypatch.setenv("RESEARCHGRAPH_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NEO4J_URI", raising=False)

    entered = threading.Event()
    release = threading.Event()
    sweep_count = {"n": 0}

    def blocking_sweep(**kwargs):
        lock = kwargs["sweep_lock"]
        if not lock.acquire(blocking=False):
            return {"skipped_overlap": True, "targets_scanned": 0, "reclaimed_vectors": 0, "reclaimed_graphs": 0, "errors": []}
        try:
            sweep_count["n"] += 1
            entered.set()
            release.wait(timeout=2.0)
            return {"skipped_overlap": False, "targets_scanned": 0, "reclaimed_vectors": 0, "reclaimed_graphs": 0, "errors": []}
        finally:
            lock.release()

    runner = reconciler.ReconciliationRunner(interval_seconds=0.05, sweep_fn=blocking_sweep)
    t1 = threading.Thread(target=runner.run_once)
    t1.start()
    assert entered.wait(timeout=2.0)
    overlap_result = runner.run_once()
    assert overlap_result["skipped_overlap"] is True
    assert sweep_count["n"] == 1
    release.set()
    t1.join(timeout=2.0)

    # Periodic asyncio scheduler executes independently of FastAPI requests
    async def _exercise_scheduler():
        ticks = {"n": 0}

        def fast_sweep(**_kw):
            ticks["n"] += 1
            return {"skipped_overlap": False}

        periodic = reconciler.ReconciliationRunner(interval_seconds=0.05, sweep_fn=fast_sweep)
        await periodic.start()
        assert periodic.is_running is True
        await asyncio.sleep(0.18)
        await periodic.stop()
        assert periodic.is_running is False
        assert ticks["n"] >= 2

    asyncio.run(_exercise_scheduler())
