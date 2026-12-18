"""Offline unit tests for runtime staging test-user authentication helper."""
from __future__ import annotations

import base64
import logging
import time
from types import SimpleNamespace
from unittest.mock import patch

import jwt
import pytest
import requests

from backend import staging_auth


STAGING_URL = "https://stagingproj123456.supabase.co"
PUB_KEY = "sb_publishable_staging_test_key"
USER_A_ID = "00000000-0000-4000-8000-0000000000a1"
USER_B_ID = "00000000-0000-4000-8000-0000000000b2"
PASS_A = "SuperSecret-StagingPassA!99"
PASS_B = "SuperSecret-StagingPassB!99"


def _make_test_jwt(
    sub: str | None = USER_A_ID,
    *,
    exp_offset: int | None = 3600,
    is_anonymous: bool = False,
) -> str:
    now = int(time.time())
    payload: dict[str, object] = {
        "iat": now,
        "aud": "authenticated",
        "role": "authenticated",
        "iss": f"{STAGING_URL}/auth/v1",
    }
    if sub is not None:
        payload["sub"] = sub
    if exp_offset is not None:
        payload["exp"] = now + exp_offset
    if is_anonymous:
        payload["is_anonymous"] = True
    return jwt.encode(payload, "unit-test-hmac-secret-at-least-32-bytes", algorithm="HS256")


def _configure_env(monkeypatch, github_env_file):
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("RG_STAGING_PROJECT_ALLOWLIST", "stagingproj123456")
    monkeypatch.setenv("TEST_SUPABASE_URL", STAGING_URL)
    monkeypatch.setenv("TEST_SUPABASE_PUBLISHABLE_KEY", PUB_KEY)
    monkeypatch.setenv("TEST_SUPABASE_USER_A_EMAIL", "stage-a@example.com")
    monkeypatch.setenv("TEST_SUPABASE_USER_A_PASSWORD", PASS_A)
    monkeypatch.setenv("TEST_SUPABASE_USER_B_EMAIL", "stage-b@example.com")
    monkeypatch.setenv("TEST_SUPABASE_USER_B_PASSWORD", PASS_B)
    monkeypatch.setenv("GITHUB_ENV", str(github_env_file))


def test_mint_staging_jwts_success_masks_writes_github_env_and_verifies_headers(monkeypatch, tmp_path, capsys):
    env_file = tmp_path / "github.env"
    _configure_env(monkeypatch, env_file)
    tok_a = _make_test_jwt(USER_A_ID)
    tok_b = _make_test_jwt(USER_B_ID)
    refresh_a = "refresh-canary-secret-a"
    refresh_b = "refresh-canary-secret-b"

    recorded_calls: list[dict] = []

    def _fake_post(url: str, *, json=None, headers=None, timeout=None):
        recorded_calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        if json["email"] == "stage-a@example.com":
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"access_token": tok_a, "refresh_token": refresh_a, "user": {"id": USER_A_ID}},
            )
        if json["email"] == "stage-b@example.com":
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"access_token": tok_b, "refresh_token": refresh_b, "user": {"id": USER_B_ID}},
            )
        raise AssertionError(f"Unexpected email: {json}")

    with patch("backend.staging_auth.requests.post", side_effect=_fake_post):
        uid_a, uid_b = staging_auth.mint_and_export_staging_jwts()

    assert (uid_a, uid_b) == (USER_A_ID, USER_B_ID)
    assert len(recorded_calls) == 2
    for call in recorded_calls:
        assert call["url"] == f"{STAGING_URL}/auth/v1/token?grant_type=password"
        assert call["headers"] == {"apikey": PUB_KEY, "Content-Type": "application/json"}
        assert "Authorization" not in call["headers"]

    env_text = env_file.read_text(encoding="utf-8")
    assert f"TEST_SUPABASE_USER_A_JWT={tok_a}\n" in env_text
    assert f"TEST_STATUS_OWNER_ID={uid_a}\n" in env_text
    assert f"TEST_SUPABASE_USER_B_JWT={tok_b}\n" in env_text
    assert refresh_a not in env_text
    assert refresh_b not in env_text
    assert PASS_A not in env_text
    assert PASS_B not in env_text

    out = capsys.readouterr().out
    assert f"::add-mask::{tok_a}" in out
    assert f"::add-mask::{tok_b}" in out
    assert refresh_a not in out
    assert refresh_b not in out
    assert PASS_A not in out
    assert PASS_B not in out


