"""Staging validation for the pgvector readiness hotfix."""
from contextlib import contextmanager
import hashlib
import json
import os
import re

import pytest

from backend import postgres_status_store, staging_preflight
from backend.postgres_vector_store import PostgresVectorCollection

from .conftest import strict_live_tests_enabled


@pytest.mark.parametrize(
    ("uri", "expected", "valid"),
    [
        ("neo4j+s://STAGING.databases.neo4j.io", "staging.DATABASES.neo4j.io", True),
        ("bolt+s://staging.databases.neo4j.io:7687", "staging.databases.neo4j.io", True),
        ("", "staging.databases.neo4j.io", False),
        ("neo4j+s://staging.databases.neo4j.io", "", False),
        ("neo4j+s://staging.databases.neo4j.io", "https://staging.databases.neo4j.io", False),
        ("neo4j+s://staging.databases.neo4j.io.evil.test", "staging.databases.neo4j.io", False),
        ("neo4j+s://0caf03ef.databases.neo4j.io", "0CAF03EF.databases.neo4j.io", False),
        ("neo4j+s://staging.databases.neo4j.io:invalid", "staging.databases.neo4j.io", False),
        ("neo4j+s://[invalid", "staging.databases.neo4j.io", False),
        ("neo4j+s://staging.databases.neo4j.io@elsewhere.test", "staging.databases.neo4j.io", False),
    ],
)
def test_exact_staging_neo4j_host(monkeypatch, uri, expected, valid):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("TEST_NEO4J_URI", uri)
    monkeypatch.setenv("TEST_NEO4J_EXPECTED_HOST", expected)
    assert staging_preflight.verify_staging_neo4j_target() is valid


_REF = "eeipjpnxbqjbgmqlxpxp"


@pytest.mark.parametrize(
    ("dsn", "valid"),
    [
        (f"postgresql://runtime@db.{_REF}.supabase.co/postgres", True),
        (f"postgresql://runtime.{_REF}@aws-0-region.pooler.supabase.com/postgres", True),
        (f"postgresql://runtime.{_REF}@db.uhwsbovuzmwvbgrynfiy.supabase.co/postgres", False),
        (f"postgresql://runtime@db.{_REF}.supabase.co/postgres?hostaddr=192.0.2.1", False),
        (f"postgresql://runtime@db.{_REF}.supabase.co/postgres?host=other.test", False),
        (f"postgresql://runtime.{_REF}@elsewhere.test/postgres", False),
    ],
)
def test_dedicated_staging_postgres_target(monkeypatch, dsn, valid):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("RG_STAGING_CONFIRMED", "1")
    monkeypatch.setenv("RG_STAGING_PROJECT_ALLOWLIST", _REF)
    monkeypatch.setenv("TEST_SUPABASE_URL", f"https://{_REF}.supabase.co")
    monkeypatch.setenv("TEST_POSTGRES_DSN", dsn)
    for name in ("SUPABASE_URL", "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"):
        monkeypatch.delenv(name, raising=False)
    assert staging_preflight.verify_dedicated_staging_postgres_target() is valid


@pytest.mark.skipif(
    not os.getenv("TEST_POSTGRES_DSN", "").strip() and not strict_live_tests_enabled(),
    reason="Dedicated non-production TEST_POSTGRES_DSN is not configured.",
)
def test_live_staging_pgvector_hotfix_heartbeat(monkeypatch, capsys):
    """Run the actual hotfix heartbeat with the production-shaped search path on staging."""
    assert staging_preflight.verify_dedicated_staging_postgres_target(), "Unverified staging PostgreSQL target."
    from psycopg import Error

    monkeypatch.setenv("SUPABASE_DB_URL", os.environ["TEST_POSTGRES_DSN"].strip())
    collection = PostgresVectorCollection(
        embedding_model="gemini-embedding-001",
        embedding_dimension=768,
        schema_version="supabase-pgvector-v1",
    )
    original_readonly_connection = postgres_status_store.readonly_connection

    @contextmanager
    def production_shaped_staging_read():
        with original_readonly_connection() as connection:
            connection.execute("SET TRANSACTION READ ONLY")
            connection.execute('SET LOCAL search_path TO "$user", public')
            yield connection

    try:
        with original_readonly_connection() as connection:
            connection.execute("SET TRANSACTION READ ONLY")
            runtime = connection.execute(
                "SELECT current_user AS runtime_role, current_schemas(false) AS search_path, "
                "pg_has_role(current_user, 'researchgraph_runtime', 'MEMBER') AND "
                "NOT rolsuper AND NOT rolbypassrls AS is_runtime_login "
                "FROM pg_roles WHERE rolname = current_user"
            ).fetchone()
            assert runtime and runtime["is_runtime_login"] is True, "Staging connection must use the restricted runtime role."
        with production_shaped_staging_read() as connection:
            layout = connection.execute(
                "SELECT atttypid = to_regtype('extensions.vector') AS canonical_type, "
                "atttypmod AS embedding_dimension, format_type(atttypid, atttypmod) AS embedding_type "
                "FROM pg_attribute WHERE attrelid = to_regclass('app_private.paper_chunks') "
                "AND attname = 'embedding' AND NOT attisdropped"
            ).fetchone()
            assert layout and layout["canonical_type"] is True
            assert layout["embedding_dimension"] == 768
            assert layout["embedding_type"] == "extensions.vector(768)"

        monkeypatch.setattr(postgres_status_store, "readonly_connection", production_shaped_staging_read)
        collection.heartbeat()
        with capsys.disabled():
            known_schemas = {"public", "extensions", "app_private", "pg_catalog"}
            print(json.dumps({
                "staging_project": _REF,
                "runtime_role_fingerprint": hashlib.sha256(runtime["runtime_role"].encode()).hexdigest()[:12],
                "runtime_search_path": [schema if schema in known_schemas else "<other>" for schema in runtime["search_path"]],
                "probe_search_path": ['"$user"', "public"],
                "embedding_type": "extensions.vector(768)",
                "heartbeat": "passed",
            }))
    except Error as exc:
        sqlstate = exc.sqlstate if re.fullmatch(r"[A-Z0-9]{5}", exc.sqlstate or "") else "unavailable"
        pytest.fail(f"Staging PostgreSQL heartbeat failed ({type(exc).__name__}, SQLSTATE {sqlstate}).", pytrace=False)
    finally:
        postgres_status_store.close_pool()
