"""Mandatory background and CLI late-write orphan reconciler for ChromaDB & Neo4j."""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import logging
import os
import threading
from typing import Any, Callable, Sequence

import anyio

try:
    from . import pipeline
except ImportError:  # Supports backend-root execution: python -m reconciler / uvicorn main:app
    import pipeline  # type: ignore[no-redef]

logger = logging.getLogger("researchgraph.reconciler")


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def configured_reconcile_interval_seconds(override: float | None = None) -> float:
    if override is not None:
        return max(0.05, float(override))
    try:
        return max(5.0, float(os.getenv("RG_RECONCILE_INTERVAL_SECONDS", "60")))
    except ValueError:
        return 60.0


def configured_reconcile_batch_size(override: int | None = None) -> int:
    if override is not None:
        return max(1, int(override))
    try:
        return max(1, int(os.getenv("RG_RECONCILE_BATCH_SIZE", "200")))
    except ValueError:
        return 200


def _neo4j_is_configured() -> bool:
    return bool(
        os.getenv("NEO4J_URI") and os.getenv("NEO4J_USERNAME") and os.getenv("NEO4J_PASSWORD")
    )


def run_reconciliation_sweep(
    *,
    collection: Any | None = None,
    driver: Any | None = None,
    batch_size: int | None = None,
    grace_seconds: float | None = None,
    extra_targets: Sequence[tuple[str, str]] = (),
    sweep_lock: threading.Lock | None = None,
) -> dict[str, Any]:
    """Run one single-flight, fault-isolated reconciliation sweep over ChromaDB & Neo4j."""
    active_lock = sweep_lock
    if active_lock is not None and not active_lock.acquire(blocking=False):
        logger.info("event=reconcile_sweep_skipped_overlap reason=already_running")
        return {
            "skipped_overlap": True,
            "targets_scanned": 0,
            "reclaimed_vectors": 0,
            "reclaimed_graphs": 0,
            "errors": [],
        }

    started_at = _utc_iso()
    try:
        limit = configured_reconcile_batch_size(batch_size)
        raw_targets = pipeline.list_reconciliation_targets(limit=limit)
        seen_targets: set[tuple[str, str]] = set()
        targets: list[tuple[str, str]] = []
        for owner_id, paper_uuid in [*raw_targets, *extra_targets]:
            key = (str(owner_id).strip(), str(paper_uuid).strip())
            if not key[0] or not key[1] or key in seen_targets:
                continue
            seen_targets.add(key)
            targets.append(key)

        reclaimed_vectors = 0
        reclaimed_graphs = 0
        errors: list[dict[str, str]] = []

        active_coll = collection
        vector_init_failed = False
        if active_coll is None and targets:
            try:
                active_coll = pipeline._chroma_collection()
            except Exception as exc:
                vector_init_failed = True
                err_msg = f"{exc.__class__.__name__}: {exc}"
                logger.error(
                    "event=reconcile_sweep_error store=chromadb owner_id=* paper_uuid=* error=%s",
                    err_msg,
                )
                errors.append({"store": "chromadb", "owner_id": "*", "paper_uuid": "*", "error": err_msg})

        active_driver = driver
        owns_driver = False
        graph_init_failed = False
        if active_driver is None and targets and _neo4j_is_configured():
            try:
                active_driver = pipeline._neo4j_driver()
                owns_driver = True
            except Exception as exc:
                graph_init_failed = True
                err_msg = f"{exc.__class__.__name__}: {exc}"
                logger.error(
                    "event=reconcile_sweep_error store=neo4j owner_id=* paper_uuid=* error=%s",
                    err_msg,
                )
                errors.append({"store": "neo4j", "owner_id": "*", "paper_uuid": "*", "error": err_msg})

        try:
            for owner_id, paper_uuid in targets:
                if not vector_init_failed:
                    try:
                        vres = pipeline.reconcile_vector_generations(
                            owner_id,
                            paper_uuid,
                            collection=active_coll,
                            grace_seconds=grace_seconds,
                        )
                        reclaimed_vectors += len(vres.get("deleted_generations") or ())
                    except Exception as exc:
                        err_msg = f"{exc.__class__.__name__}: {exc}"
                        logger.error(
                            "event=reconcile_sweep_error store=chromadb owner_id=%s paper_uuid=%s error=%s",
                            owner_id,
                            paper_uuid,
                            err_msg,
                        )
                        errors.append({
                            "store": "chromadb",
                            "owner_id": owner_id,
                            "paper_uuid": paper_uuid,
                            "error": err_msg,
                        })

                if not graph_init_failed and active_driver is not None:
                    try:
                        gres = pipeline.reconcile_graph_generations(
                            owner_id,
                            paper_uuid,
                            driver=active_driver,
                            grace_seconds=grace_seconds,
                        )
                        reclaimed_graphs += len(gres.get("deleted_generations") or ())
                    except Exception as exc:
                        err_msg = f"{exc.__class__.__name__}: {exc}"
                        logger.error(
                            "event=reconcile_sweep_error store=neo4j owner_id=%s paper_uuid=%s error=%s",
                            owner_id,
                            paper_uuid,
                            err_msg,
                        )
                        errors.append({
                            "store": "neo4j",
                            "owner_id": owner_id,
                            "paper_uuid": paper_uuid,
                            "error": err_msg,
                        })
        finally:
            if owns_driver and active_driver is not None:
                try:
                    active_driver.close()
                except Exception:
                    pass

        current_tel = pipeline.get_reconciler_telemetry()
        total_v = int(current_tel.get("reclaimed_vectors_total") or 0) + reclaimed_vectors
        total_g = int(current_tel.get("reclaimed_graphs_total") or 0) + reclaimed_graphs
        if errors:
            failures = int(current_tel.get("consecutive_failures") or 0) + 1
            pipeline.update_reconciler_telemetry(
                last_sweep_at=started_at,
                last_error=errors[0]["error"],
                consecutive_failures=failures,
                reclaimed_vectors_total=total_v,
                reclaimed_graphs_total=total_g,
            )
        else:
            pipeline.update_reconciler_telemetry(
                last_sweep_at=started_at,
                last_success_at=_utc_iso(),
                last_error=None,
                consecutive_failures=0,
                reclaimed_vectors_total=total_v,
                reclaimed_graphs_total=total_g,
            )

        return {
            "skipped_overlap": False,
            "targets_scanned": len(targets),
            "reclaimed_vectors": reclaimed_vectors,
            "reclaimed_graphs": reclaimed_graphs,
            "errors": errors,
        }
    finally:
        if active_lock is not None:
            active_lock.release()


