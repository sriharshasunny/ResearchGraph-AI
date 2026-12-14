"""Centralized configuration loading, validation, and secret redaction for ResearchGraph AI."""
from __future__ import annotations

from dataclasses import dataclass
import os
from urllib.parse import urlparse


class ConfigurationError(RuntimeError):
    """Raised when required backend environment configuration is missing or invalid."""


_VALID_APP_ENVS = {"development", "dev", "local", "test", "testing", "staging", "production", "prod"}
_STRICT_ENVS = {"staging", "production", "prod"}


def normalize_app_env(raw: str | None = None) -> str:
    val = (
        raw
        if raw is not None
        else (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or os.getenv("RESEARCHGRAPH_ENV") or "")
    ).strip().lower()
    if not val:
        if os.getenv("PYTEST_CURRENT_TEST"):
            return "test"
        return "development"
    if val in {"dev", "local"}:
        return "development"
    if val == "testing":
        return "test"
    if val == "prod":
        return "production"
    if val not in _VALID_APP_ENVS:
        raise ConfigurationError(f"Unsupported APP_ENV '{val}'. Use development, test, staging, or production.")
    return val


def _parse_int_env(name: str, default: int, *, minimum: int, maximum: int | None = None) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a valid integer.") from exc
    if parsed < minimum or (maximum is not None and parsed > maximum):
        upper = str(maximum) if maximum is not None else "unbounded"
        raise ConfigurationError(f"{name} must be between {minimum} and {upper}.")
    return parsed


