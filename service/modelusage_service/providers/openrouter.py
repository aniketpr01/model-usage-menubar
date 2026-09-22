"""OpenRouter provider collecting credits and key spend."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from modelusage_service.core import (
    finite_number,
    isoformat,
    parse_timestamp,
    percent_remaining,
    percent_used,
    provider_card,
    remaining_amount,
    window,
)
from modelusage_service.providers.base import (
    HTTP_TIMEOUT,
    BaseProvider,
    ProviderContext,
    SourceError,
)

OPENROUTER_CREDITS = "https://openrouter.ai/api/v1/credits"
OPENROUTER_KEY = "https://openrouter.ai/api/v1/key"


def parse_openrouter(credits_payload: Any, key_payload: Any, now: datetime | None = None) -> dict[str, Any]:
    credits = (credits_payload or {}).get("data") if isinstance(credits_payload, dict) else None
    key = (key_payload or {}).get("data") if isinstance(key_payload, dict) else None
    windows = []
    metrics: dict[str, Any] = {}
    notes = [
        "OpenRouter credits and key usage are account/key scoped, not DeepSeek-model-specific.",
        "These are cash credits, not a subscription allowance.",
    ]
    if isinstance(credits, dict):
        total = finite_number(credits.get("total_credits"))
        used = finite_number(credits.get("total_usage"))
        windows.append(
            window(
                id="openrouter-account-credits",
                label="OpenRouter account credits",
                kind="cash_balance",
                unit="usd",
                used=used,
                total=total,
                remaining=remaining_amount(used, total),
                used_percent=percent_used(used, total),
                remaining_percent=percent_remaining(used, total),
                now=now,
            )
        )
    if isinstance(key, dict):
        metrics["keyLabelPresent"] = bool(key.get("label"))
        metrics["isFreeTier"] = key.get("is_free_tier")
        metrics["limitReset"] = key.get("limit_reset")
        limit = finite_number(key.get("limit"))
        limit_remaining = finite_number(key.get("limit_remaining"))
        if limit is None and key.get("limit") is None:
            notes.append("This API key has no per-key credit cap (limit is null), not an unlimited subscription.")
        elif limit is not None:
            used = None if limit_remaining is None else max(0.0, limit - limit_remaining)
            windows.append(
                window(
                    id="openrouter-key-cap",
                    label="This API key credit cap",
                    kind="cash_balance",
                    unit="usd",
                    used=used,
                    total=limit,
                    remaining=limit_remaining,
                    now=now,
                )
            )
        for period, label in (
            ("usage_daily", "Key spend today (UTC)"),
            ("usage_weekly", "Key spend this UTC week"),
            ("usage_monthly", "Key spend this UTC month"),
            ("usage", "Key spend all-time"),
        ):
            amount = finite_number(key.get(period))
            windows.append(
                window(
                    id=f"openrouter-{period}",
                    label=label,
                    kind="cash_balance",
                    unit="usd",
                    used=amount,
                    notes="USD charged to this key when the field is present. Shared across every model the key calls.",
                    now=now,
                )
            )
    return {"windows": windows, "metrics": metrics, "notes": notes}


class OpenRouterProvider(BaseProvider):
    id = "openrouter"
    title = "DeepSeek V4.1 Flash (OpenRouter)"

    def collect(self, ctx: ProviderContext) -> dict[str, Any]:
        now = ctx.now
        source = "OpenRouter GET /api/v1/credits and /api/v1/key"
        title = self.title
        key = ctx.credentials.get("OPENROUTER_API_KEY") or ""

        if not key:
            return provider_card(
                id="openrouter",
                title=title,
                status="unavailable",
                scope="openrouter_account_and_key",
                source=source,
                source_timestamp=now,
                error="OPENROUTER_API_KEY is not present in ~/.env",
            )
        if ctx.backed_off("openrouter"):
            return provider_card(
                id="openrouter",
                title=title,
                status="error",
                scope="openrouter_account_and_key",
                source=source,
                source_timestamp=now,
                error=f"Backoff after: {ctx.last_error.get('openrouter')}",
            )

        headers = {"Authorization": f"Bearer {key}"}
        credits_part: dict[str, Any] = {
            "status": "unavailable",
            "windows": [],
            "metrics": {},
            "notes": [],
            "error": None,
            "sourceTimestamp": isoformat(now),
        }
        key_part: dict[str, Any] = {
            "status": "unavailable",
            "windows": [],
            "metrics": {},
            "notes": [],
            "error": None,
            "sourceTimestamp": isoformat(now),
        }

        try:
            credits = ctx.fetch(OPENROUTER_CREDITS, headers=headers, timeout=HTTP_TIMEOUT)
            parsed = parse_openrouter(credits, None, now=now)
            credits_part["windows"] = parsed["windows"]
            credits_part["metrics"] = parsed["metrics"]
            credits_part["notes"] = parsed["notes"]
            credits_part["status"] = "ok"
        except SourceError as exc:
            if exc.retryable:
                ctx.mark_backoff("openrouter", exc)
            credits_part["status"] = "error"
            credits_part["error"] = str(exc)

        try:
            keyinfo = ctx.fetch(OPENROUTER_KEY, headers=headers, timeout=HTTP_TIMEOUT)
            parsed = parse_openrouter(None, keyinfo, now=now)
            key_part["windows"] = parsed["windows"]
            key_part["metrics"] = parsed["metrics"]
            key_part["notes"] = parsed["notes"]
            key_part["status"] = "ok"
        except SourceError as exc:
            if exc.retryable:
                ctx.mark_backoff("openrouter", exc)
            key_part["status"] = "error"
            key_part["error"] = str(exc)

        credits_part = ctx.part_or_stale("openrouter", "credits", credits_part)
        key_part = ctx.part_or_stale("openrouter", "key", key_part)
        windows = list(credits_part.get("windows") or []) + list(key_part.get("windows") or [])
        metrics = {**(credits_part.get("metrics") or {}), **(key_part.get("metrics") or {})}
        notes = list(credits_part.get("notes") or []) + list(key_part.get("notes") or [])
        errors = [e for e in (credits_part.get("error"), key_part.get("error")) if e]
        primary = credits_part.get("status") or "unavailable"
        if primary == "unavailable" and key_part.get("status") == "ok":
            primary = "ok"
        status = "ok" if primary == "ok" else ("stale" if primary == "stale" else ("error" if primary == "error" else "unavailable"))
        if key_part.get("status") == "stale" and status == "ok":
            notes.append("Key usage last-good retained; latest key poll failed.")
        observed = parse_timestamp(credits_part.get("sourceTimestamp")) or parse_timestamp(key_part.get("sourceTimestamp")) or now

        return provider_card(
            id="openrouter",
            title=title,
            status=status,
            primary_status=primary,
            scope="openrouter_account_and_key",
            display_scope="OpenRouter account and key",
            source=source,
            source_timestamp=observed,
            windows=windows,
            metrics=metrics,
            notes=notes,
            stale=primary == "stale",
            error="; ".join(errors) if errors else None,
        )
