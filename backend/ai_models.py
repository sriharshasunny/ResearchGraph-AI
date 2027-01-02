"""Gemini text model routing preferences and process-local health tracking."""
from __future__ import annotations

from collections import OrderedDict
from contextvars import ContextVar
from dataclasses import dataclass
import os
from threading import Lock
import time

import requests
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool

try:
    from .auth import AuthConfigurationError, AuthenticatedCaller, _supabase_url
except ImportError:
    from auth import AuthConfigurationError, AuthenticatedCaller, _supabase_url


class ModelPreference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str | None = Field(default=None, max_length=120)
    fallback: StrictBool = True


def models() -> tuple[str, ...]:
    """Ordered operator-configured Gemini text models of compatible capability."""
    return tuple(dict.fromkeys(
        item.strip() for item in os.getenv("GEMINI_TEXT_MODELS", "").split(",") if item.strip()
    ))


def preferences(caller: AuthenticatedCaller, update: ModelPreference | None = None) -> ModelPreference:
    allowed = models()
    if update and update.model is not None and update.model not in allowed:
        raise HTTPException(422, "Choose a configured Gemini text model.")
    response = None
    try:
        response = requests.request(
            "PUT" if update else "GET",
            f"{_supabase_url()}/auth/v1/user",
            headers={
                "Authorization": f"Bearer {caller.access_token}",
                "apikey": os.environ["SUPABASE_PUBLISHABLE_KEY"],
            },
            json={"data": {"researchgraph_ai": update.model_dump()}} if update else None,
            timeout=(3, 5),
            allow_redirects=False,
        )
        response.raise_for_status()
        user = response.json()
        if response.status_code != 200 or user.get("id") != caller.user_id:
            raise ValueError("Unexpected preference response")
        stored = (user.get("user_metadata") or {}).get("researchgraph_ai") or {}
    except (AuthConfigurationError, KeyError, AttributeError, ValueError, requests.RequestException):
        raise HTTPException(503, "AI preferences are temporarily unavailable.") from None
    finally:
        close_fn = getattr(response, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass
    # User metadata is editable by its owner; revalidate on every read before routing.
    if not isinstance(stored, dict):
        return ModelPreference()
    selection = stored.get("model")
    fallback = stored.get("fallback")
    return ModelPreference(
        model=selection if isinstance(selection, str) and selection in allowed else None,
        fallback=fallback if isinstance(fallback, bool) else True,
    )


@dataclass
class Routing:
    owner: str
    candidates: tuple[str, ...]
    fallback: bool
    result: dict | None = None

    def record(self, status: str, model: str, **details) -> None:
        self.result = {"status": status, "model": model, **details}
        with _health_lock:
            _health[self.owner] = (time.monotonic(), self.result)
            _health.move_to_end(self.owner)
            if len(_health) > 512:
                _health.popitem(last=False)


route: ContextVar[Routing | None] = ContextVar("gemini_text_route", default=None)
_health_lock = Lock()
_health: OrderedDict[str, tuple[float, dict]] = OrderedDict()


def health(owner: str) -> dict | None:
    with _health_lock:
        entry = _health.get(owner)
        return entry[1] if entry and time.monotonic() - entry[0] < 300 else None
