"""Structured logging with secret redaction, correlation IDs, metrics, and rate limiting."""
from __future__ import annotations

from collections import defaultdict, deque
from contextvars import ContextVar
from datetime import datetime, timezone
import logging
import math
import os
import re
import threading
import time
from typing import Any
import uuid


_REQUEST_ID_VAR: ContextVar[str] = ContextVar("researchgraph_request_id", default="-")

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{8,}", re.I), r"\1[REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"(postgres(?:ql)?://[^:\s/]+:)[^@\s]+(@)", re.I), r"\1[REDACTED]\2"),
    (re.compile(r"([?&](?:token|apikey|api_key|sig|signature|password)=)[^&\s\"']+", re.I), r"\1[REDACTED]"),
    (
        re.compile(r"((?:apikey|api_key|access_token|refresh_token|password|secret)\s*[:=]\s*['\"]?)[^\s,'\";}]+", re.I),
        r"\1[REDACTED]",
    ),
)


def redact_sensitive_text(value: str) -> str:
    """Scrub tokens, API keys, passwords, and signed URL query params before logging."""
    cleaned = str(value or "")
    for pattern, repl in _SECRET_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


class SecretRedactionFilter(logging.Filter):
    """Logging filter that binds active request_id and scrubs secret patterns."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = get_request_id()
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        record.msg = redact_sensitive_text(rendered)
        record.args = ()
        return True


def configure_logging() -> None:
    level_name = (os.getenv("LOG_LEVEL", "INFO") or "INFO").strip().upper()
    level = getattr(logging, level_name, logging.INFO)
    root = logging.getLogger("researchgraph")
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)sZ level=%(levelname)s logger=%(name)s request_id=%(request_id)s %(message)s"
            )
        )
        handler.addFilter(SecretRedactionFilter())
        root.addHandler(handler)
    else:
        for handler in root.handlers:
            if not any(isinstance(f, SecretRedactionFilter) for f in handler.filters):
                handler.addFilter(SecretRedactionFilter())
    root.setLevel(level)


def get_request_id() -> str:
    return _REQUEST_ID_VAR.get()


def set_request_id(request_id: str | None = None):
    cleaned = re.sub(r"[^A-Za-z0-9._\-]", "", (request_id or "").strip())[:64]
    token_val = cleaned or uuid.uuid4().hex[:16]
    return _REQUEST_ID_VAR.set(token_val), token_val


def reset_request_id(ctx_token: Any) -> None:
    _REQUEST_ID_VAR.reset(ctx_token)


class MetricsRegistry:
    """Thread-safe bounded in-process counter & latency registry."""

    def __init__(self, *, max_samples_per_metric: int = 500) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, int] = defaultdict(int)
        self._latencies_ms: dict[str, deque[float]] = defaultdict(
            lambda: deque(maxlen=max_samples_per_metric)
        )

    def inc(self, name: str, delta: int = 1) -> None:
        with self._lock:
            self._counters[name] += int(delta)

    def observe_ms(self, name: str, value_ms: float) -> None:
        if not math.isfinite(value_ms) or value_ms < 0:
            return
        with self._lock:
            self._latencies_ms[name].append(round(float(value_ms), 3))

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            lat_summary: dict[str, dict[str, float | int]] = {}
            for key, samples in self._latencies_ms.items():
                ordered = sorted(samples)
                n = len(ordered)
                if n == 0:
                    continue
                p50 = ordered[min(n - 1, int(0.50 * (n - 1)))]
                p95 = ordered[min(n - 1, int(0.95 * (n - 1)))]
                lat_summary[key] = {
                    "count": n,
                    "p50_ms": round(p50, 2),
                    "p95_ms": round(p95, 2),
                    "max_ms": round(ordered[-1], 2),
                }
            return {
                "timestamp_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "counters": dict(self._counters),
                "latencies_ms": lat_summary,
            }

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._latencies_ms.clear()


METRICS = MetricsRegistry()


class SlidingWindowRateLimiter:
    """Configurable per-user sliding-window limiter.

    Note: In single-instance Render deployments this enforces strict per-user quotas;
    for multi-worker or horizontally scaled deployments, front this with edge/API-gateway
    rate limiting or a shared Redis store.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(
        self,
        *,
        bucket: str,
        subject: str,
        limit: int,
        window_seconds: int,
        now: float | None = None,
    ) -> tuple[bool, int]:
        ts = time.monotonic() if now is None else float(now)
        cutoff = ts - max(1, int(window_seconds))
        key = (bucket, subject)
        with self._lock:
            q = self._events[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= max(1, int(limit)):
                retry_after = max(1, int(math.ceil((q[0] + window_seconds) - ts)))
                return False, retry_after
            q.append(ts)
            # Prune idle keys periodically to stay memory-bounded
            if len(self._events) > 5000:
                stale = [k for k, dq in self._events.items() if not dq or dq[-1] <= cutoff]
                for k in stale[:1000]:
                    self._events.pop(k, None)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


RATE_LIMITER = SlidingWindowRateLimiter()
