"""Fixtures and strict safety guards for local and live staging integration tests."""
from __future__ import annotations

import os
import pytest


from backend import staging_preflight


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "staging_postgrest_only: live staging test using Supabase PostgREST only (exempt from direct Postgres DSN requirement while retaining all other staging safety checks).",
    )


def reject_production_environment(*, require_dsn: bool = True) -> None:
    app_env = (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "").strip().lower()
    if app_env in {"production", "prod"}:
        raise RuntimeError(
            "SAFETY BLOCK: Refusing to execute staging integration suite against APP_ENV=production."
        )
    safety = staging_preflight.verify_non_production_staging_target(
        require_allowlist=True,
        require_dsn=require_dsn,
    )
    if (safety.get("supabase_project_configured") or has_live_staging_supabase()) and not safety.get("verified_non_production"):
        raise RuntimeError(f"SAFETY BLOCK: {safety.get('reason')}")


def strict_live_tests_enabled() -> bool:
    return (
        os.getenv("RG_STRICT_LIVE_TESTS", "").strip().lower() in {"1", "true", "yes"}
        or os.getenv("REQUIRE_LIVE_IDENTITY_TESTS", "").strip() == "1"
    )


def has_live_staging_supabase() -> bool:
    return all(
        bool(os.getenv(k, "").strip())
        for k in (
            "TEST_SUPABASE_URL",
            "TEST_SUPABASE_PUBLISHABLE_KEY",
            "TEST_SUPABASE_USER_A_JWT",
            "TEST_SUPABASE_USER_B_JWT",
        )
    )


def has_live_staging_neo4j() -> bool:
    return all(
        bool(os.getenv(k, "").strip())
        for k in ("TEST_NEO4J_URI", "TEST_NEO4J_USER", "TEST_NEO4J_PASSWORD")
    )


def has_live_staging_ai() -> bool:
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def make_valid_academic_pdf_bytes(text: str) -> bytes:
    """Create a multi-section valid PDF binary in-memory using pure PDF 1.4 primitives."""
    clean = " ".join(text.split()).replace("(", "[").replace(")", "]")
    # Do not insert section headings in the middle of a source statement.
    first = clean.rfind(". ", 0, 120) + 2
    first = first if first > 1 else 120
    second = clean.rfind(". ", first, 260) + 2
    second = second if second > first else 260
    stream_body = (
        f"BT /F1 11 Tf 40 740 Td (Abstract) Tj 0 -18 Td ({clean[:first]}) Tj "
        f"0 -22 Td (1. Method) Tj 0 -18 Td ({clean[first:second]}) Tj "
        f"0 -22 Td (2. Results and Limitations) Tj 0 -18 Td ({clean[second:520]}) Tj ET"
    ).encode("latin-1", errors="replace")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream_body)} >>\nstream\n".encode("ascii") + stream_body + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(out)


@pytest.fixture(autouse=True)
def _guard_against_production(request: pytest.FixtureRequest):
    postgrest_only = request.node.get_closest_marker("staging_postgrest_only") is not None
    reject_production_environment(require_dsn=not postgrest_only)
