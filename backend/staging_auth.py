"""Runtime authentication helper for minting non-production staging test-user JWTs in CI."""
from __future__ import annotations

import math
import os
from pathlib import Path
import sys
import time
from typing import Any
from urllib.parse import urlparse
import uuid

import jwt
from jwt.exceptions import PyJWTError
import requests

from backend import staging_preflight


class StagingAuthError(RuntimeError):
    """Raised when staging user authentication fails or fails safety validation."""


def _validate_staging_auth_target(supabase_url: str) -> str:
    cleaned = (supabase_url or "").strip().rstrip("/")
    if not cleaned:
        raise StagingAuthError("TEST_SUPABASE_URL is required for staging runtime authentication.")
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or not parsed.netloc:
        raise StagingAuthError("TEST_SUPABASE_URL must be a valid HTTPS URL.")
    if parsed.path not in ("", "/") or parsed.params or parsed.query or parsed.fragment:
        raise StagingAuthError("TEST_SUPABASE_URL must be a bare project origin URL.")

    app_env = (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "").strip().lower()
    if app_env in {"production", "prod"}:
        raise StagingAuthError("Refusing staging runtime authentication when APP_ENV is production.")

    ref = staging_preflight._extract_supabase_project_ref(cleaned)
    extra_prod = {
        r.strip().lower()
        for r in os.getenv("RG_DISALLOWED_PRODUCTION_REFS", "").split(",")
        if r.strip()
    }
    disallowed = set(staging_preflight._DEFAULT_PRODUCTION_SUPABASE_REFS) | extra_prod
    if ref and ref in disallowed:
        raise StagingAuthError("TEST_SUPABASE_URL targets a disallowed production project ref.")

    allowlist_raw = os.getenv("RG_STAGING_PROJECT_ALLOWLIST", "").strip()
    if allowlist_raw:
        allowlist = {r.strip().lower() for r in allowlist_raw.split(",") if r.strip()}
        if allowlist & disallowed:
            raise StagingAuthError("RG_STAGING_PROJECT_ALLOWLIST must not contain production refs.")
        if not ref or ref not in allowlist:
            raise StagingAuthError("TEST_SUPABASE_URL project ref is not present in RG_STAGING_PROJECT_ALLOWLIST.")

    return f"{parsed.scheme}://{parsed.netloc}"


def _normalize_user_id(raw_id: Any, *, label: str) -> str:
    candidate = str(raw_id or "").strip()
    if not candidate:
        raise StagingAuthError(f"Authentication response for {label} did not include a user ID.")
    try:
        return str(uuid.UUID(candidate))
    except ValueError:
        return candidate


def _extract_token_claims(access_token: str, *, label: str) -> dict[str, Any]:
    segments = access_token.split(".")
    if len(segments) != 3 or any(not seg or any(ch.isspace() for ch in seg) for seg in segments):
        raise StagingAuthError(f"Authentication response for {label} did not contain a 3-segment JWT access token.")
    try:
        header = jwt.get_unverified_header(access_token)
    except PyJWTError as exc:
        raise StagingAuthError(f"Authentication response for {label} contained a malformed JWT header or payload.") from exc
    if not isinstance(header, dict) or not isinstance(header.get("alg"), str) or not header["alg"].strip():
        raise StagingAuthError(f"Authentication response for {label} contained an invalid JWT header.")

    try:
        decoded = jwt.decode(
            access_token,
            options={
                "verify_signature": False,
                "verify_exp": False,
                "verify_nbf": False,
                "verify_iat": False,
                "verify_aud": False,
            },
        )
    except PyJWTError as exc:
        raise StagingAuthError(f"Authentication response for {label} contained a malformed JWT payload.") from exc
    if not isinstance(decoded, dict):
        raise StagingAuthError(f"Authentication response for {label} contained an invalid JWT claims object.")

    exp_raw = decoded.get("exp")
    if isinstance(exp_raw, bool) or not isinstance(exp_raw, (int, float)) or not math.isfinite(float(exp_raw)):
        raise StagingAuthError(f"Authentication access token for {label} is missing a valid expiry claim.")
    if float(exp_raw) <= time.time():
        raise StagingAuthError(f"Authentication access token for {label} is expired.")

    sub_raw = decoded.get("sub")
    if not isinstance(sub_raw, str) or not sub_raw.strip():
        raise StagingAuthError(f"Authentication access token for {label} is missing a subject claim.")

    return decoded


