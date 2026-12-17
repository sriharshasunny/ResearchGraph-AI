"""Staging-only concurrency checks for the PostgreSQL runtime-state adapter."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
import uuid

import pytest

from backend import pipeline, staging_preflight



@pytest.fixture
def postgres_status_target(monkeypatch):
    owner_id = os.getenv("TEST_STATUS_OWNER_ID", "").strip()
    dsn = os.getenv("TEST_POSTGRES_DSN", "").strip()

    if not owner_id or not dsn:
        pytest.skip(
            "Requires TEST_STATUS_OWNER_ID and dedicated staging TEST_POSTGRES_DSN."
        )

    safety = staging_preflight.verify_non_production_staging_target(
        require_allowlist=True,
        require_dsn=True,
    )

    if not safety.get("verified_non_production"):
        pytest.skip("Staging PostgreSQL safety preflight did not pass.")

    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("INGESTION_STATUS_BACKEND", "postgres")
    monkeypatch.setenv("SUPABASE_DB_URL", dsn)

    import psycopg

    with psycopg.connect(dsn, prepare_threshold=None) as conn:
        relations = conn.execute(
            "SELECT to_regclass('app_private.paper_ingestion_runtime_state'), "
            "to_regclass('app_private.paper_ingestion_runtime_aliases')"
        ).fetchone()

        if not relations[0] or not relations[1]:
            pytest.skip("Runtime-state or runtime-alias migration has not been applied.")

        runtime_access = conn.execute(
            """
            SELECT current_user,
                   pg_has_role(
                       current_user,
                       'researchgraph_runtime',
                       'MEMBER'
                   )
            """
        ).fetchone()

        if not runtime_access or not runtime_access[1]:
            pytest.fail(
                "TEST_POSTGRES_DSN must authenticate as a member "
                "of researchgraph_runtime."
            )

    # Must remain inside the fixture function, outside the connection block.
    yield owner_id, dsn

    pipeline.status_store.close_postgres_pool()



def test_concurrent_missing_row_claim_and_stale_worker_fencing(postgres_status_target):
    owner_id, dsn = postgres_status_target
    paper_id = f"status-store-integration:{uuid.uuid4()}"

    def claim():
        return pipeline.claim_ingestion_status(
            owner_id,
            paper_id,
            provider_metadata={"id": paper_id, "title": "Synthetic integration fixture"},
            legacy_keys=(f"legacy:{paper_id}",),
            lease_seconds=30.0,
        )[0]

    try:
        with ThreadPoolExecutor(max_workers=6) as executor:
            claim_results = list(executor.map(lambda _index: claim(), range(6)))
        records = [record for record, _enqueued in claim_results]
        assert len({row["job_id"] for row in records}) == 1
        assert sum(1 for _record, enqueued in claim_results if enqueued) == 1
        assert all(row["status"] in {"metadata_available", "queued"} for row in records)
        alias_status = pipeline.get_ingestion_status_for_caller(
            owner_id,
            legacy_keys=(f"legacy:{paper_id}",),
        )
        assert alias_status is not None
        assert alias_status["canonical_paper_id"] == paper_id

        old_job_id = records[0]["job_id"]
        pipeline._save_status(
            owner_id,
            paper_id,
            lease_expires_at=pipeline._format_utc(pipeline._utc_now() - timedelta(seconds=1)),
        )
        new_row, should_enqueue = pipeline.claim_ingestion_status(
            owner_id,
            paper_id,
            provider_metadata={"id": paper_id, "title": "Synthetic integration fixture"},
            lease_seconds=10,
        )
        assert should_enqueue is True
        assert new_row["job_id"] != old_job_id
        with pytest.raises(pipeline.LeaseLostError):
            pipeline._save_status_for_job(
                owner_id,
                paper_id,
                expected_job_id=old_job_id,
                status="ready",
            )
    finally:
        import psycopg

        with psycopg.connect(dsn, prepare_threshold=None) as conn:
            conn.execute(
                "DELETE FROM app_private.paper_ingestion_runtime_state WHERE owner_id=%s::uuid AND paper_id=%s",
                (owner_id, paper_id),
            )


def test_alias_claim_rejects_different_canonical_paper(postgres_status_target):
    owner_id, dsn = postgres_status_target
    alias = f"alias-integration:{uuid.uuid4()}"
    paper_ids = [f"canonical-integration:{uuid.uuid4()}" for _ in range(2)]

    def claim(canonical_id):
        try:
            record, enqueued = pipeline.claim_ingestion_status(
                owner_id,
                canonical_id,
                provider_metadata={"id": f" {alias} ", "title": "Synthetic alias integration fixture"},
                legacy_keys=(alias, f" {alias} "),
                lease_seconds=20,
            )
            return "success", canonical_id, record, enqueued
        except Exception as exc:
            return "error", canonical_id, exc, False

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(claim, paper_ids))
        successes = [result for result in results if result[0] == "success"]
        errors = [result[2] for result in results if result[0] == "error"]
        assert len(successes) == 1
        assert len(errors) == 1
        assert isinstance(errors[0], pipeline.IngestionAliasConflictError)
        _kind, winning_paper_id, first, _enqueued = successes[0]
        assert first["canonical_paper_id"] == winning_paper_id

        import psycopg

        with psycopg.connect(dsn, prepare_threshold=None) as conn:
            mappings = conn.execute(
                "SELECT paper_id FROM app_private.paper_ingestion_runtime_aliases "
                "WHERE owner_id=%s::uuid AND alias_key=%s",
                (owner_id, alias),
            ).fetchall()
        assert [row[0] for row in mappings] == [winning_paper_id]
    finally:
        import psycopg

        with psycopg.connect(dsn, prepare_threshold=None) as conn:
            conn.execute(
                "DELETE FROM app_private.paper_ingestion_runtime_aliases WHERE owner_id=%s::uuid AND alias_key=%s",
                (owner_id, alias),
            )
            conn.execute(
                "DELETE FROM app_private.paper_ingestion_runtime_state WHERE owner_id=%s::uuid AND paper_id=ANY(%s::text[])",
                (owner_id, paper_ids),
            )


def test_postgres_alias_foreign_key_cascade_removes_only_owned_mapping(postgres_status_target):
    owner_id, dsn = postgres_status_target
    paper_id = f"cascade-canonical:{uuid.uuid4()}"
    alias = f"cascade-alias:{uuid.uuid4()}"

    try:
        pipeline.claim_ingestion_status(
            owner_id,
            paper_id,
            provider_metadata={"id": alias, "title": "Synthetic alias cascade fixture"},
            legacy_keys=(alias,),
            lease_seconds=30,
        )
        import psycopg

        with psycopg.connect(dsn, prepare_threshold=None) as conn:
            deleted = conn.execute(
                "DELETE FROM app_private.paper_ingestion_runtime_state "
                "WHERE owner_id=%s::uuid AND paper_id=%s",
                (owner_id, paper_id),
            ).rowcount
            remaining = conn.execute(
                "SELECT count(*) FROM app_private.paper_ingestion_runtime_aliases "
                "WHERE owner_id=%s::uuid AND alias_key=%s",
                (owner_id, alias),
            ).fetchone()[0]
        assert deleted == 1
        assert remaining == 0
    finally:
        import psycopg

        with psycopg.connect(dsn, prepare_threshold=None) as conn:
            conn.execute(
                "DELETE FROM app_private.paper_ingestion_runtime_aliases "
                "WHERE owner_id=%s::uuid AND alias_key=%s",
                (owner_id, alias),
            )
            conn.execute(
                "DELETE FROM app_private.paper_ingestion_runtime_state "
                "WHERE owner_id=%s::uuid AND paper_id=%s",
                (owner_id, paper_id),
            )