def test_mint_staging_jwts_failed_auth_and_no_secret_leakage(monkeypatch, tmp_path, caplog, capsys):
    env_file = tmp_path / "github.env"
    _configure_env(monkeypatch, env_file)
    caplog.set_level(logging.DEBUG)

    def _fail_post(url: str, *, json=None, headers=None, timeout=None):
        return SimpleNamespace(
            status_code=400,
            text=f"invalid_grant password={PASS_A} refresh=canary",
            json=lambda: {"error": "invalid_grant"},
        )

    def _ok_settings_get(url: str, **_kw):
        assert url == f"{STAGING_URL}/auth/v1/settings"
        return SimpleNamespace(status_code=200, json=lambda: {"external": {"email": True}})

    with (
        patch("backend.staging_auth.requests.post", side_effect=_fail_post),
        patch("backend.staging_auth.requests.get", side_effect=_ok_settings_get),
        pytest.raises(staging_auth.StagingAuthError, match="HTTP 400") as exc_info,
    ):
        staging_auth.mint_and_export_staging_jwts()

    err_msg = str(exc_info.value)
    assert "invalid_credentials" in err_msg
    assert "TEST_SUPABASE_USER_A" in err_msg and "TEST_SUPABASE_USER_B" in err_msg
    assert PASS_A not in err_msg and PASS_B not in err_msg and PUB_KEY not in err_msg
    assert "refresh=canary" not in err_msg
    assert not env_file.exists()
    captured = capsys.readouterr()
    assert PASS_A not in caplog.text + captured.out + captured.err
    assert PUB_KEY not in caplog.text + captured.out + captured.err


def test_mint_staging_jwts_network_failure_does_not_leak(monkeypatch, tmp_path):
    env_file = tmp_path / "github.env"
    _configure_env(monkeypatch, env_file)

    with (
        patch("backend.staging_auth.requests.post", side_effect=requests.Timeout(f"timeout for {PASS_A}")),
        pytest.raises(staging_auth.StagingAuthError, match="Timeout") as exc_info,
    ):
        staging_auth.mint_and_export_staging_jwts()

    assert PASS_A not in str(exc_info.value)
    assert not env_file.exists()


@pytest.mark.parametrize(
    "missing_var",
    [
        "TEST_SUPABASE_USER_A_EMAIL",
        "TEST_SUPABASE_USER_A_PASSWORD",
        "TEST_SUPABASE_USER_B_EMAIL",
        "TEST_SUPABASE_USER_B_PASSWORD",
        "TEST_SUPABASE_PUBLISHABLE_KEY",
        "GITHUB_ENV",
    ],
)
def test_mint_staging_jwts_rejects_missing_credentials_or_env_file(monkeypatch, tmp_path, missing_var):
    env_file = tmp_path / "github.env"
    _configure_env(monkeypatch, env_file)
    monkeypatch.delenv(missing_var, raising=False)

    with (
        patch("backend.staging_auth.requests.post", side_effect=AssertionError("Must not call network when missing config")),
        pytest.raises(staging_auth.StagingAuthError),
    ):
        staging_auth.mint_and_export_staging_jwts()
    assert not env_file.exists()


def test_mint_staging_jwts_rejects_missing_access_token(monkeypatch, tmp_path):
    env_file = tmp_path / "github.env"
    _configure_env(monkeypatch, env_file)

    def _no_token_post(url: str, **_kw):
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"token_type": "bearer", "user": {"id": USER_A_ID}},
        )

    with (
        patch("backend.staging_auth.requests.post", side_effect=_no_token_post),
        pytest.raises(staging_auth.StagingAuthError, match="missing access_token"),
    ):
        staging_auth.mint_and_export_staging_jwts()
    assert not env_file.exists()


def test_mint_staging_jwts_rejects_same_user_id_and_anonymous_accounts(monkeypatch, tmp_path):
    env_file = tmp_path / "github.env"
    _configure_env(monkeypatch, env_file)
    tok_same = _make_test_jwt(USER_A_ID)

    def _same_user_post(url: str, *, json=None, **_kw):
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"access_token": tok_same, "user": {"id": USER_A_ID}},
        )

    with (
        patch("backend.staging_auth.requests.post", side_effect=_same_user_post),
        pytest.raises(staging_auth.StagingAuthError, match="same user ID"),
    ):
        staging_auth.mint_and_export_staging_jwts()
    assert not env_file.exists()

    # Reject anonymous accounts
    tok_anon = _make_test_jwt(USER_A_ID, is_anonymous=True)

    def _anon_post(url: str, **_kw):
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"access_token": tok_anon, "user": {"id": USER_A_ID, "is_anonymous": True}},
        )

    with (
        patch("backend.staging_auth.requests.post", side_effect=_anon_post),
        pytest.raises(staging_auth.StagingAuthError, match="anonymous"),
    ):
        staging_auth.mint_and_export_staging_jwts()
    assert not env_file.exists()


