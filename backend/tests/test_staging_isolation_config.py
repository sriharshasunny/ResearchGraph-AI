"""Structural validation tests for standalone render.staging.yaml (no network, no secrets)."""

from __future__ import annotations

from pathlib import Path
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
STAGING_YAML = REPO_ROOT / "render.staging.yaml"
PROD_YAML = REPO_ROOT / "render.yaml"

PROD_SUPABASE_REF = "uhwsbovuzmwvbgrynfiy"
PROD_NEO4J_HOST = "0caf03ef.databases.neo4j.io"
PROD_API_HOST = "researchgraph-ai-qdl5.onrender.com"


def test_render_staging_yaml_isolates_service_and_covers_all_required_subsystems():
    assert STAGING_YAML.exists(), "render.staging.yaml must exist"
    text = STAGING_YAML.read_text(encoding="utf-8")

    # Never reference production identifiers or production service/group anywhere in the file.
    assert PROD_SUPABASE_REF not in text
    assert PROD_NEO4J_HOST not in text
    assert PROD_API_HOST not in text
    assert "researchgraph-ai-api" not in text

    doc = yaml.safe_load(text)
    assert isinstance(doc, dict)
    assert set(doc.keys()) == {"envVarGroups", "services"}

    # Validate independent environment group structure.
    groups = doc["envVarGroups"]
    assert isinstance(groups, list) and len(groups) == 1
    group = groups[0]
    assert isinstance(group, dict)
    assert set(group.keys()) == {"name", "envVars"}
    assert group["name"] == "researchgraph-ai-staging-env"
    raw_env_vars = group["envVars"]
    assert isinstance(raw_env_vars, list) and raw_env_vars

    env_vars: dict[str, dict[str, object]] = {}
    for entry in raw_env_vars:
        assert isinstance(entry, dict)
        key = entry.get("key")
        assert isinstance(key, str) and key.strip() == key and key
        assert key not in env_vars, f"Duplicate env var key: {key}"
        has_value = "value" in entry
        has_sync = "sync" in entry
        assert has_value ^ has_sync, f"{key} must define strictly one of value or sync"
        assert set(entry.keys()) <= {"key", "value", "sync"}
        env_vars[key] = entry

    # Validate standalone web service structure.
    services = doc["services"]
    assert isinstance(services, list) and len(services) == 1
    svc = services[0]
    assert isinstance(svc, dict)
    assert svc["type"] == "web"
    assert svc["name"] == "researchgraph-ai-staging"
    assert svc["runtime"] == "python"
    assert svc["rootDir"] == "backend"
    assert svc["buildCommand"] == "pip install -r requirements.txt"
    assert svc["startCommand"] == "uvicorn main:app --host 0.0.0.0 --port $PORT"
    assert svc["healthCheckPath"] == "/api/health/live"
    assert svc["autoDeploy"] is False
    assert svc["envVars"] == [{"fromGroup": "researchgraph-ai-staging-env"}]

    # Required non-secret staging invariants.
    assert env_vars["APP_ENV"]["value"] == "staging"
    assert env_vars["INGESTION_STATUS_BACKEND"]["value"] == "postgres"
    assert str(env_vars["GEMINI_EMBEDDING_DIMENSION"]["value"]) == "768"
    assert str(env_vars["NEO4J_REQUIRED"]["value"]).lower() == "true"
    assert env_vars["SUPABASE_PRIVATE_BUCKET"]["value"] == "research-papers"
    # Kept "false" because /api/health/ready uses callerless anon probes that receive 42501/404 under strict RLS.
    assert str(env_vars["PRIVATE_UPLOADS_REQUIRED"]["value"]).lower() == "false"
    assert str(env_vars["RG_DIAGNOSTICS_ENABLED"]["value"]).lower() == "false"

    # All secrets and environment-specific origins must be unset sync: false placeholders.
    required_unset = {
        "CORS_ORIGINS",
        "SUPABASE_URL",
        "SUPABASE_PUBLISHABLE_KEY",
        "SUPABASE_DB_URL",
        "SUPABASE_SECRET_KEY",
        "NEO4J_URI",
        "NEO4J_USERNAME",
        "NEO4J_PASSWORD",
        "GEMINI_API_KEY",
    }
    for key in required_unset:
        assert key in env_vars, f"Missing required staging env var: {key}"
        assert env_vars[key].get("sync") is False, f"{key} must use sync: false placeholder"
        assert "value" not in env_vars[key], f"{key} must not hardcode a value"


def test_production_render_yaml_remains_untouched_by_staging_group():
    prod_text = PROD_YAML.read_text(encoding="utf-8")
    assert "researchgraph-ai-staging" not in prod_text
    assert "researchgraph-ai-staging-env" not in prod_text
    assert "autoDeploy: false" not in prod_text

    prod_doc = yaml.safe_load(prod_text)
    assert isinstance(prod_doc, dict)
    assert isinstance(prod_doc.get("services"), list) and len(prod_doc["services"]) == 1
    assert prod_doc["services"][0]["name"] == "researchgraph-ai-api"
