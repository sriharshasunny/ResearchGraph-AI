"""Explicit dry-run/import utility for copying local SQLite status into a verified target."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
from urllib.parse import urlparse
import uuid

STAGING_REF = "eeipjpnxbqjbgmqlxpxp"
PRODUCTION_REF = "uhwsbovuzmwvbgrynfiy"


def load_source(path: Path) -> tuple[list[tuple[str, str, dict, str]], dict[str, int]]:
    uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT owner_id,paper_id,data,updated_at FROM paper_statuses").fetchall()
    finally:
        conn.close()
    valid: list[tuple[str, str, dict, str]] = []
    result = {"rows": len(rows), "valid": 0, "invalid": 0, "owners": 0}
    owners: set[str] = set()
    for row in rows:
        try:
            owner = str(uuid.UUID(str(row["owner_id"])))
            paper_id = row["paper_id"]
            if not isinstance(paper_id, str) or not paper_id.strip():
                raise ValueError("empty paper id")
            state = json.loads(row["data"], parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
            if not isinstance(state, dict):
                raise ValueError("state is not an object")
        except (ValueError, TypeError, json.JSONDecodeError):
            result["invalid"] += 1
            continue
        owners.add(owner)
        valid.append((owner, paper_id, state, str(row["updated_at"])))
    result["valid"] = len(valid)
    result["owners"] = len(owners)
    return valid, result


def target_config(target: str, confirm_ref: str | None) -> tuple[str, str]:
    if target == "staging":
        try:
            from .staging_preflight import verify_non_production_staging_target
        except ImportError:
            from staging_preflight import verify_non_production_staging_target
        safety = verify_non_production_staging_target(require_allowlist=True, require_dsn=True)
        if not safety.get("verified_non_production"):
            raise RuntimeError(f"Staging target rejected: {safety['reason']}")
        dsn = os.getenv("TEST_POSTGRES_DSN", "").strip()
        test_url = os.getenv("TEST_SUPABASE_URL", "").strip()
        if STAGING_REF not in test_url or STAGING_REF not in f"{urlparse(dsn).hostname} {urlparse(dsn).username}":
            raise RuntimeError("Staging URL and TEST_POSTGRES_DSN must identify the approved staging project.")
        return dsn, STAGING_REF
    if target == "production":
        if os.getenv("RG_ALLOW_PRODUCTION_STATUS_IMPORT") != "1" or confirm_ref != PRODUCTION_REF:
            raise RuntimeError("Production import requires RG_ALLOW_PRODUCTION_STATUS_IMPORT=1 and the exact confirmed project ref.")
        dsn = os.getenv("SUPABASE_DB_URL", "").strip()
        parsed = urlparse(dsn)
        if parsed.scheme not in {"postgres", "postgresql"} or PRODUCTION_REF not in f"{parsed.hostname} {parsed.username}":
            raise RuntimeError("SUPABASE_DB_URL does not identify the explicitly confirmed production project.")
        return dsn, PRODUCTION_REF
    raise RuntimeError("Target must be staging or production.")


def run(args: argparse.Namespace) -> int:
    if not args.source.is_file():
        raise RuntimeError("SQLite source file does not exist.")
    rows, counts = load_source(args.source)
    print(json.dumps({"source_rows": counts["rows"], "valid_rows": counts["valid"], "invalid_rows": counts["invalid"], "distinct_owners": counts["owners"], "mode": "apply" if args.apply else "dry-run"}))
    if counts["invalid"]:
        raise RuntimeError("Import stopped: invalid source rows require manual review.")
    if args.offline_dry_run:
        if args.apply:
            raise RuntimeError("--offline-dry-run cannot be combined with --apply.")
        print(json.dumps({"target_checked": False, "source_validation": "passed", "imported": False}))
        return 0
    dsn, target_ref = target_config(args.target, args.confirm_production_project_ref)
    if args.apply and args.target == "production" and target_ref != PRODUCTION_REF:
        raise RuntimeError("Production reference mismatch.")
    try:
        import psycopg
        from psycopg.types.json import Jsonb
    except ImportError as exc:
        raise RuntimeError("Install backend requirements to use the PostgreSQL importer.") from exc
    with psycopg.connect(dsn, prepare_threshold=None) as conn:
        with conn.transaction():
            missing = conn.execute(
                "SELECT count(*) FROM (SELECT DISTINCT owner_id FROM unnest(%s::uuid[]) AS source(owner_id) "
                "EXCEPT SELECT id FROM auth.users) missing_owners",
                ([uuid.UUID(row[0]) for row in rows],),
            ).fetchone()[0]
            if missing:
                raise RuntimeError(f"Target is missing {missing} source owner record(s); import refused.")
            if args.apply:
                for owner, paper_id, state, updated_at in rows:
                    conn.execute(
                        "INSERT INTO app_private.paper_ingestion_runtime_state(owner_id,paper_id,state,updated_at) "
                        "VALUES(%s,%s,%s,%s::timestamptz) ON CONFLICT(owner_id,paper_id) DO UPDATE SET "
                        "state=excluded.state, updated_at=excluded.updated_at",
                        (uuid.UUID(owner), paper_id, Jsonb(state), updated_at),
                    )
            target_count = conn.execute(
                "SELECT count(*) FROM unnest(%s::uuid[], %s::text[]) AS source(owner_id,paper_id) "
                "JOIN app_private.paper_ingestion_runtime_state target USING(owner_id,paper_id)",
                ([uuid.UUID(row[0]) for row in rows], [row[1] for row in rows]),
            ).fetchone()[0]
            if args.apply and target_count != counts["valid"]:
                raise RuntimeError("Target row count is smaller than the validated source row count.")
    print(json.dumps({"target_project_ref": target_ref, "source_keys_already_present": target_count, "source_rows_validated": counts["valid"], "applied": bool(args.apply)}))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("data/researchgraph/status.sqlite3"))
    parser.add_argument("--target", choices=("staging", "production"), default="staging")
    parser.add_argument("--apply", action="store_true", help="Import rows; without this flag execution is read-only dry-run.")
    parser.add_argument("--offline-dry-run", action="store_true", help="Validate only the SQLite source without connecting to any database.")
    parser.add_argument("--confirm-production-project-ref")
    try:
        return run(parser.parse_args())
    except Exception as exc:
        print(f"Import refused: {exc.__class__.__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
