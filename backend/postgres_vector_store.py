"""Private Supabase pgvector adapter exposing the small collection API used by the RAG pipeline.

The adapter deliberately uses the existing psycopg status-store pool so ingestion state
and vector records share the same configured SUPABASE_DB_URL and runtime database role.
All query filters are compiled from a strict allowlist and values remain parameterized.
"""
from __future__ import annotations

import json
import math
import uuid
from typing import Any, Iterable, Sequence

try:
    from . import postgres_status_store as database
except ImportError:  # Supports backend-root execution: uvicorn main:app
    import postgres_status_store as database  # type: ignore[no-redef]


_TABLE = "app_private.paper_chunks"
_VECTOR_TYPE = "extensions.vector"


class PgVectorStoreError(RuntimeError):
    """Raised when vector data or database state violates the storage contract."""


_COLUMN_FIELDS = {
    "owner_id": ("owner_id", "uuid"),
    "paper_uuid": ("paper_uuid", "uuid"),
    "generation_id": ("generation_id", "text"),
    "generation_seq": ("generation_seq", "int"),
    "record_id": ("record_id", "text"),
    "chunk_id": ("chunk_id", "text"),
    "chunk_index": ("chunk_index", "int"),
    "embedding_model": ("embedding_model", "text"),
    "embedding_dimension": ("embedding_dimension", "int"),
    "chunker_version": ("chunker_version", "text"),
}
_JSON_FIELDS = {
    "paper_id",
    "source_type",
    "content_hash",
    "content_fingerprint",
    "text_fingerprint",
    "metadata_fingerprint",
    "external_id",
    "source_url",
    "title",
    "doi",
    "page",
    "section",
    "access_type",
}


def _vector_literal(values: Sequence[float], expected_dimension: int) -> str:
    if len(values) != expected_dimension:
        raise PgVectorStoreError(
            f"Embedding dimension mismatch: expected {expected_dimension}, received {len(values)}."
        )
    parts: list[str] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise PgVectorStoreError("Embedding vectors must contain only finite numeric values.")
        number = float(value)
        if not math.isfinite(number):
            raise PgVectorStoreError("Embedding vectors must contain only finite numeric values.")
        parts.append(format(number, ".17g"))
    return "[" + ",".join(parts) + "]"


def _parse_vector(raw: Any) -> list[float]:
    if isinstance(raw, list):
        values = raw
    else:
        try:
            values = json.loads(str(raw))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise PgVectorStoreError("PostgreSQL returned an invalid vector representation.") from exc
    if not isinstance(values, list):
        raise PgVectorStoreError("PostgreSQL returned an invalid vector representation.")
    result: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise PgVectorStoreError("PostgreSQL returned a non-finite embedding value.")
        result.append(float(value))
    return result


def _owner_values(where: Any) -> set[str]:
    if not isinstance(where, dict):
        return set()
    values: set[str] = set()
    if "owner_id" in where:
        raw = where["owner_id"]
        if isinstance(raw, dict):
            if set(raw) != {"$eq"}:
                raise PgVectorStoreError("Owner filters only support equality.")
            raw = raw["$eq"]
        if raw is not None:
            values.add(str(raw))
    for key in ("$and", "$or"):
        children = where.get(key)
        if children is not None:
            if not isinstance(children, list) or not children:
                raise PgVectorStoreError(f"Vector filter '{key}' must contain a non-empty list.")
            for child in children:
                values.update(_owner_values(child))
    return values


def _has_owner_guard(where: Any, owner_id: str) -> bool:
    if not isinstance(where, dict):
        return False
    if where.get("owner_id") == owner_id:
        return True
    if "$and" in where:
        children = where["$and"]
        return isinstance(children, list) and any(_has_owner_guard(child, owner_id) for child in children)
    if "$or" in where:
        children = where["$or"]
        return isinstance(children, list) and bool(children) and all(
            _has_owner_guard(child, owner_id) for child in children
        )
    return False


def _owner_is_guaranteed(where: Any, owner_id: str) -> bool:
    if not owner_id:
        return False
    values = _owner_values(where)
    return values == {owner_id} and _has_owner_guard(where, owner_id)


