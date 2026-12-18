"""Select the ingestion-state adapter without silently downgrading production to SQLite."""
from __future__ import annotations

import os


class StatusStoreConfigurationError(RuntimeError):
    pass


def backend_kind() -> str:
    selected = os.getenv("INGESTION_STATUS_BACKEND", "").strip().lower()
    app_env = (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or os.getenv("RESEARCHGRAPH_ENV") or "").strip().lower()
    strict = app_env in {"production", "prod", "staging"} or os.getenv("RG_STRICT_CONFIG", "").strip().lower() in {"1", "true", "yes"}
    if strict:
        if selected and selected != "postgres":
            raise StatusStoreConfigurationError("Staging and production require INGESTION_STATUS_BACKEND=postgres.")
        if not os.getenv("SUPABASE_DB_URL", "").strip():
            raise StatusStoreConfigurationError("SUPABASE_DB_URL is required for the PostgreSQL ingestion status store.")
        return "postgres"
    if selected in {"postgres", "sqlite"}:
        if selected == "postgres" and not os.getenv("SUPABASE_DB_URL", "").strip():
            raise StatusStoreConfigurationError("SUPABASE_DB_URL is required for the PostgreSQL ingestion status store.")
        return selected
    if os.getenv("PYTEST_CURRENT_TEST") or app_env in {"test", "testing"}:
        return "sqlite"
    raise StatusStoreConfigurationError(
        "Set INGESTION_STATUS_BACKEND=sqlite for explicit local development, or configure PostgreSQL."
    )


def close_postgres_pool() -> None:
    try:
        from .postgres_status_store import close_pool
    except ImportError:
        from postgres_status_store import close_pool

    close_pool()


def open_postgres_pool() -> None:
    try:
        from .postgres_status_store import initialize_pool
    except ImportError:
        from postgres_status_store import initialize_pool
    initialize_pool()


def readonly_connection(db_path):
    if backend_kind() == "postgres":
        try:
            from .postgres_status_store import readonly_connection as open_postgres
        except ImportError:
            from postgres_status_store import readonly_connection as open_postgres

        return open_postgres()
    try:
        from .sqlite_status_store import readonly_connection as open_sqlite
    except ImportError:
        from sqlite_status_store import readonly_connection as open_sqlite

    return open_sqlite(db_path)


def write_transaction(db_path, ensure_schema):
    if backend_kind() == "postgres":
        try:
            from .postgres_status_store import write_transaction as open_postgres
        except ImportError:
            from postgres_status_store import write_transaction as open_postgres

        return open_postgres()
    try:
        from .sqlite_status_store import write_transaction as open_sqlite
    except ImportError:
        from sqlite_status_store import write_transaction as open_sqlite

    return open_sqlite(db_path)