def test_mint_staging_jwts_blocks_production_ref(monkeypatch, tmp_path):
    env_file = tmp_path / "github.env"
    _configure_env(monkeypatch, env_file)
    monkeypatch.setenv("TEST_SUPABASE_URL", "https://uhwsbovuzmwvbgrynfiy.supabase.co")

    with (
        patch("backend.staging_auth.requests.post", side_effect=AssertionError("Must block prod before HTTP")),
        pytest.raises(staging_auth.StagingAuthError, match="production"),
    ):
        staging_auth.mint_and_export_staging_jwts()


@pytest.mark.parametrize(
    ("bad_token", "expected_match"),
    [
        ("opaque-non-jwt-canary-token", "3-segment JWT"),
        ("only.two", "3-segment JWT"),
        ("one.two.three.four", "3-segment JWT"),
        ("hdr..sig", "3-segment JWT"),
        ("!!!notb64.eyJzdWIiOiJhIn0.sig", "malformed JWT"),
        (
            base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode().rstrip("=")
            + "."
            + base64.urlsafe_b64encode(b"not-json-payload").decode().rstrip("=")
            + ".sig",
            "malformed JWT",
        ),
    ],
)
def test_mint_staging_jwts_rejects_non_jwt_and_malformed_tokens_without_leak(
    monkeypatch, tmp_path, caplog, capsys, bad_token, expected_match
):
    env_file = tmp_path / "github.env"
    _configure_env(monkeypatch, env_file)
    caplog.set_level(logging.DEBUG)

    def _bad_token_post(url: str, *, json=None, **_kw):
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"access_token": bad_token, "user": {"id": USER_A_ID}},
        )

    with (
        patch("backend.staging_auth.requests.post", side_effect=_bad_token_post),
        pytest.raises(staging_auth.StagingAuthError, match=expected_match) as exc_info,
    ):
        staging_auth.mint_and_export_staging_jwts()

    assert not env_file.exists()
    combined = str(exc_info.value) + caplog.text + capsys.readouterr().out
    assert bad_token not in combined
    assert PASS_A not in combined
    assert PUB_KEY not in combined


def test_mint_staging_jwts_rejects_missing_sub_missing_exp_expired_and_mismatched_user(
    monkeypatch, tmp_path, caplog, capsys
):
    env_file = tmp_path / "github.env"
    _configure_env(monkeypatch, env_file)
    caplog.set_level(logging.DEBUG)

    bad_cases = [
        (_make_test_jwt(sub=None, exp_offset=3600), {"id": USER_A_ID}, "subject claim"),
        (_make_test_jwt(sub="   ", exp_offset=3600), {"id": USER_A_ID}, "subject claim"),
        (_make_test_jwt(sub=USER_A_ID, exp_offset=None), {"id": USER_A_ID}, "expiry claim"),
        (_make_test_jwt(sub=USER_A_ID, exp_offset=-60), {"id": USER_A_ID}, "expired"),
        (_make_test_jwt(sub=USER_A_ID, exp_offset=3600), {"id": USER_B_ID}, "Mismatched user identity"),
        (_make_test_jwt(sub=USER_A_ID, exp_offset=3600), {}, "did not include a user ID"),
    ]

    for bad_tok, user_obj, expected_match in bad_cases:
        def _post_case(url: str, *, _tok=bad_tok, _u=user_obj, **_kw):
            return SimpleNamespace(
                status_code=200,
                json=lambda: {"access_token": _tok, "user": _u},
            )

        with (
            patch("backend.staging_auth.requests.post", side_effect=_post_case),
            pytest.raises(staging_auth.StagingAuthError, match=expected_match) as exc_info,
        ):
            staging_auth.mint_and_export_staging_jwts()

        assert not env_file.exists()
        combined = str(exc_info.value) + caplog.text + capsys.readouterr().out
        assert bad_tok not in combined
        assert PASS_A not in combined
        assert PUB_KEY not in combined


