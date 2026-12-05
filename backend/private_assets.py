"""Owner-scoped Supabase Storage helpers for private research PDFs.

All operations use the verified user's access token and RLS policies. No
service-role key is used by this module.
"""
from __future__ import annotations

import os
from pathlib import Path
import uuid
from typing import Any
from urllib.parse import quote, urlparse

import requests

from .auth import AuthenticatedCaller


BUCKET_NAME = "research-papers"
DEFAULT_SIGNED_URL_TTL_SECONDS = 300


class PrivateAssetError(RuntimeError):
    """A private paper asset could not be safely stored or retrieved."""


def _supabase_config() -> tuple[str, str]:
    raw_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    parsed = urlparse(raw_url)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path not in ("", "/")
        or parsed.params
        or parsed.query
        or parsed.fragment
    ):
        raise PrivateAssetError("Supabase private file storage is not configured.")

    key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
    if not key:
        raise PrivateAssetError("Supabase private file storage is not configured.")
    return f"{parsed.scheme}://{parsed.netloc}", key


def _caller_headers(caller: AuthenticatedCaller, publishable_key: str) -> dict[str, str]:
    return {
        "apikey": publishable_key,
        "Authorization": f"Bearer {caller.access_token}",
        "Accept": "application/json",
    }


def _raise_storage_error(response: requests.Response, action: str) -> None:
    if response.status_code in (401, 403):
        raise PrivateAssetError("Your sign-in session cannot access this private paper file.")
    if response.status_code == 404:
        raise PrivateAssetError("The private paper storage bucket is not configured. Apply the private storage migration.")
    if response.status_code >= 400:
        # Do not return provider response bodies: they can contain storage details.
        raise PrivateAssetError(f"Supabase could not {action} the private paper file ({response.status_code}).")


def _delete_storage_object(
    project_url: str,
    headers: dict[str, str],
    storage_path: str,
) -> None:
    try:
        response = requests.delete(
            f"{project_url}/storage/v1/object/{BUCKET_NAME}",
            json={"prefixes": [storage_path]},
            headers={**headers, "Content-Type": "application/json"},
            timeout=(5, 30),
        )
        if response.status_code not in (200, 204, 404):
            response.close()
    except requests.RequestException:
        # Best-effort compensation. Reconciliation can identify orphan storage objects.
        return


def _next_asset_version(
    project_url: str,
    headers: dict[str, str],
    owner_id: str,
    paper_id: str,
) -> int:
    try:
        response = requests.get(
            f"{project_url}/rest/v1/paper_assets",
            params={
                "select": "version_number",
                "owner_id": f"eq.{owner_id}",
                "paper_id": f"eq.{paper_id}",
                "asset_kind": "eq.original_pdf",
                "order": "version_number.desc",
                "limit": "1",
            },
            headers=headers,
            timeout=(5, 15),
        )
    except requests.RequestException as exc:
        raise PrivateAssetError("Could not check the existing private paper file versions.") from exc
    _raise_storage_error(response, "read")
    try:
        rows = response.json()
    except ValueError as exc:
        raise PrivateAssetError("Supabase returned invalid private paper asset metadata.") from exc
    if not isinstance(rows, list):
        raise PrivateAssetError("Supabase returned invalid private paper asset metadata.")
    current = rows[0].get("version_number", 0) if rows else 0
    if isinstance(current, bool) or not isinstance(current, int) or current < 0:
        raise PrivateAssetError("Supabase returned an invalid private paper file version.")
    return current + 1


def upload_private_pdf(
    caller: AuthenticatedCaller,
    *,
    paper_id: str,
    file_path: Path,
    file_name: str,
    byte_size: int,
    checksum_sha256: str,
) -> dict[str, Any]:
    """Upload a PDF to the caller's private bucket and write its paper_assets row."""
    project_url, publishable_key = _supabase_config()
    owner_id = str(uuid.UUID(caller.user_id))
    canonical_paper_id = str(uuid.UUID(paper_id))
    if not file_path.is_file() or byte_size <= 0:
        raise PrivateAssetError("The uploaded PDF is unavailable.")
    if len(checksum_sha256) != 64 or any(ch not in "0123456789abcdef" for ch in checksum_sha256):
        raise PrivateAssetError("The uploaded PDF checksum is invalid.")

    asset_nonce = str(uuid.uuid4())
    storage_path = f"{owner_id}/{canonical_paper_id}/{asset_nonce}.pdf"
    encoded_path = quote(storage_path, safe="/")
    headers = _caller_headers(caller, publishable_key)

    try:
        with file_path.open("rb") as source:
            response = requests.post(
                f"{project_url}/storage/v1/object/{BUCKET_NAME}/{encoded_path}",
                data=source,
                headers={
                    **headers,
                    "Content-Type": "application/pdf",
                    "Content-Length": str(byte_size),
                    "x-upsert": "false",
                },
                timeout=(5, 120),
            )
    except requests.RequestException as exc:
        raise PrivateAssetError("The PDF could not be uploaded to private storage.") from exc
    _raise_storage_error(response, "upload")

    last_error: Exception | None = None
    for _attempt in range(3):
        version_number = _next_asset_version(project_url, headers, owner_id, canonical_paper_id)
        row = {
            "owner_id": owner_id,
            "paper_id": canonical_paper_id,
            "asset_kind": "original_pdf",
            "storage_bucket": BUCKET_NAME,
            "storage_path": storage_path,
            "file_name": Path(file_name).name[:500] or "research-paper.pdf",
            "content_type": "application/pdf",
            "byte_size": byte_size,
            "checksum_sha256": checksum_sha256,
            "version_number": version_number,
        }
        try:
            response = requests.post(
                f"{project_url}/rest/v1/paper_assets",
                json=row,
                headers={
                    **headers,
                    "Content-Type": "application/json",
                    "Prefer": "return=representation",
                },
                timeout=(5, 20),
            )
        except requests.RequestException as exc:
            last_error = exc
            break

        if response.status_code in (200, 201):
            try:
                payload = response.json()
                if isinstance(payload, list) and payload and isinstance(payload[0], dict):
                    return payload[0]
            except ValueError:
                pass
            last_error = PrivateAssetError("Supabase did not confirm the private paper asset record.")
            break
        if response.status_code == 409:
            last_error = PrivateAssetError("The paper file version changed during upload.")
            continue
        try:
            _raise_storage_error(response, "save metadata for")
        except PrivateAssetError as exc:
            last_error = exc
            break

    _delete_storage_object(project_url, headers, storage_path)
    if isinstance(last_error, PrivateAssetError):
        raise last_error
    raise PrivateAssetError("The PDF was stored, but its private asset record could not be saved.") from last_error