def authenticate_staging_user(
    *,
    supabase_url: str,
    publishable_key: str,
    email: str,
    password: str,
    label: str,
    timeout: tuple[float, float] = (3.0, 10.0),
) -> tuple[str, str]:
    """Authenticate one staging test account via Supabase password grant and return (access_token, user_id)."""
    clean_email = (email or "").strip()
    if not clean_email:
        raise StagingAuthError(f"Missing email credential for {label}.")
    if not (password or "").strip():
        raise StagingAuthError(f"Missing password credential for {label}.")
    clean_key = (publishable_key or "").strip()
    if not clean_key:
        raise StagingAuthError("TEST_SUPABASE_PUBLISHABLE_KEY is required for staging authentication.")

    token_url = f"{supabase_url}/auth/v1/token?grant_type=password"
    headers = {
        "apikey": clean_key,
        "Content-Type": "application/json",
    }
    try:
        resp = requests.post(
            token_url,
            json={"email": clean_email, "password": password},
            headers=headers,
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise StagingAuthError(
            f"Staging authentication request failed for {label} ({exc.__class__.__name__})."
        ) from exc

    if resp.status_code != 200:
        raise StagingAuthError(
            f"Staging authentication failed for {label} with HTTP {resp.status_code}."
        )

    try:
        payload = resp.json()
    except ValueError as exc:
        raise StagingAuthError(f"Staging authentication returned non-JSON payload for {label}.") from exc

    if not isinstance(payload, dict):
        raise StagingAuthError(f"Staging authentication returned an invalid response object for {label}.")

    access_token = str(payload.get("access_token") or "").strip()
    if not access_token:
        raise StagingAuthError(f"Staging authentication response for {label} is missing access_token.")
    if "\n" in access_token or "\r" in access_token:
        raise StagingAuthError(f"Staging authentication access_token for {label} contains invalid line breaks.")

    claims = _extract_token_claims(access_token, label=label)
    user_obj = payload.get("user")
    if not isinstance(user_obj, dict):
        raise StagingAuthError(f"Staging authentication response for {label} did not include a user object.")
    if claims.get("is_anonymous") is True or user_obj.get("is_anonymous") is True:
        raise StagingAuthError(f"Staging test account {label} must not be an anonymous user.")

    sub_id = _normalize_user_id(claims.get("sub"), label=label)
    body_id = _normalize_user_id(user_obj.get("id"), label=label)
    if sub_id != body_id:
        raise StagingAuthError(f"Mismatched user identity returned for {label}.")

    # Never retain or return refresh_token.
    return access_token, sub_id


def mint_and_export_staging_jwts(*, github_env_path: str | Path | None = None) -> tuple[str, str]:
    """Authenticate staging User A & User B, mask tokens, verify distinct IDs, and write to GITHUB_ENV."""
    base_url = _validate_staging_auth_target(os.getenv("TEST_SUPABASE_URL", ""))
    publishable_key = os.getenv("TEST_SUPABASE_PUBLISHABLE_KEY", "").strip()
    if not publishable_key:
        raise StagingAuthError("TEST_SUPABASE_PUBLISHABLE_KEY is required for staging authentication.")

    email_a = os.getenv("TEST_SUPABASE_USER_A_EMAIL", "").strip()
    password_a = os.getenv("TEST_SUPABASE_USER_A_PASSWORD", "")
    email_b = os.getenv("TEST_SUPABASE_USER_B_EMAIL", "").strip()
    password_b = os.getenv("TEST_SUPABASE_USER_B_PASSWORD", "")

    if not email_a or not password_a.strip():
        raise StagingAuthError("TEST_SUPABASE_USER_A_EMAIL and TEST_SUPABASE_USER_A_PASSWORD are required.")
    if not email_b or not password_b.strip():
        raise StagingAuthError("TEST_SUPABASE_USER_B_EMAIL and TEST_SUPABASE_USER_B_PASSWORD are required.")
    if email_a.lower() == email_b.lower():
        raise StagingAuthError("TEST_SUPABASE_USER_A_EMAIL and TEST_SUPABASE_USER_B_EMAIL must refer to distinct users.")

    raw_env_path = (
        str(github_env_path).strip()
        if github_env_path is not None
        else os.getenv("GITHUB_ENV", "").strip()
    )
    if not raw_env_path:
        raise StagingAuthError("GITHUB_ENV path is required to export generated staging JWTs.")
    target_env = Path(raw_env_path)

    token_a, user_a_id = authenticate_staging_user(
        supabase_url=base_url,
        publishable_key=publishable_key,
        email=email_a,
        password=password_a,
        label="TEST_SUPABASE_USER_A",
    )
    token_b, user_b_id = authenticate_staging_user(
        supabase_url=base_url,
        publishable_key=publishable_key,
        email=email_b,
        password=password_b,
        label="TEST_SUPABASE_USER_B",
    )

    if user_a_id == user_b_id:
        raise StagingAuthError("TEST_SUPABASE_USER_A and TEST_SUPABASE_USER_B resolved to the same user ID.")

    # Emit GitHub Actions secret masks before appending tokens to GITHUB_ENV.
    print(f"::add-mask::{token_a}", flush=True)
    print(f"::add-mask::{token_b}", flush=True)

    target_env.parent.mkdir(parents=True, exist_ok=True)
    with target_env.open("a", encoding="utf-8") as fh:
        fh.write(f"TEST_SUPABASE_USER_A_JWT={token_a}\n")
        fh.write(f"TEST_SUPABASE_USER_B_JWT={token_b}\n")

    print(
        "Authenticated two distinct staging test users and exported "
        "TEST_SUPABASE_USER_A_JWT and TEST_SUPABASE_USER_B_JWT.",
        flush=True,
    )
    return user_a_id, user_b_id


def main() -> int:
    try:
        mint_and_export_staging_jwts()
        return 0
    except StagingAuthError as exc:
        print(f"::error::{exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