@pytest.mark.parametrize(
    ("token_status", "token_body", "settings_status", "settings_body", "expected_category"),
    [
        (400, {"error_code": "invalid_credentials", "msg": f"Invalid login credentials secret={PASS_A}"}, 200, {"external": {"email": True}}, "invalid_credentials"),
        (400, {"error_code": "email_not_confirmed", "msg": "Email not confirmed"}, 200, {"external": {"email": True}}, "email_not_confirmed"),
        (400, {"error_code": "email_provider_disabled", "msg": "Email logins are disabled"}, 200, {"external": {"email": False}}, "email_provider_disabled"),
        (400, {"error_code": "invalid_credentials"}, 200, {"external": {"email": False}}, "email_provider_disabled"),
        (401, {"message": f"Invalid API key {PUB_KEY}"}, 401, {"message": "Invalid API key"}, "invalid_api_key"),
        (404, {"message": "Not Found"}, 404, {"message": "Not Found"}, "wrong_project_url"),
        (502, {"message": f"Bad Gateway raw={PASS_A}"}, 200, {"external": {"email": True}}, "unexpected_auth_response"),
    ],
)
def test_mint_staging_jwts_diagnostic_categories_without_secret_leaks(
    monkeypatch,
    tmp_path,
    caplog,
    capsys,
    token_status,
    token_body,
    settings_status,
    settings_body,
    expected_category,
):
    env_file = tmp_path / "github.env"
    _configure_env(monkeypatch, env_file)
    caplog.set_level(logging.DEBUG)

    def _post_err(url: str, *, json=None, headers=None, **_kw):
        assert url == f"{STAGING_URL}/auth/v1/token?grant_type=password"
        assert headers == {"apikey": PUB_KEY, "Content-Type": "application/json"}
        assert set(json.keys()) == {"email", "password"}
        return SimpleNamespace(status_code=token_status, json=lambda: token_body)

    def _get_settings(url: str, *, headers=None, **_kw):
        assert url == f"{STAGING_URL}/auth/v1/settings"
        assert headers == {"apikey": PUB_KEY, "Accept": "application/json"}
        return SimpleNamespace(status_code=settings_status, json=lambda: settings_body)

    with (
        patch("backend.staging_auth.requests.post", side_effect=_post_err),
        patch("backend.staging_auth.requests.get", side_effect=_get_settings),
        pytest.raises(staging_auth.StagingAuthError, match=expected_category) as exc_info,
    ):
        staging_auth.mint_and_export_staging_jwts()

    assert not env_file.exists()
    combined = str(exc_info.value) + caplog.text + capsys.readouterr().out
    assert PASS_A not in combined
    assert PASS_B not in combined
    assert PUB_KEY not in combined


def test_mint_staging_jwts_checks_user_b_separately_and_flags_shape_anomalies(monkeypatch, tmp_path):
    env_file = tmp_path / "github.env"
    _configure_env(monkeypatch, env_file)
    monkeypatch.setenv("TEST_SUPABASE_USER_A_EMAIL", " stage-a@example.com ")
    monkeypatch.setenv("TEST_SUPABASE_USER_A_PASSWORD", PASS_A + "\n")
    tok_b = _make_test_jwt(USER_B_ID)

    def _a_fails_b_ok(url: str, *, json=None, **_kw):
        if json["email"] == "stage-a@example.com":
            return SimpleNamespace(status_code=400, json=lambda: {"error_code": "invalid_credentials"})
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"access_token": tok_b, "user": {"id": USER_B_ID}},
        )

    def _ok_settings(url: str, **_kw):
        return SimpleNamespace(status_code=200, json=lambda: {"external": {"email": True}})

    with (
        patch("backend.staging_auth.requests.post", side_effect=_a_fails_b_ok),
        patch("backend.staging_auth.requests.get", side_effect=_ok_settings),
        pytest.raises(staging_auth.StagingAuthError) as exc_info,
    ):
        staging_auth.mint_and_export_staging_jwts()

    msg = str(exc_info.value)
    assert "TEST_SUPABASE_USER_A" in msg
    assert "invalid_credentials" in msg
    assert "password_has_newline=True" in msg
    assert "email_had_whitespace=True" in msg
    assert "TEST_SUPABASE_USER_B authenticated successfully" in msg
    assert PASS_A not in msg and tok_b not in msg
    assert not env_file.exists()
