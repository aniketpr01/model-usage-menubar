"""Numbers, redaction, env loading, and snapshot helpers."""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

# Credential *names* only — never match usage counters like promptTokens or refreshSeconds.
SECRET_KEY_RE = re.compile(
    r"(api[_-]?key|^authorization$|secret|^password$|^passwd$|refresh_token|access_token|"
    r"id_token|idToken|accessToken|apiKey|^bearer$|credential)",
    re.I,
)
SECRET_VALUE_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{8,}|or-v1-[A-Za-z0-9]+|xai-[A-Za-z0-9_\-]+|"
    r"Bearer\s+\S+|sk-or-[A-Za-z0-9_\-]+)",
    re.I,
)
ENV_LINE_RE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def isoformat(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def finite_number(value: Any) -> float | None:
    if value is None or value is False:
        return None
    if value is True:
        return None
    if isinstance(value, str):
        text = value.strip()
        if text == "":
            return None
        value = text
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def parse_cent(value: Any) -> float | None:
    """USD cents from a protobuf Cent object.

    An existing object (`{}` or `{"val": n}`) is a number; proto3 omits 0 so `{}` is 0.
    Absent/null/non-object values are unknown — never coerced to zero.
    """
    if value is None or value is True or value is False:
        return None
    if isinstance(value, dict):
        if "val" not in value:
            return 0.0 if len(value) == 0 else None
        return finite_number(value.get("val"))
    return finite_number(value)


def cents_to_dollars(value: Any) -> float | None:
    cents = parse_cent(value)
    if cents is None:
        return None
    return cents / 100.0


def sum_known(values: Iterable[Any]) -> tuple[float | None, bool]:
    """Sum finite numbers. Returns (sum, partial). All-unknown => (None, False)."""
    known: list[float] = []
    missing = False
    for value in values:
        number = finite_number(value)
        if number is None:
            missing = True
        else:
            known.append(number)
    if not known:
        return None, False
    return sum(known), missing


def percent_used(used: Any, total: Any) -> float | None:
    used_n = finite_number(used)
    total_n = finite_number(total)
    if used_n is None or total_n is None or total_n <= 0:
        return None
    return max(0.0, min(100.0, (used_n / total_n) * 100.0))


def percent_remaining(used: Any, total: Any) -> float | None:
    used_pct = percent_used(used, total)
    if used_pct is None:
        return None
    return max(0.0, min(100.0, 100.0 - used_pct))


def remaining_amount(used: Any, total: Any) -> float | None:
    used_n = finite_number(used)
    total_n = finite_number(total)
    if used_n is None or total_n is None:
        return None
    return max(0.0, total_n - used_n)


def remaining_from_used_percent(used_percent: Any) -> float | None:
    pct = finite_number(used_percent)
    if pct is None:
        return None
    return max(0.0, min(100.0, 100.0 - pct))


def parse_timestamp(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    number = finite_number(value)
    if number is not None:
        if number > 1e12:
            number = number / 1000.0
        try:
            return datetime.fromtimestamp(number, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return None


def countdown_seconds(resets_at: datetime | None, now: datetime | None = None) -> int | None:
    if resets_at is None:
        return None
    now = now or utc_now()
    return int((resets_at - now).total_seconds())


def format_countdown(seconds: int | None) -> str | None:
    if seconds is None:
        return None
    sign = "-" if seconds < 0 else ""
    remaining = abs(seconds)
    days, rem = divmod(remaining, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days:
        return f"{sign}{days}d {hours}h {minutes}m"
    if hours:
        return f"{sign}{hours}h {minutes}m"
    if minutes:
        return f"{sign}{minutes}m {secs}s"
    return f"{sign}{secs}s"


def usd_from_ticks(ticks: Any, ticks_per_usd: float = 1e10) -> float | None:
    number = finite_number(ticks)
    if number is None:
        return None
    return number / ticks_per_usd


def load_env_file(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = ENV_LINE_RE.match(line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        env[key] = value
    return env


def load_named_keys_from_text(path: Path, names: Iterable[str]) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    wanted = set(names)
    text = path.read_text(encoding="utf-8", errors="replace")
    for name in wanted:
        match = re.search(
            rf"(?:^|\n)\s*(?:export\s+)?{re.escape(name)}=([^\n]+)",
            text,
        )
        if not match:
            continue
        value = match.group(1).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        env[name] = value
    return env


def load_credentials(home: Path | None = None) -> dict[str, str]:
    home = home or Path.home()
    env: dict[str, str] = {}
    env.update(load_env_file(home / ".env"))
    env.update(load_named_keys_from_text(home / ".zshrc", ("OMNIROUTE_API_KEY",)))
    return env


def redact_text(value: str) -> str:
    return SECRET_VALUE_RE.sub("<redacted>", value)


def redact(value: Any, key_hint: str = "") -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            name = str(key)
            if SECRET_KEY_RE.search(name):
                out[name] = f"<redacted {type(item).__name__}>"
            else:
                out[name] = redact(item, name)
        return out
    if isinstance(value, list):
        return [redact(item, key_hint) for item in value]
    if isinstance(value, str):
        if SECRET_KEY_RE.search(str(key_hint)):
            return "<redacted str>"
        return redact_text(value)
    return value


def json_safe(value: Any) -> Any:
    return json.loads(json.dumps(redact(value), default=str))


def window(
    *,
    id: str,
    label: str,
    kind: str,
    unit: str,
    used: Any = None,
    total: Any = None,
    remaining: Any = None,
    used_percent: Any = None,
    remaining_percent: Any = None,
    resets_at: Any = None,
    notes: str | None = None,
    now: datetime | None = None,
    display_label: str | None = None,
    evidence: str | None = None,
) -> dict[str, Any]:
    used_n = finite_number(used)
    total_n = finite_number(total)
    remaining_n = finite_number(remaining)
    if remaining_n is None and used_n is not None and total_n is not None:
        remaining_n = remaining_amount(used_n, total_n)
    used_pct = finite_number(used_percent)
    remaining_pct = finite_number(remaining_percent)
    if used_pct is None and used_n is not None and total_n is not None:
        used_pct = percent_used(used_n, total_n)
    if remaining_pct is None:
        if used_pct is not None and total_n is None and used_n is None:
            remaining_pct = remaining_from_used_percent(used_pct)
        elif used_n is not None and total_n is not None:
            remaining_pct = percent_remaining(used_n, total_n)
    reset_dt = parse_timestamp(resets_at)
    seconds = countdown_seconds(reset_dt, now=now)
    percent_only = used_n is None and total_n is None and remaining_n is None and used_pct is not None
    remaining_only = remaining_n is not None and used_n is None and total_n is None and used_pct is None
    return {
        "id": id,
        "label": display_label or label,
        "kind": kind,
        "unit": unit,
        "used": used_n,
        "total": total_n,
        "remaining": remaining_n,
        "usedPercent": used_pct,
        "remainingPercent": remaining_pct,
        "resetsAt": isoformat(reset_dt),
        "countdownSeconds": seconds,
        "countdown": format_countdown(seconds),
        "notes": notes,
        "percentOnly": percent_only,
        "remainingOnly": remaining_only,
        "evidence": evidence,
    }


def provider_card(
    *,
    id: str,
    title: str,
    status: str,
    scope: str,
    source: str,
    source_timestamp: datetime | None = None,
    error: str | None = None,
    windows: list[dict[str, Any]] | None = None,
    metrics: dict[str, Any] | None = None,
    models: list[dict[str, Any]] | None = None,
    notes: list[str] | None = None,
    stale: bool = False,
    primary_status: str | None = None,
    display_scope: str | None = None,
) -> dict[str, Any]:
    return {
        "id": id,
        "title": title,
        "status": status,
        "primaryStatus": primary_status or status,
        "stale": stale,
        "scope": display_scope or scope,
        "scopeId": scope,
        "source": source,
        "sourceTimestamp": isoformat(source_timestamp) if source_timestamp else isoformat(utc_now()),
        "error": redact_text(error) if error else None,
        "windows": windows or [],
        "metrics": metrics or {},
        "models": models or [],
        "notes": notes or [],
    }


def snapshot_is_stale(generated_at: datetime | None, now: datetime | None = None, stale_after: int = 90) -> bool:
    if generated_at is None:
        return True
    now = now or utc_now()
    return (now - generated_at).total_seconds() > stale_after