def _parse_float_env(name: str, default: float, *, minimum: float, maximum: float | None = None) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = float(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a valid number.") from exc
    if parsed < minimum or (maximum is not None and parsed > maximum):
        upper = str(maximum) if maximum is not None else "unbounded"
        raise ConfigurationError(f"{name} must be between {minimum} and {upper}.")
    return parsed


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


@dataclass(frozen=True, slots=True)
class AppSettings:
    app_env: str
    supabase_url: str
    supabase_publishable_key: str
    supabase_private_bucket: str
    cors_origins: tuple[str, ...]
    llm_base_url: str
    llm_model: str
    embedding_model: str
    embedding_dimension: int | None
    has_llm_key: bool
    has_embedding_key: bool
    chroma_api_key_set: bool
    chroma_tenant_set: bool
    chroma_database_set: bool
    chroma_host: str
    chroma_port: int
    chroma_ssl: bool
    chroma_collection: str
    data_dir: str
    neo4j_uri: str
    neo4j_username_set: bool
    neo4j_password_set: bool
    neo4j_database: str
    neo4j_required: bool
    neo4j_connection_timeout_seconds: float
    neo4j_query_timeout_seconds: float
    max_pdf_bytes: int
    max_pdf_pages: int
    max_pdf_extracted_chars: int
    rag_chunk_chars: int
    rag_chunk_overlap_chars: int
    rag_max_cosine_distance: float
    rag_retrieval_mode: str
    rag_max_context_chars: int
    rate_limit_enabled: bool
    rate_limit_window_seconds: int
    rate_limit_upload_per_window: int
    rate_limit_heavy_per_window: int
    rate_limit_query_per_window: int
    max_concurrent_heavy_requests: int
    operator_user_ids: tuple[str, ...] = ()
    smoke_ai_max_tokens: int = 16
    smoke_ai_global_per_window: int = 10
    private_uploads_required: bool = False
    chroma_readiness_timeout_seconds: float = 5.0


def _parse_operator_user_ids() -> tuple[str, ...]:
    raw = os.getenv("RG_OPERATOR_USER_IDS", "")
    ids: list[str] = []
    for item in raw.split(","):
        cleaned = item.strip().lower()
        if cleaned and cleaned not in ids:
            ids.append(cleaned)
    return tuple(ids)


def load_settings() -> AppSettings:
    app_env = normalize_app_env()
    cors_env = os.getenv("CORS_ORIGINS")
    if cors_env is None:
        cors_raw = "" if app_env in _STRICT_ENVS else "http://localhost:5173,http://127.0.0.1:5173"
    else:
        cors_raw = cors_env
    cors_origins = tuple(origin.strip().rstrip("/") for origin in cors_raw.split(",") if origin.strip())
    emb_dim_raw = os.getenv("EMBEDDING_DIMENSION", "").strip()
    emb_dim = _parse_int_env("EMBEDDING_DIMENSION", 0, minimum=1, maximum=16384) if emb_dim_raw else None
    neo4j_required_raw = os.getenv("NEO4J_REQUIRED", "").strip()
    neo4j_required = (
        _parse_bool_env("NEO4J_REQUIRED", app_env in _STRICT_ENVS)
        if neo4j_required_raw
        else (app_env in _STRICT_ENVS)
    )

    return AppSettings(
        app_env=app_env,
        supabase_url=os.getenv("SUPABASE_URL", "").strip().rstrip("/"),
        supabase_publishable_key=os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip(),
        supabase_private_bucket=os.getenv("SUPABASE_PRIVATE_BUCKET", "research-papers").strip() or "research-papers",
        cors_origins=cors_origins,
        llm_base_url=(os.getenv("LLM_BASE_URL", "").strip() or "https://api.openai.com/v1").rstrip("/"),
        llm_model=os.getenv("LLM_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
        embedding_model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small").strip() or "text-embedding-3-small",
        embedding_dimension=emb_dim,
        has_llm_key=bool(os.getenv("LLM_API_KEY", "").strip() or os.getenv("OPENAI_API_KEY", "").strip()),
        has_embedding_key=bool(
            os.getenv("EMBEDDING_API_KEY", "").strip()
            or os.getenv("LLM_API_KEY", "").strip()
            or os.getenv("OPENAI_API_KEY", "").strip()
        ),
        chroma_api_key_set=bool(os.getenv("CHROMA_API_KEY", "").strip()),
        chroma_tenant_set=bool(os.getenv("CHROMA_TENANT", "").strip()),
        chroma_database_set=bool(os.getenv("CHROMA_DATABASE", "").strip()),
        chroma_host=os.getenv("CHROMA_HOST", "").strip(),
        chroma_port=_parse_int_env("CHROMA_PORT", 8000, minimum=1, maximum=65535),
        chroma_ssl=_parse_bool_env("CHROMA_SSL", True),
        chroma_collection=os.getenv("CHROMA_COLLECTION", "researchgraph_public").strip() or "researchgraph_public",
        data_dir=os.getenv("RESEARCHGRAPH_DATA_DIR", "./data/researchgraph").strip() or "./data/researchgraph",
        neo4j_uri=os.getenv("NEO4J_URI", "").strip(),
        neo4j_username_set=bool(os.getenv("NEO4J_USERNAME", "").strip()),
        neo4j_password_set=bool(os.getenv("NEO4J_PASSWORD", "").strip()),
        neo4j_database=os.getenv("NEO4J_DATABASE", "neo4j").strip() or "neo4j",
        neo4j_required=neo4j_required,
        neo4j_connection_timeout_seconds=_parse_float_env("NEO4J_CONNECTION_TIMEOUT_SECONDS", 8.0, minimum=1.0, maximum=60.0),
        neo4j_query_timeout_seconds=_parse_float_env("NEO4J_QUERY_TIMEOUT_SECONDS", 15.0, minimum=1.0, maximum=120.0),
        max_pdf_bytes=_parse_int_env("MAX_PDF_BYTES", 40 * 1024 * 1024, minimum=1024, maximum=250 * 1024 * 1024),
        max_pdf_pages=_parse_int_env("MAX_PDF_PAGES", 250, minimum=1, maximum=2000),
        max_pdf_extracted_chars=_parse_int_env("MAX_PDF_EXTRACTED_CHARS", 1_500_000, minimum=1000, maximum=10_000_000),
        rag_chunk_chars=_parse_int_env("RAG_CHUNK_CHARS", 1800, minimum=200, maximum=16000),
        rag_chunk_overlap_chars=_parse_int_env("RAG_CHUNK_OVERLAP_CHARS", 240, minimum=0, maximum=4000),
        rag_max_cosine_distance=_parse_float_env("RAG_MAX_COSINE_DISTANCE", 0.65, minimum=0.05, maximum=2.0),
        rag_retrieval_mode=(os.getenv("RAG_RETRIEVAL_MODE", "hybrid").strip().lower() or "hybrid"),
        rag_max_context_chars=_parse_int_env("RAG_MAX_CONTEXT_CHARS", 12000, minimum=1200, maximum=120000),
        rate_limit_enabled=_parse_bool_env("RATE_LIMIT_ENABLED", app_env != "test"),
        rate_limit_window_seconds=_parse_int_env("RATE_LIMIT_WINDOW_SECONDS", 60, minimum=5, maximum=3600),
        rate_limit_upload_per_window=_parse_int_env("RATE_LIMIT_UPLOAD_PER_WINDOW", 12, minimum=1, maximum=500),
        rate_limit_heavy_per_window=_parse_int_env("RATE_LIMIT_HEAVY_PER_WINDOW", 30, minimum=1, maximum=1000),
        rate_limit_query_per_window=_parse_int_env("RATE_LIMIT_QUERY_PER_WINDOW", 60, minimum=1, maximum=2000),
        max_concurrent_heavy_requests=_parse_int_env("RG_MAX_CONCURRENT_HEAVY_REQUESTS", 12, minimum=1, maximum=256),
        operator_user_ids=_parse_operator_user_ids(),
        smoke_ai_max_tokens=_parse_int_env("RG_SMOKE_AI_MAX_TOKENS", 16, minimum=1, maximum=32),
        smoke_ai_global_per_window=_parse_int_env("RG_SMOKE_AI_GLOBAL_LIMIT", 10, minimum=1, maximum=100),
        private_uploads_required=_parse_bool_env("PRIVATE_UPLOADS_REQUIRED", False),
        chroma_readiness_timeout_seconds=_parse_float_env(
            "RG_CHROMA_READINESS_TIMEOUT_SECONDS", 5.0, minimum=0.1, maximum=30.0
        ),
    )


def validate_runtime_configuration(settings: AppSettings | None = None) -> AppSettings:
    """Validate configuration invariants; fail closed on unsafe or missing staging/production config."""
    cfg = settings or load_settings()

    if cfg.rag_chunk_overlap_chars >= cfg.rag_chunk_chars:
        raise ConfigurationError("RAG_CHUNK_OVERLAP_CHARS must be strictly smaller than RAG_CHUNK_CHARS.")

    if cfg.rag_retrieval_mode not in {"dense", "hybrid"}:
        raise ConfigurationError("RAG_RETRIEVAL_MODE must be either 'dense' or 'hybrid'.")

    chroma_cloud_flags = (cfg.chroma_api_key_set, cfg.chroma_tenant_set, cfg.chroma_database_set)
    if any(chroma_cloud_flags) and not all(chroma_cloud_flags):
        raise ConfigurationError("Chroma Cloud requires CHROMA_API_KEY, CHROMA_TENANT, and CHROMA_DATABASE together.")

    neo4j_flags = (bool(cfg.neo4j_uri), cfg.neo4j_username_set, cfg.neo4j_password_set)
    if any(neo4j_flags) and not all(neo4j_flags):
        raise ConfigurationError("Neo4j requires NEO4J_URI, NEO4J_USERNAME, and NEO4J_PASSWORD together.")

    parsed_llm = urlparse(cfg.llm_base_url)
    if parsed_llm.scheme not in {"https", "http"} or not parsed_llm.netloc:
        raise ConfigurationError("LLM_BASE_URL must be a valid HTTP/HTTPS base URL.")

    strict = cfg.app_env in _STRICT_ENVS or _parse_bool_env("RG_STRICT_CONFIG", False)
    if strict:
        if not cfg.supabase_url:
            raise ConfigurationError("SUPABASE_URL is required in staging/production.")
        parsed_sb = urlparse(cfg.supabase_url)
        if parsed_sb.scheme != "https" or not parsed_sb.netloc:
            raise ConfigurationError("SUPABASE_URL must be a valid HTTPS URL in staging/production.")
        if not cfg.supabase_publishable_key:
            raise ConfigurationError("SUPABASE_PUBLISHABLE_KEY is required in staging/production.")
        if not cfg.cors_origins:
            raise ConfigurationError("CORS_ORIGINS must define at least one explicit origin in staging/production.")
        if "*" in cfg.cors_origins:
            raise ConfigurationError("Wildcard CORS_ORIGINS='*' is forbidden in staging/production.")
        if cfg.app_env == "production" and any(
            (urlparse(origin).hostname or "").lower() in {"localhost", "127.0.0.1", "0.0.0.0"}
            for origin in cfg.cors_origins
        ):
            raise ConfigurationError("Localhost origins in CORS_ORIGINS are forbidden in production.")
        if parsed_llm.scheme != "https":
            raise ConfigurationError("LLM_BASE_URL must use HTTPS in staging/production.")

    return cfg


def redacted_config_summary(settings: AppSettings | None = None) -> dict[str, object]:
    """Return a non-secret operational configuration summary safe for logs and readiness probes."""
    cfg = settings or load_settings()
    return {
        "app_env": cfg.app_env,
        "supabase_configured": bool(cfg.supabase_url and cfg.supabase_publishable_key),
        "private_bucket": cfg.supabase_private_bucket,
        "cors_origin_count": len(cfg.cors_origins),
        "llm_configured": cfg.has_llm_key,
        "embeddings_configured": cfg.has_embedding_key,
        "embedding_model": cfg.embedding_model,
        "llm_model": cfg.llm_model,
        "chroma_mode": "cloud" if cfg.chroma_api_key_set else ("http" if cfg.chroma_host else "local_persistent"),
        "neo4j_configured": bool(cfg.neo4j_uri and cfg.neo4j_username_set and cfg.neo4j_password_set),
        "neo4j_required": cfg.neo4j_required,
        "strict_env": cfg.app_env in _STRICT_ENVS,
        "rate_limit_enabled": cfg.rate_limit_enabled,
        "max_pdf_bytes": cfg.max_pdf_bytes,
        "max_pdf_pages": cfg.max_pdf_pages,
        "operator_allowlist_configured": bool(cfg.operator_user_ids),
        "private_uploads_required": cfg.private_uploads_required,
    }
