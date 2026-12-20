from __future__ import annotations

import ast
from pathlib import Path
import uuid

import pytest

from backend import auth, observability
from backend.postgres_vector_store import PgVectorStoreError, PostgresVectorCollection, _compile_where


def test_secret_redaction_covers_gemini_keys_and_postgres_dsns():
    raw = (
        "key=AIzaSyDummySecretKeyValue1234567890 "
        "dsn=postgresql://researchgraph_login:SuperSecretPass99@db.example.com:5432/postgres "
        "pg=postgres://admin:AnotherPass!@host:6543/db "
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig "
        "event=ok status=200"
    )
    scrubbed = observability.redact_sensitive_text(raw)
    assert "AIzaSyDummySecretKeyValue1234567890" not in scrubbed
    assert "SuperSecretPass99" not in scrubbed
    assert "AnotherPass!" not in scrubbed
    assert "eyJhbGciOiJIUzI1NiJ9.payload.sig" not in scrubbed
    assert "[REDACTED_GEMINI_KEY]" in scrubbed
    assert "event=ok status=200" in scrubbed


def test_pgvector_collection_rejects_unscoped_and_cross_owner_filters():
    col = PostgresVectorCollection(
        embedding_model="gemini-embedding-001",
        embedding_dimension=768,
        schema_version="8c3.v1",
    )
    vec = [0.01] * 768
    owner_a = str(uuid.uuid4())
    owner_b = str(uuid.uuid4())

    with pytest.raises(PgVectorStoreError):
        col.query(query_embeddings=[vec], n_results=5, where={"paper_uuid": str(uuid.uuid4())})
    with pytest.raises(PgVectorStoreError):
        col.query(
            query_embeddings=[vec],
            n_results=5,
            where={"$or": [{"owner_id": owner_a}, {"owner_id": owner_b}]},
        )
    with pytest.raises(PgVectorStoreError):
        col.get(where={"paper_uuid": str(uuid.uuid4())})
    with pytest.raises(PgVectorStoreError):
        col.delete(where={"paper_uuid": str(uuid.uuid4())})


def test_pgvector_rejects_wrong_dimension_and_unallowlisted_filter_fields():
    with pytest.raises(PgVectorStoreError):
        PostgresVectorCollection(
            embedding_model="gemini-embedding-001",
            embedding_dimension=1536,
            schema_version="8c3.v1",
        )
    with pytest.raises(PgVectorStoreError):
        _compile_where({"owner_id": str(uuid.uuid4()), "1=1; DROP TABLE papers;--": "x"})


def test_auth_rejects_empty_malformed_and_oversized_tokens(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    for bad in ("", "not-a-jwt", "a" * 20000):
        with pytest.raises(auth.InvalidAccessToken):
            auth.verify_access_token(bad)


def test_no_openai_or_chromadb_imports_in_active_backend_modules():
    backend_dir = Path(__file__).resolve().parent.parent
    forbidden = {"openai", "chromadb"}
    offenders: list[str] = []
    for py_file in sorted(backend_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in forbidden:
                        offenders.append(f"{py_file.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in forbidden:
                    offenders.append(f"{py_file.name}: from {node.module} import ...")
    assert offenders == []