def _compile_where(where: dict[str, Any]) -> tuple[str, list[Any]]:
    """Compile the equality/$and/$or subset used by the pipeline; reject all other operators."""
    if not isinstance(where, dict) or not where:
        raise PgVectorStoreError("A non-empty owner-scoped vector filter is required.")

    clauses: list[str] = []
    params: list[Any] = []

    for key, expected in where.items():
        if key in {"$and", "$or"}:
            if not isinstance(expected, list) or not expected:
                raise PgVectorStoreError(f"Vector filter '{key}' must contain a non-empty list.")
            compiled = [_compile_where(item) for item in expected]
            joiner = " AND " if key == "$and" else " OR "
            clauses.append("(" + joiner.join(f"({sql})" for sql, _ in compiled) + ")")
            for _, child_params in compiled:
                params.extend(child_params)
            continue

        if key in _COLUMN_FIELDS:
            column, kind = _COLUMN_FIELDS[key]
            expression = column
        elif key in _JSON_FIELDS:
            expression = f"metadata ->> '{key}'"
            kind = "text"
        else:
            raise PgVectorStoreError(f"Unsupported vector metadata filter field: {key}")

        if isinstance(expected, dict):
            if set(expected) != {"$eq"}:
                raise PgVectorStoreError(f"Unsupported operator for vector filter field: {key}")
            expected = expected["$eq"]

        if expected is None:
            clauses.append(f"{expression} IS NULL")
            continue

        if kind == "uuid":
            clauses.append(f"{expression} = %s::uuid")
        elif kind == "int":
            clauses.append(f"{expression} = %s")
            try:
                expected = int(expected)
            except (TypeError, ValueError) as exc:
                raise PgVectorStoreError(f"Vector filter field '{key}' must be an integer.") from exc
        else:
            clauses.append(f"{expression} = %s")
            expected = str(expected)
        params.append(expected)

    if not clauses:
        raise PgVectorStoreError("Vector filter did not contain any conditions.")
    return " AND ".join(clauses), params