def mark_paper_as_private_upload(
    caller: AuthenticatedCaller,
    *,
    paper_id: str,
) -> None:
    """Set the caller-owned paper access state after its private PDF asset is stored."""
    project_url, publishable_key = _supabase_config()
    owner_id = str(uuid.UUID(caller.user_id))
    canonical_paper_id = str(uuid.UUID(paper_id))
    headers = {
        **_caller_headers(caller, publishable_key),
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }
    try:
        response = requests.patch(
            f"{project_url}/rest/v1/papers",
            params={"id": f"eq.{canonical_paper_id}", "owner_id": f"eq.{owner_id}"},
            json={"access_type": "private_upload"},
            headers=headers,
            timeout=(5, 20),
        )
    except requests.RequestException as exc:
        raise PrivateAssetError("Could not update the private paper access status.") from exc
    _raise_storage_error(response, "update")
    try:
        rows = response.json()
    except ValueError as exc:
        raise PrivateAssetError("Supabase returned invalid paper metadata after upload.") from exc
    if not isinstance(rows, list) or not rows:
        raise PrivateAssetError("The paper was not found in the authenticated user's library.")


def create_private_pdf_signed_url(
    caller: AuthenticatedCaller,
    *,
    paper_id: str,
    expires_in: int = DEFAULT_SIGNED_URL_TTL_SECONDS,
) -> str:
    """Return a short-lived signed URL for the latest caller-owned original PDF."""
    project_url, publishable_key = _supabase_config()
    owner_id = str(uuid.UUID(caller.user_id))
    canonical_paper_id = str(uuid.UUID(paper_id))
    headers = _caller_headers(caller, publishable_key)

    try:
        response = requests.get(
            f"{project_url}/rest/v1/paper_assets",
            params={
                "select": "storage_bucket,storage_path",
                "owner_id": f"eq.{owner_id}",
                "paper_id": f"eq.{canonical_paper_id}",
                "asset_kind": "eq.original_pdf",
                "order": "version_number.desc",
                "limit": "1",
            },
            headers=headers,
            timeout=(5, 15),
        )
    except requests.RequestException as exc:
        raise PrivateAssetError("Could not retrieve the private paper file record.") from exc
    _raise_storage_error(response, "read")
    try:
        records = response.json()
    except ValueError as exc:
        raise PrivateAssetError("Supabase returned invalid private paper asset metadata.") from exc
    if not isinstance(records, list) or not records:
        raise FileNotFoundError("No private PDF has been uploaded for this paper.")
    record = records[0]
    bucket = record.get("storage_bucket")
    path = record.get("storage_path")
    if bucket != BUCKET_NAME or not isinstance(path, str) or not path.startswith(f"{owner_id}/{canonical_paper_id}/"):
        raise PrivateAssetError("The private paper file path failed its ownership check.")

    encoded_path = quote(path, safe="/")
    try:
        response = requests.post(
            f"{project_url}/storage/v1/object/sign/{bucket}/{encoded_path}",
            json={"expiresIn": max(60, min(int(expires_in), 900))},
            headers={**headers, "Content-Type": "application/json"},
            timeout=(5, 20),
        )
    except requests.RequestException as exc:
        raise PrivateAssetError("Could not create a temporary private paper link.") from exc
    _raise_storage_error(response, "sign")
    try:
        payload = response.json()
    except ValueError as exc:
        raise PrivateAssetError("Supabase returned an invalid signed file link.") from exc
    signed_path = payload.get("signedURL") if isinstance(payload, dict) else None
    if not isinstance(signed_path, str) or not signed_path.strip():
        raise PrivateAssetError("Supabase did not return a signed private file link.")
    if signed_path.startswith("http://") or signed_path.startswith("https://"):
        signed_url = signed_path
    elif signed_path.startswith("/storage/v1/"):
        signed_url = f"{project_url}{signed_path}"
    else:
        signed_url = f"{project_url}/storage/v1{signed_path if signed_path.startswith('/') else f'/{signed_path}'}"
    return signed_url
