"""Safe staging preflight checker for ResearchGraph AI.

Inspects staging and runtime environment variables by presence and safe format checks only.
Verifies explicit non-production staging target identity without printing secret values.
"""
from __future__ import annotations

import os
import re
import sys
import json
from typing import Any
from urllib.parse import urlparse

from backend import config


STATE_READY = "READY"
STATE_NOT_CONFIGURED = "NOT_CONFIGURED"
STATE_INVALID = "INVALID_CONFIGURATION"
STATE_BLOCKED = "BLOCKED"
STATE_NOT_TESTED = "NOT_TESTED"

_DEFAULT_PRODUCTION_SUPABASE_REFS = frozenset({"uhwsbovuzmwvbgrynfiy"})
_PRODUCTION_NEO4J_HOST = "0caf03ef.databases.neo4j.io"
_STAGING_SUPABASE_REF = "eeipjpnxbqjbgmqlxpxp"


def _is_set(name: str) -> bool:
    return bool(os.getenv(name, "").strip())


def _safe_https_url_ok(name: str) -> bool:
    raw = os.getenv(name, "").strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    return parsed.scheme == "https" and bool(parsed.netloc)


def _safe_http_or_https_ok(name: str) -> bool:
    raw = os.getenv(name, "").strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def verify_staging_neo4j_target() -> bool:
    """Verify the configured Neo4j endpoint without connecting or returning secret values."""
    raw = os.getenv("TEST_NEO4J_URI", "").strip()
    expected = os.getenv("TEST_NEO4J_EXPECTED_HOST", "").strip().lower()
    if config.normalize_app_env() == "production" or expected == _PRODUCTION_NEO4J_HOST:
        return False
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", expected):
        return False
    if not raw or any(c.isspace() or c == "\\" for c in raw):
        return False
    try:
        parsed = urlparse(raw)
        return (
            parsed.scheme in {"bolt+s", "neo4j+s"}
            and parsed.hostname == expected
            and parsed.port in {None, 7687}
            and parsed.username is None
            and parsed.password is None
            and parsed.path in {"", "/"}
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        return False


def _verify_dedicated_staging_postgres_dsn(dsn_env_name: str) -> bool:
    """Check the fixed staging project for a DSN env var and reject libpq connection redirection."""
    from psycopg import Error
    from psycopg.conninfo import conninfo_to_dict

    ref = _STAGING_SUPABASE_REF
    if os.getenv("TEST_SUPABASE_URL", "").strip().rstrip("/") != f"https://{ref}.supabase.co":
        return False
    allowlist = {part.strip().lower() for part in os.getenv("RG_STAGING_PROJECT_ALLOWLIST", "").split(",") if part.strip()}
    if allowlist != {ref} or any(_is_set(name) for name in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE")):
        return False
    if not verify_non_production_staging_target(require_allowlist=True, require_dsn=True)["verified_non_production"]:
        return False
    raw_dsn = os.getenv(dsn_env_name, "").strip()
    if not raw_dsn:
        return False
    try:
        params = conninfo_to_dict(raw_dsn)
    except (Error, ValueError):
        return False
    if {"hostaddr", "service", "servicefile"} & params.keys():
        return False
    host = params.get("host", "").lower()
    user = params.get("user", "").lower()
    if any(prod_ref in host or prod_ref in user for prod_ref in _DEFAULT_PRODUCTION_SUPABASE_REFS):
        return False
    return host == f"db.{ref}.supabase.co" or (
        bool(re.fullmatch(r"[a-z0-9-]+\.pooler\.supabase\.com", host))
        and user.endswith(f".{ref}")
    )


def verify_dedicated_staging_postgres_target() -> bool:
    """Check the restricted runtime staging DSN and reject libpq connection redirection."""
    return _verify_dedicated_staging_postgres_dsn("TEST_POSTGRES_DSN")


def verify_dedicated_staging_harness_postgres_target() -> bool:
    """Check the staging-only harness DSN and reject libpq connection redirection."""
    return _verify_dedicated_staging_postgres_dsn("TEST_POSTGRES_HARNESS_DSN")


def verify_staging_harness_role_safety(conn: Any) -> dict[str, Any]:
    """Verify the staging harness role is NOSUPERUSER, NOBYPASSRLS, NOINHERIT, and a member of authenticated."""
    with conn.cursor() as cur:
        cur.execute(
            "select "
            "  r.rolsuper, "
            "  r.rolbypassrls, "
            "  r.rolinherit, "
            "  pg_has_role(current_user, 'authenticated', 'MEMBER') "
            "from pg_roles r where r.rolname = current_user"
        )
        row = cur.fetchone()
    if row is None:
        return {"ok": False, "reason": "Could not inspect current PostgreSQL harness role in pg_roles."}
    is_super, bypass_rls, is_inherit, is_auth_member = row
    if is_super:
        return {"ok": False, "reason": "TEST_POSTGRES_HARNESS_DSN role must be NOSUPERUSER."}
    if bypass_rls:
        return {"ok": False, "reason": "TEST_POSTGRES_HARNESS_DSN role must be NOBYPASSRLS."}
    if is_inherit:
        return {"ok": False, "reason": "TEST_POSTGRES_HARNESS_DSN role must be NOINHERIT."}
    if not is_auth_member:
        return {"ok": False, "reason": "TEST_POSTGRES_HARNESS_DSN role must be a member of 'authenticated'."}
    return {
        "ok": True,
        "nosuperuser": True,
        "nobypassrls": True,
        "noinherit": True,
        "member_authenticated": True,
    }


def _extract_supabase_project_ref(url: str) -> str | None:
    parsed = urlparse((url or "").strip())
    host = (parsed.hostname or "").lower()
    m = re.match(r"^([a-z0-9]{10,40})\.supabase\.co$", host)
    return m.group(1) if m else None


def verify_non_production_staging_target(
    *,
    require_allowlist: bool | None = None,
    require_dsn: bool | None = None,
) -> dict[str, Any]:
    """Positively check that live staging targets are distinct non-production databases."""
    app_env = config.normalize_app_env()
    test_sb_url = os.getenv("TEST_SUPABASE_URL", "").strip().rstrip("/")
    runtime_sb_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    dsn = os.getenv("TEST_POSTGRES_DSN", "").strip()

    extra_prod = {
        r.strip().lower()
        for r in os.getenv("RG_DISALLOWED_PRODUCTION_REFS", "").split(",")
        if r.strip()
    }
    disallowed_refs = set(_DEFAULT_PRODUCTION_SUPABASE_REFS) | extra_prod
    allowlist_refs = {
        r.strip().lower()
        for r in os.getenv("RG_STAGING_PROJECT_ALLOWLIST", "").split(",")
        if r.strip()
    }
    must_require_allowlist = (
        require_allowlist
        if require_allowlist is not None
        else (os.getenv("RG_REQUIRE_STAGING_ALLOWLIST", "1").strip().lower() in {"1", "true", "yes"})
    )
    must_require_dsn = (
        require_dsn
        if require_dsn is not None
        else (os.getenv("RG_REQUIRE_STAGING_DSN", "1").strip().lower() in {"1", "true", "yes"})
    )
    confirmed_marker = os.getenv("RG_STAGING_CONFIRMED", "").strip().lower() in {"1", "true", "yes"}

    test_ref = _extract_supabase_project_ref(test_sb_url)
    runtime_ref = _extract_supabase_project_ref(runtime_sb_url)

    if app_env == "production":
        return {
            "verified_non_production": False,
            "reason": "APP_ENV is set to production.",
            "supabase_project_configured": bool(test_sb_url),
            "dsn_project_match": None,
        }

    if not test_sb_url:
        return {
            "verified_non_production": False,
            "reason": "TEST_SUPABASE_URL is not configured.",
            "supabase_project_configured": False,
            "dsn_project_match": None,
        }

    if test_ref and test_ref in disallowed_refs:
        return {
            "verified_non_production": False,
            "reason": "TEST_SUPABASE_URL targets a known production Supabase project ref and is blocked.",
            "supabase_project_configured": True,
            "dsn_project_match": None,
        }

    if must_require_allowlist and not allowlist_refs:
        return {
            "verified_non_production": False,
            "reason": "RG_STAGING_PROJECT_ALLOWLIST is required and must not be empty.",
            "supabase_project_configured": True,
            "dsn_project_match": None,
        }

    if allowlist_refs and (allowlist_refs & disallowed_refs):
        return {
            "verified_non_production": False,
            "reason": "RG_STAGING_PROJECT_ALLOWLIST must not contain production Supabase project refs.",
            "supabase_project_configured": True,
            "dsn_project_match": None,
        }

    if runtime_sb_url and test_sb_url == runtime_sb_url and not confirmed_marker:
        return {
            "verified_non_production": False,
            "reason": "TEST_SUPABASE_URL matches SUPABASE_URL without explicit RG_STAGING_CONFIRMED=1 non-production confirmation.",
            "supabase_project_configured": True,
            "dsn_project_match": None,
        }

    if allowlist_refs and (not test_ref or test_ref not in allowlist_refs):
        return {
            "verified_non_production": False,
            "reason": "TEST_SUPABASE_URL project ref is not present in RG_STAGING_PROJECT_ALLOWLIST.",
            "supabase_project_configured": True,
            "dsn_project_match": None,
        }

    if runtime_ref and test_ref and runtime_ref == test_ref and not confirmed_marker:
        return {
            "verified_non_production": False,
            "reason": "TEST_SUPABASE_URL shares project ref with SUPABASE_URL without RG_STAGING_CONFIRMED=1.",
            "supabase_project_configured": True,
            "dsn_project_match": None,
        }

    if not test_ref:
        return {
            "verified_non_production": False,
            "reason": "TEST_SUPABASE_URL is malformed or missing a Supabase project ref.",
            "supabase_project_configured": True,
            "dsn_project_match": None,
        }

    dsn_match: bool | None = None
    if must_require_dsn and not dsn:
        return {
            "verified_non_production": False,
            "reason": "TEST_POSTGRES_DSN is required and must not be empty for strict staging verification.",
            "supabase_project_configured": True,
            "dsn_project_match": False,
        }

    if dsn:
        try:
            parsed_dsn = urlparse(dsn)
            _ = parsed_dsn.port
        except ValueError:
            return {
                "verified_non_production": False,
                "reason": "TEST_POSTGRES_DSN is malformed.",
                "supabase_project_configured": True,
                "dsn_project_match": False,
            }
        if parsed_dsn.scheme.lower() not in {"postgres", "postgresql"} or not (parsed_dsn.hostname or "").strip():
            return {
                "verified_non_production": False,
                "reason": "TEST_POSTGRES_DSN is malformed (expected postgresql:// URI with hostname).",
                "supabase_project_configured": True,
                "dsn_project_match": False,
            }
        dsn_blob = f"{parsed_dsn.hostname or ''} {parsed_dsn.username or ''}".lower()
        dsn_match = test_ref in dsn_blob
        if not dsn_match:
            return {
                "verified_non_production": False,
                "reason": "TEST_POSTGRES_DSN does not match TEST_SUPABASE_URL staging project identity.",
                "supabase_project_configured": True,
                "dsn_project_match": False,
            }

    return {
        "verified_non_production": True,
        "reason": "Dedicated staging Supabase project passed non-production safety verification.",
        "supabase_project_configured": True,
        "dsn_project_match": dsn_match,
    }


def run_staging_preflight(*, require_allowlist: bool | None = None, require_dsn: bool | None = None) -> dict[str, Any]:
    """Evaluate safe staging readiness across all subsystems without exposing secret values."""
    app_env = config.normalize_app_env()
    config_valid = True
    config_error: str | None = None
    try:
        settings = config.validate_runtime_configuration()
    except config.ConfigurationError as exc:
        settings = config.load_settings()
        config_valid = False
        config_error = str(exc)

    target_safety = verify_non_production_staging_target(require_allowlist=require_allowlist, require_dsn=require_dsn)

    env_presence = {
        "TEST_SUPABASE_URL": _is_set("TEST_SUPABASE_URL"),
        "TEST_SUPABASE_PUBLISHABLE_KEY": _is_set("TEST_SUPABASE_PUBLISHABLE_KEY"),
        "TEST_SUPABASE_USER_A_JWT": _is_set("TEST_SUPABASE_USER_A_JWT"),
        "TEST_SUPABASE_USER_B_JWT": _is_set("TEST_SUPABASE_USER_B_JWT"),
        "TEST_POSTGRES_DSN": _is_set("TEST_POSTGRES_DSN"),
        "TEST_POSTGRES_HARNESS_DSN": _is_set("TEST_POSTGRES_HARNESS_DSN"),
        "TEST_NEO4J_URI": _is_set("TEST_NEO4J_URI"),
        "TEST_NEO4J_USER": _is_set("TEST_NEO4J_USER"),
        "TEST_NEO4J_PASSWORD": _is_set("TEST_NEO4J_PASSWORD"),
        "TEST_NEO4J_EXPECTED_HOST": _is_set("TEST_NEO4J_EXPECTED_HOST"),
        "RG_STAGING_CONFIRMED": os.getenv("RG_STAGING_CONFIRMED", "").strip().lower() in {"1", "true", "yes"},
        "RG_STAGING_PROJECT_ALLOWLIST": _is_set("RG_STAGING_PROJECT_ALLOWLIST"),
        "APP_ENV": _is_set("APP_ENV") or _is_set("ENVIRONMENT"),
        "SUPABASE_URL": _is_set("SUPABASE_URL"),
        "SUPABASE_PUBLISHABLE_KEY": _is_set("SUPABASE_PUBLISHABLE_KEY"),
        "SUPABASE_DB_URL": _is_set("SUPABASE_DB_URL"),
        "CORS_ORIGINS": _is_set("CORS_ORIGINS"),
        "NEO4J_URI": _is_set("NEO4J_URI"),
        "NEO4J_USERNAME": _is_set("NEO4J_USERNAME"),
        "NEO4J_PASSWORD": _is_set("NEO4J_PASSWORD"),
        "GEMINI_API_KEY": _is_set("GEMINI_API_KEY"),
        "GEMINI_LLM_MODEL": _is_set("GEMINI_LLM_MODEL"),
        "GEMINI_EMBEDDING_MODEL": _is_set("GEMINI_EMBEDDING_MODEL"),
        "GEMINI_EMBEDDING_DIMENSION": _is_set("GEMINI_EMBEDDING_DIMENSION"),
        "VITE_API_BASE_URL": _is_set("VITE_API_BASE_URL"),
    }

    blockers: list[str] = []
    if not config_valid and config_error:
        blockers.append(config_error)

    if app_env == "production":
        blockers.append("APP_ENV=production: live destructive staging suites refuse execution against production.")
    elif not target_safety["verified_non_production"]:
        blockers.append(str(target_safety["reason"]))

    supabase_vars_ready = all(
        env_presence[k]
        for k in (
            "TEST_SUPABASE_URL",
            "TEST_SUPABASE_PUBLISHABLE_KEY",
            "TEST_SUPABASE_USER_A_JWT",
            "TEST_SUPABASE_USER_B_JWT",
        )
    )
    if app_env == "production":
        supabase_state = STATE_BLOCKED
    elif not supabase_vars_ready:
        supabase_state = STATE_NOT_CONFIGURED
        blockers.append("Missing TEST_SUPABASE_URL, TEST_SUPABASE_PUBLISHABLE_KEY, TEST_SUPABASE_USER_A_JWT, or TEST_SUPABASE_USER_B_JWT.")
    elif not _safe_https_url_ok("TEST_SUPABASE_URL"):
        supabase_state = STATE_INVALID
        blockers.append("TEST_SUPABASE_URL must be a valid HTTPS URL.")
    elif not target_safety["verified_non_production"]:
        supabase_state = STATE_BLOCKED
    else:
        supabase_state = STATE_READY

    postgres_state = (
        STATE_READY
        if (env_presence["TEST_POSTGRES_DSN"] and target_safety.get("dsn_project_match") is not False and app_env != "production")
        else (STATE_BLOCKED if target_safety.get("dsn_project_match") is False else STATE_NOT_CONFIGURED)
    )
    if postgres_state == STATE_NOT_CONFIGURED:
        blockers.append("Missing TEST_POSTGRES_DSN for live SQL migration / concurrent RPC verification.")

    neo4j_vars_ready = all(env_presence[k] for k in (
        "TEST_NEO4J_URI", "TEST_NEO4J_USER", "TEST_NEO4J_PASSWORD", "TEST_NEO4J_EXPECTED_HOST",
    ))
    if app_env == "production":
        neo4j_state = STATE_BLOCKED
    elif not neo4j_vars_ready:
        neo4j_state = STATE_NOT_CONFIGURED
        blockers.append("Missing TEST_NEO4J_URI, TEST_NEO4J_USER, TEST_NEO4J_PASSWORD or TEST_NEO4J_EXPECTED_HOST.")
    elif not verify_staging_neo4j_target():
        neo4j_state = STATE_INVALID
        blockers.append("TEST_NEO4J_URI does not identify the expected non-production Neo4j endpoint.")
    else:
        neo4j_state = STATE_READY

    llm_state = STATE_READY if env_presence["GEMINI_API_KEY"] else STATE_NOT_CONFIGURED
    emb_state = STATE_READY if env_presence["GEMINI_API_KEY"] else STATE_NOT_CONFIGURED
    if llm_state != STATE_READY:
        blockers.append("Missing GEMINI_API_KEY for live Gemini completion/workflow verification.")
    if emb_state != STATE_READY:
        blockers.append("Missing GEMINI_API_KEY for live Gemini embedding/querying verification.")

    if env_presence["VITE_API_BASE_URL"] and not _safe_http_or_https_ok("VITE_API_BASE_URL"):
        cors_state = STATE_INVALID
        blockers.append("VITE_API_BASE_URL is not a valid HTTP/HTTPS URL.")
    elif env_presence["CORS_ORIGINS"]:
        cors_state = STATE_READY if config_valid else STATE_INVALID
    else:
        cors_state = STATE_NOT_CONFIGURED
        blockers.append("CORS_ORIGINS not explicitly set for staging origin.")

    return {
        "environment_classification": app_env,
        "configuration_valid": config_valid,
        "configuration_error": config_error,
        "staging_target_identity": target_safety,
        "env_presence": env_presence,
        "services": {
            "supabase_auth_and_rls": {"config_status": supabase_state, "live_health": STATE_NOT_TESTED},
            "supabase_postgres_dsn": {"config_status": postgres_state, "live_health": STATE_NOT_TESTED},
            "supabase_storage": {"config_status": supabase_state, "live_health": STATE_NOT_TESTED},
            "neo4j_staging": {"config_status": neo4j_state, "live_health": STATE_NOT_TESTED},
            "supabase_pgvector_staging": {
                "config_status": postgres_state,
                "mode": "Supabase PostgreSQL pgvector",
                "dimension": settings.gemini_embedding_dimension,
                "live_health": STATE_NOT_TESTED,
            },
            "external_embeddings": {"config_status": emb_state, "provider": "google_gemini", "model": settings.gemini_embedding_model, "dimension": settings.gemini_embedding_dimension, "live_health": STATE_NOT_TESTED},
            "external_llm": {"config_status": llm_state, "provider": "google_gemini", "model": settings.gemini_llm_model, "live_health": STATE_NOT_TESTED},
            "frontend_cors_and_origin": {"config_status": cors_state},
        },
        "blockers": blockers,
    }


def main(argv: list[str] | None = None) -> int:
    args = set(argv or ())
    if "--smoke-ai" in args:
        from backend import pipeline

        smoke = pipeline.run_ai_smoke_test()
        print(json.dumps(smoke, indent=2))
        return 0 if smoke.get("ok") else 1

    require_allowlist = True if "--require-allowlist" in args or "--require-live" in args else None
    require_dsn = True if "--require-live" in args else None
    report = run_staging_preflight(require_allowlist=require_allowlist, require_dsn=require_dsn)
    print(json.dumps(report, indent=2))
    if "--require-live" in args:
        target_ok = bool((report.get("staging_target_identity") or {}).get("verified_non_production"))
        if not target_ok or report.get("blockers"):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