class PostgresVectorCollection:
    """Chroma-compatible adapter backed by app_private.paper_chunks and pgvector."""

    def __init__(self, *, embedding_model: str, embedding_dimension: int, schema_version: str) -> None:
        if embedding_dimension != 768:
            raise PgVectorStoreError(
                "The configured Gemini embedding dimension must be 768 to match app_private.paper_chunks."
            )
        if not embedding_model.strip():
            raise PgVectorStoreError("GEMINI_EMBEDDING_MODEL must be configured.")
        self.embedding_model = embedding_model.strip()
        self.embedding_dimension = embedding_dimension
        self.schema_version = schema_version
        self.name = "app_private.paper_chunks"
        self.metadata = {
            "hnsw:space": "cosine",
            "rg:embedding_model": self.embedding_model,
            "rg:embedding_dimension": self.embedding_dimension,
            "rg:schema_version": self.schema_version,
            "rg:storage_backend": "supabase_pgvector",
        }

    @staticmethod
    def _required_meta(meta: Any, field: str) -> Any:
        value = meta.get(field) if isinstance(meta, dict) else None
        if value is None or (isinstance(value, str) and not value.strip()):
            raise PgVectorStoreError(f"Vector chunk metadata requires '{field}'.")
        return value

    def upsert(
        self,
        *,
        ids: Sequence[str],
        documents: Sequence[str],
        metadatas: Sequence[dict[str, Any]],
        embeddings: Sequence[Sequence[float]],
        expected_job_id: str | None = None,
    ) -> None:
        lengths = {len(ids), len(documents), len(metadatas), len(embeddings)}
        if len(lengths) != 1:
            raise PgVectorStoreError("Vector upsert arrays must have identical lengths.")
        if not ids:
            return

        statement = (
            f"INSERT INTO {_TABLE} ("
            "owner_id, paper_uuid, generation_id, generation_seq, record_id, chunk_id, "
            "chunk_index, content, embedding, embedding_model, embedding_dimension, chunker_version, "
            "content_fingerprint, text_fingerprint, metadata_fingerprint, metadata"
            ") VALUES ("
            "%s::uuid, %s::uuid, %s, %s, %s, %s, %s, %s, %s::extensions.vector, "
            "%s, %s, %s, %s, %s, %s, %s::jsonb"
            ") ON CONFLICT (owner_id, paper_uuid, generation_id, chunk_id) DO UPDATE SET "
            "record_id = EXCLUDED.record_id, chunk_index = EXCLUDED.chunk_index, "
            "content = EXCLUDED.content, embedding = EXCLUDED.embedding, "
            "embedding_model = EXCLUDED.embedding_model, embedding_dimension = EXCLUDED.embedding_dimension, "
            "chunker_version = EXCLUDED.chunker_version, content_fingerprint = EXCLUDED.content_fingerprint, "
            "text_fingerprint = EXCLUDED.text_fingerprint, metadata_fingerprint = EXCLUDED.metadata_fingerprint, "
            "metadata = EXCLUDED.metadata"
        )

        prepared: list[tuple[Any, ...]] = []
        for record_id, document, raw_meta, raw_embedding in zip(ids, documents, metadatas, embeddings):
            if not isinstance(record_id, str) or not record_id.strip():
                raise PgVectorStoreError("Every vector chunk requires a non-empty record ID.")
            if not isinstance(document, str) or not document.strip():
                raise PgVectorStoreError("Every vector chunk requires non-empty text content.")
            if not isinstance(raw_meta, dict):
                raise PgVectorStoreError("Every vector chunk requires metadata.")
            meta = dict(raw_meta)
            owner_id = str(self._required_meta(meta, "owner_id"))
            paper_uuid = str(self._required_meta(meta, "paper_uuid"))
            try:
                uuid.UUID(owner_id)
                uuid.UUID(paper_uuid)
            except ValueError as exc:
                raise PgVectorStoreError("Vector chunk owner_id and paper_uuid must be UUIDs.") from exc

            generation_id = str(self._required_meta(meta, "generation_id"))
            generation_seq = self._required_meta(meta, "generation_seq")
            chunk_id = str(self._required_meta(meta, "chunk_id"))
            chunk_index = self._required_meta(meta, "chunk_index")
            if isinstance(generation_seq, bool) or not isinstance(generation_seq, int) or generation_seq < 1:
                raise PgVectorStoreError("Vector generation_seq must be a positive integer.")
            if isinstance(chunk_index, bool) or not isinstance(chunk_index, int) or chunk_index < 0:
                raise PgVectorStoreError("Vector chunk_index must be a non-negative integer.")

            model = str(self._required_meta(meta, "embedding_model"))
            dimension = self._required_meta(meta, "embedding_dimension")
            if model != self.embedding_model or dimension != self.embedding_dimension:
                raise PgVectorStoreError("Chunk embedding model or dimension does not match the active vector store.")
            chunker_version = str(self._required_meta(meta, "chunker_version"))
            content_fingerprint = str(self._required_meta(meta, "content_fingerprint"))
            text_fingerprint = str(self._required_meta(meta, "text_fingerprint"))
            metadata_fingerprint = str(self._required_meta(meta, "metadata_fingerprint"))
            vector = _vector_literal(raw_embedding, self.embedding_dimension)
            metadata_json = json.dumps(meta, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            prepared.append((
                owner_id, paper_uuid, generation_id, generation_seq, record_id, chunk_id,
                chunk_index, document, vector, model, dimension, chunker_version,
                content_fingerprint, text_fingerprint, metadata_fingerprint, metadata_json,
            ))

        with database.write_transaction() as connection:
            # The finalizer takes the same advisory and status-row locks before
            # counting vectors and deleting the paper. Keep them until commit.
            scopes = sorted({(row[0], row[1], row[2]) for row in prepared})
            for scope_owner, scope_paper, scope_gen in scopes:
                if hasattr(connection, "lock_keys"):
                    connection.lock_keys(scope_owner, [scope_paper])
                found = connection.execute(
                    "SELECT state FROM app_private.paper_ingestion_runtime_state "
                    "WHERE owner_id = %s::uuid AND paper_id = %s FOR UPDATE",
                    (scope_owner, scope_paper),
                ).fetchone()
                if found is None:
                    if expected_job_id:
                        raise PgVectorStoreError("Ingestion job status is missing for vector write.")
                    continue
                raw = found["state"] if isinstance(found, dict) else found[0]
                state = json.loads(raw) if isinstance(raw, str) else dict(raw)
                if state.get("evaluation_cleanup_job_id"):
                    raise PgVectorStoreError("Evaluation cleanup has fenced vector writes for this paper.")
                if expected_job_id:
                    pending = state.get("pending_vector_generations") or []
                    if (
                        state.get("job_id") != expected_job_id
                        or state.get("active_pending_vector_generation_id") != scope_gen
                        or not any(
                            isinstance(item, dict)
                            and item.get("generation_id") == scope_gen
                            and item.get("job_id") == expected_job_id
                            for item in pending
                        )
                    ):
                        raise PgVectorStoreError("Vector generation is not owned by the active ingestion job.")
            if hasattr(connection, "executemany") and len(prepared) > 1:
                connection.executemany(statement, prepared)
            else:
                for row in prepared:
                    connection.execute(statement, row)

    def upsert_for_job(
        self, *, expected_job_id: str, ids: Sequence[str], documents: Sequence[str],
        metadatas: Sequence[dict[str, Any]], embeddings: Sequence[Sequence[float]],
    ) -> None:
        if not str(expected_job_id or "").strip():
            raise PgVectorStoreError("An ingestion job ID is required for fenced vector writes.")
        self.upsert(
            ids=ids, documents=documents, metadatas=metadatas, embeddings=embeddings,
            expected_job_id=expected_job_id,
        )

    def query(
        self,
        *,
        query_embeddings: Sequence[Sequence[float]],
        n_results: int,
        where: dict[str, Any],
        include: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        if not query_embeddings:
            return {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}
        owners = _owner_values(where)
        owner_id = next(iter(owners)) if len(owners) == 1 else ""
        if not _owner_is_guaranteed(where, owner_id) or not owner_id:
            raise PgVectorStoreError("Dense vector retrieval must be scoped to the authenticated owner.")
        vector = _vector_literal(query_embeddings[0], self.embedding_dimension)
        filter_sql, params = _compile_where(where)
        limit = max(1, min(int(n_results), 500))
        sql = (
            f"SELECT record_id, content, metadata, "
            f"(embedding OPERATOR(extensions.<=>) %s::{_VECTOR_TYPE}(768)) AS distance "
            f"FROM {_TABLE} WHERE ({filter_sql}) AND embedding_model = %s "
            "AND embedding_dimension = %s "
            f"ORDER BY embedding OPERATOR(extensions.<=>) %s::{_VECTOR_TYPE}(768), chunk_index ASC, record_id ASC LIMIT %s"
        )
        query_params = [vector, *params, self.embedding_model, self.embedding_dimension, vector, limit]
        with database.readonly_connection() as connection:
            rows = connection.execute(sql, tuple(query_params)).fetchall()

        ids = [row["record_id"] for row in rows]
        documents = [row["content"] for row in rows]
        metadatas = [row["metadata"] for row in rows]
        distances = [float(row["distance"]) for row in rows]
        return {
            "ids": [ids],
            "documents": [documents],
            "metadatas": [metadatas],
            "distances": [distances],
        }

    def get(
        self,
        *,
        where: dict[str, Any],
        limit: int | None = None,
        offset: int = 0,
        include: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        owners = _owner_values(where)
        owner_id = next(iter(owners)) if len(owners) == 1 else ""
        if not _owner_is_guaranteed(where, owner_id) or not owner_id:
            raise PgVectorStoreError("Vector reads must be scoped to the authenticated owner.")
        filter_sql, params = _compile_where(where)
        filter_sql = f"({filter_sql}) AND embedding_model = %s AND embedding_dimension = %s"
        params.extend([self.embedding_model, self.embedding_dimension])
        safe_limit = max(1, min(int(limit if limit is not None else 100), 5000))
        safe_offset = max(0, int(offset))
        requested = set(include or ("documents", "metadatas"))
        fields = ["record_id"]
        if "documents" in requested:
            fields.append("content")
        if "metadatas" in requested:
            fields.append("metadata")
        if "embeddings" in requested:
            fields.append("embedding::text AS embedding_text")
        sql = (
            f"SELECT {', '.join(fields)} FROM {_TABLE} WHERE ({filter_sql}) "
            "ORDER BY chunk_index ASC, record_id ASC LIMIT %s OFFSET %s"
        )
        with database.readonly_connection() as connection:
            rows = connection.execute(sql, tuple([*params, safe_limit, safe_offset])).fetchall()

        result: dict[str, Any] = {"ids": [row["record_id"] for row in rows]}
        if "documents" in requested:
            result["documents"] = [row["content"] for row in rows]
        if "metadatas" in requested:
            result["metadatas"] = [row["metadata"] for row in rows]
        if "embeddings" in requested:
            result["embeddings"] = [_parse_vector(row["embedding_text"]) for row in rows]
        return result

    def delete(self, *, where: dict[str, Any]) -> None:
        owners = _owner_values(where)
        owner_id = next(iter(owners)) if len(owners) == 1 else ""
        if not _owner_is_guaranteed(where, owner_id) or not owner_id:
            raise PgVectorStoreError("Vector deletion must be scoped to the authenticated owner.")
        filter_sql, params = _compile_where(where)
        with database.write_transaction() as connection:
            connection.execute(f"DELETE FROM {_TABLE} WHERE ({filter_sql})", tuple(params))

    def count_paper_rows(self, owner_id: str, paper_uuid: str) -> int:
        """Count every row for one owner/paper, independent of model or generation."""
        try:
            owner = str(uuid.UUID(owner_id))
            paper = str(uuid.UUID(paper_uuid))
        except (TypeError, ValueError, AttributeError) as exc:
            raise PgVectorStoreError("A valid owner and paper UUID are required.") from exc
        with database.readonly_connection() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) AS total FROM {_TABLE} "
                "WHERE owner_id = %s::uuid AND paper_uuid = %s::uuid",
                (owner, paper),
            ).fetchone()
        if row is None:
            raise PgVectorStoreError("Vector row count did not return a result.")
        return int(row["total"] if isinstance(row, dict) else row[0])

    def count(self) -> int:
        with database.readonly_connection() as connection:
            row = connection.execute(f"SELECT count(*) AS total FROM {_TABLE}").fetchone()
        return int(row["total"])

    def heartbeat(self) -> None:
        with database.readonly_connection() as connection:
            row = connection.execute(
                "SELECT "
                "(SELECT extversion FROM pg_extension WHERE extname = 'vector') AS vector_version, "
                "to_regclass('app_private.paper_chunks')::text AS chunks_table, "
                "(SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid = 'app_private.paper_chunks'::regclass AND attname = 'embedding' "
                "AND NOT attisdropped) AS embedding_type"
            ).fetchone()
            if not row or not row["vector_version"] or not row["chunks_table"]:
                raise PgVectorStoreError(
                    "Supabase pgvector is not ready. Apply the pgvector extension and paper_chunks schema migration."
                )
            if row["embedding_type"] != "vector(768)":
                raise PgVectorStoreError(
                    f"Supabase paper_chunks embedding type is {row['embedding_type']!r}; expected vector(768)."
                )
            privilege = connection.execute(
                "SELECT has_table_privilege(current_user, 'app_private.paper_chunks', 'SELECT') "
                "AS can_select, has_schema_privilege(current_user, 'app_private', 'USAGE') "
                "AS can_use_schema"
            ).fetchone()
            # A bounded read exercises the real runtime connection without scanning the full vector table.
            connection.execute(
                "SELECT 1 FROM app_private.paper_chunks LIMIT 1"
            ).fetchone()
        if not privilege or not privilege["can_select"] or not privilege["can_use_schema"]:
            raise PgVectorStoreError(
                "The configured database login lacks the required app_private.paper_chunks permissions."
            )
