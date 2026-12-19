"""Base provider interface and shared transport helpers."""

from __future__ import annotations

import abc
import json
import math
import os
import re
import socket
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from modelusage_service.core import redact_text, utc_now

HTTP_TIMEOUT = 10
BACKOFF_SECONDS = 60


class SourceError(Exception):
    def __init__(self, message: str, retryable: bool = False, retry_after: float | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after


def _retry_after_seconds(headers: Any) -> float | None:
    """Delta-seconds Retry-After value; HTTP-date and malformed values are ignored."""
    try:
        seconds = float(headers.get("Retry-After"))
    except (AttributeError, TypeError, ValueError):
        return None
    return seconds if math.isfinite(seconds) and seconds > 0 else None


def _http_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = HTTP_TIMEOUT,
    method: str = "GET",
    body: Any = None,
    form: dict[str, str] | None = None,
) -> Any:
    hdrs = dict(headers or {})
    data: bytes | None = None
    verb = method
    if form is not None:
        data = urllib.parse.urlencode(form).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
        verb = "POST"
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
        verb = "POST" if method == "GET" else method
    req = urllib.request.Request(url, data=data, headers=hdrs, method=verb)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if not raw:
                return {}
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        retryable = exc.code in (429, 500, 502, 503, 504)
        raise SourceError(
            f"HTTP {exc.code} from {url.split('?', 1)[0]}",
            retryable=retryable,
            retry_after=_retry_after_seconds(exc.headers),
        ) from exc
    except (urllib.error.URLError, TimeoutError, socket.timeout, json.JSONDecodeError) as exc:
        raise SourceError(f"{type(exc).__name__} contacting {url.split('?', 1)[0]}", retryable=True) from exc


def _loopback_json(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = HTTP_TIMEOUT,
    method: str = "POST",
    body: Any = None,
) -> Any:
    parsed = urllib.parse.urlparse(url)
    if parsed.hostname != "127.0.0.1" or parsed.scheme not in {"http", "https"}:
        raise SourceError("Antigravity local API URL must use loopback")
    data = json.dumps(body or {}).encode("utf-8")
    hdrs = {"Content-Type": "application/json", "Connect-Protocol-Version": "1", **(headers or {})}
    request = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    context = None
    if parsed.scheme == "https":
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise SourceError(f"Antigravity local API returned HTTP {exc.code}", retryable=True) from exc
    except (urllib.error.URLError, TimeoutError, socket.timeout, json.JSONDecodeError, ssl.SSLError) as exc:
        raise SourceError(f"{type(exc).__name__} contacting Antigravity local API", retryable=True) from exc


def _safe_stderr(text: str | None, limit: int = 200) -> str:
    """One-line, redacted, truncated child stderr for error strings."""
    if not text:
        return ""
    line = " ".join(str(text).split())
    line = re.sub(r"\b(ya29\.|1//)[A-Za-z0-9._\-]+", "<redacted>", line)
    line = re.sub(r"(?i)(token|secret|password|key)([=:\s]+)\S+", r"\1\2<redacted>", line)
    line = redact_text(line)
    return line[:limit] + ("..." if len(line) > limit else "")


def _child_env(drop: tuple[str, ...]) -> dict[str, str]:
    env = dict(os.environ)
    for key in drop:
        env.pop(key, None)
    return env


@dataclass
class ProviderContext:
    home: Path
    now: datetime
    options: dict[str, Any] = field(default_factory=dict)
    fetch: Callable[..., Any] = _http_json
    loopback_fetch: Callable[..., Any] = _loopback_json
    credentials: dict[str, str] = field(default_factory=dict)
    codex_server: Any = None
    backed_off_fn: Callable[[str], bool] | None = None
    mark_backoff_fn: Callable[[str, SourceError], None] | None = None
    last_error: dict[str, str] = field(default_factory=dict)
    retain_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    part_or_stale_fn: Callable[[str, str, dict[str, Any]], dict[str, Any]] | None = None
    antigravity_probe: Callable[[], tuple[Any, Any]] | None = None
    agy_cli_probe: Callable[[], tuple[Any, Any]] | None = None

    def backed_off(self, name: str) -> bool:
        if self.backed_off_fn is not None:
            return self.backed_off_fn(name)
        return False

    def mark_backoff(self, name: str, exc: SourceError) -> None:
        if self.mark_backoff_fn is not None:
            self.mark_backoff_fn(name, exc)
        self.last_error[name] = str(exc)

    def retain(self, card: dict[str, Any]) -> dict[str, Any]:
        if self.retain_fn is not None:
            return self.retain_fn(card)
        return card

    def part_or_stale(self, pid: str, name: str, current: dict[str, Any]) -> dict[str, Any]:
        if self.part_or_stale_fn is not None:
            return self.part_or_stale_fn(pid, name, current)
        return current


class BaseProvider(abc.ABC):
    id: str
    title: str

    def __init__(self, options: dict[str, Any] | None = None):
        self.options = dict(options or {})

    @abc.abstractmethod
    def collect(self, ctx: ProviderContext) -> dict[str, Any]:
        """Collect provider usage and return a provider card dictionary."""
        ...


Provider = BaseProvider