class ReconciliationRunner:
    """Lifecycle-managed periodic reconciliation scheduler for FastAPI & standalone CLI."""

    def __init__(
        self,
        *,
        interval_seconds: float | None = None,
        batch_size: int | None = None,
        grace_seconds: float | None = None,
        sweep_fn: Callable[..., dict[str, Any]] | None = None,
    ) -> None:
        self.interval_seconds = configured_reconcile_interval_seconds(interval_seconds)
        self.batch_size = batch_size
        self.grace_seconds = grace_seconds
        self._sweep_fn = sweep_fn or run_reconciliation_sweep
        self._sweep_lock = threading.Lock()
        self._stop_event: asyncio.Event | None = None
        self._task: asyncio.Task[None] | None = None
        self._running = False

    @property
    def is_running(self) -> bool:
        return self._running

    def run_once(self) -> dict[str, Any]:
        return self._sweep_fn(
            batch_size=self.batch_size,
            grace_seconds=self.grace_seconds,
            sweep_lock=self._sweep_lock,
        )

    async def _loop(self) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            try:
                await anyio.to_thread.run_sync(self.run_once)
            except Exception as exc:
                err_msg = f"{exc.__class__.__name__}: {exc}"
                logger.error("event=reconcile_sweep_error store=runner error=%s", err_msg)
                tel = pipeline.get_reconciler_telemetry()
                pipeline.update_reconciler_telemetry(
                    last_sweep_at=_utc_iso(),
                    last_error=err_msg,
                    consecutive_failures=int(tel.get("consecutive_failures") or 0) + 1,
                )
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.interval_seconds)
            except asyncio.TimeoutError:
                continue

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event = asyncio.Event()
        self._running = True
        pipeline.update_reconciler_telemetry(running=True)
        self._task = asyncio.create_task(self._loop(), name="researchgraph-reconciler")

    async def stop(self) -> None:
        self._running = False
        pipeline.update_reconciler_telemetry(running=False)
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._task.cancel()
            self._task = None


async def _run_cli_async(args: argparse.Namespace) -> int:
    runner = ReconciliationRunner(
        interval_seconds=args.interval,
        batch_size=args.batch_size,
        grace_seconds=args.grace_seconds,
    )
    if args.once:
        summary = await anyio.to_thread.run_sync(runner.run_once)
        return 1 if summary.get("errors") else 0

    await runner.start()
    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, asyncio.CancelledError):
        return 0
    finally:
        await runner.stop()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ResearchGraph AI orphan reconciliation worker")
    parser.add_argument("--once", action="store_true", help="Run a single reconciliation sweep and exit.")
    parser.add_argument("--interval", type=float, default=None, help="Sweep interval in seconds.")
    parser.add_argument("--batch-size", type=int, default=None, help="Maximum SQLite rows per sweep.")
    parser.add_argument("--grace-seconds", type=float, default=None, help="Override reclaim grace window.")
    args = parser.parse_args(list(argv) if argv is not None else None)
    return asyncio.run(_run_cli_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
