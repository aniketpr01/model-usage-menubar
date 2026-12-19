"""Claude subscription usage provider. Read-only; OAuth material never enters a card."""

from __future__ import annotations

import getpass
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from modelusage_service.core import finite_number, isoformat, provider_card, window
from modelusage_service.providers.base import BaseProvider, ProviderContext, SourceError

CLAUDE_USAGE = "https://api.anthropic.com/api/oauth/usage"
LIMITS = (
    ("five_hour", "claude-five-hour", "Current / 5-hour usage", "session"),
    ("seven_day", "claude-weekly", "Weekly usage (all models)", "weekly_all"),
    ("seven_day_sonnet", "claude-weekly-sonnet", "Weekly Sonnet usage", None),
    ("seven_day_opus", "claude-weekly-opus", "Weekly Opus usage", None),
    ("seven_day_oauth_apps", "claude-weekly-oauth-apps", "Weekly OAuth apps usage", None),
    ("seven_day_cowork", "claude-weekly-cowork", "Weekly Cowork usage", None),
)


def read_claude_oauth(home: Path) -> dict[str, Any]:
    data = None
    if home.resolve() == Path.home().resolve():
        account = getpass.getuser()
        if not re.fullmatch(r"[a-zA-Z0-9._-]+", account):
            account = "claude-code-user"
        try:
            result = subprocess.run(
                [
                    "/usr/bin/security",
                    "find-generic-password",
                    "-a",
                    account,
                    "-s",
                    "Claude Code-credentials",
                    "-w",
                ],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                data = json.loads(result.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            pass
    if data is None:
        try:
            data = json.loads((home / ".claude/.credentials.json").read_text())
        except (OSError, ValueError):
            raise RuntimeError(
                "Claude Code OAuth login unavailable. Sign in with Claude Code using the default account."
            ) from None
    oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
    if not isinstance(oauth, dict) or not isinstance(oauth.get("accessToken"), str) or not oauth["accessToken"]:
        raise RuntimeError("Claude Code subscription OAuth is unavailable; API keys are not used for this card.")
    return {k: oauth.get(k) for k in ("accessToken", "subscriptionType", "rateLimitTier", "expiresAt")}


def _usd_money(value: Any) -> float | None:
    if not isinstance(value, dict) or value.get("currency") != "USD":
        return None
    amount = finite_number(value.get("amount_minor"))
    exponent = value.get("exponent")
    if amount is None or type(exponent) is not int or not 0 <= exponent <= 6:
        return None
    return amount / (10**exponent)


def parse_claude_usage(payload: Any, now: datetime) -> dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    windows = []
    metrics: dict[str, Any] = {"resetCreditAvailability": "Not reported by the Claude usage API"}
    structured = payload.get("limits")
    structured = structured if isinstance(structured, list) else []
    for key, wid, label, kind in LIMITS:
        row = payload.get(key)
        field = "utilization"
        if not isinstance(row, dict) and kind:
            row = next((r for r in structured if isinstance(r, dict) and r.get("kind") == kind), None)
            field = "percent"
        if not isinstance(row, dict):
            continue
        windows.append(
            window(
                id=wid,
                label=label,
                kind="plan_allowance",
                unit="percent",
                used_percent=finite_number(row.get(field)),
                resets_at=row.get("resets_at"),
                evidence=f'Claude OAuth usage: {key if field == "utilization" else "limits." + str(kind)}',
                notes="Shared Claude account allowance; absolute token limits are not reported.",
                now=now,
            )
        )
    # Per-model (or per-surface) weekly caps, e.g. Fable, arrive only in `limits`.
    for row in structured:
        if not isinstance(row, dict) or row.get("kind") != "weekly_scoped":
            continue
        scope = row.get("scope") if isinstance(row.get("scope"), dict) else {}
        names = [
            part.get("display_name")
            for part in (scope.get("model"), scope.get("surface"))
            if isinstance(part, dict) and isinstance(part.get("display_name"), str) and part.get("display_name")
        ]
        if not names:
            continue
        name = " ".join(names)
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        windows.append(
            window(
                id=f"claude-weekly-scoped-{slug}",
                label=f"{name} weekly",
                kind="plan_allowance",
                unit="percent",
                used_percent=finite_number(row.get("percent")),
                resets_at=row.get("resets_at"),
                evidence=f"Claude OAuth usage: limits.weekly_scoped {name}",
                notes="Separate weekly cap for this model; it also counts toward the all-models weekly limit.",
                now=now,
            )
        )
    spend = payload.get("spend")
    extra = payload.get("extra_usage")
    extra = extra if isinstance(extra, dict) else {}
    if isinstance(spend, dict):
        metrics["extraUsageEnabled"] = spend.get("enabled") if type(spend.get("enabled")) is bool else None
        used, total, balance = (_usd_money(spend.get(k)) for k in ("used", "limit", "balance"))
    else:
        metrics["extraUsageEnabled"] = extra.get("is_enabled") if type(extra.get("is_enabled")) is bool else None
        places = extra.get("decimal_places")
        divisor = 10**places if type(places) is int and 0 <= places <= 6 and extra.get("currency") == "USD" else None
        used = finite_number(extra.get("used_credits"))
        total = finite_number(extra.get("monthly_limit"))
        used = used / divisor if used is not None and divisor else None
        total = total / divisor if total is not None and divisor else None
        balance = None
    if used is not None or total is not None:
        windows.append(
            window(
                id="claude-extra-usage",
                label="Extra usage spend / cap",
                kind="cash_balance",
                unit="usd",
                used=used,
                total=total,
                now=now,
                notes="Extra usage is separate from Pro subscription allowance. An absent cap is unknown, not zero.",
            )
        )
    if balance is not None:
        windows.append(
            window(
                id="claude-extra-balance",
                label="Extra usage balance",
                kind="cash_balance",
                unit="usd",
                remaining=balance,
                now=now,
            )
        )
    breakdown = payload.get("seven_day_breakdown")
    rows = breakdown.get("rows") if isinstance(breakdown, dict) else None
    if isinstance(rows, list):
        metrics["weeklyUsageShare"] = [
            {"product": r.get("display_name"), "sharePercent": finite_number(r.get("percent"))}
            for r in rows
            if isinstance(r, dict) and isinstance(r.get("display_name"), str)
        ]
    return {"windows": windows, "metrics": metrics}


def collect_claude(home: Path, fetch: Callable[..., Any], now: datetime) -> dict[str, Any]:
    oauth = read_claude_oauth(home)
    expires_ms = finite_number(oauth.get("expiresAt"))
    if expires_ms is not None and now.timestamp() * 1000 >= expires_ms:
        expired_at = isoformat(datetime.fromtimestamp(expires_ms / 1000, timezone.utc))
        raise RuntimeError(f"Claude login token expired at {expired_at}; run `claude` once to refresh it.")
    payload = fetch(
        CLAUDE_USAGE,
        headers={
            "Authorization": "Bearer " + oauth["accessToken"],
            "anthropic-beta": "oauth-2025-04-20",
            "Accept": "application/json",
        },
        timeout=10,
    )
    parsed = parse_claude_usage(payload, now)
    metrics = parsed["metrics"]
    metrics.update(
        authentication="Claude account OAuth",
        planType=oauth.get("subscriptionType"),
        rateLimitTier=oauth.get("rateLimitTier"),
    )
    try:
        settings = json.loads((home / ".claude/settings.json").read_text())
        for src, dst in [("model", "coordinatorModel"), ("effortLevel", "coordinatorEffort")]:
            if isinstance(settings.get(src), str):
                metrics[dst] = settings[src]
    except (OSError, ValueError, AttributeError):
        pass
    has_usage = any(w["kind"] == "plan_allowance" and w["usedPercent"] is not None for w in parsed["windows"])
    return provider_card(
        id="claude",
        title="Claude Code",
        status="ok" if has_usage else "unavailable",
        scope="claude_account_shared_allowance",
        display_scope="Claude account · shared allowance",
        source="Claude Code account OAuth; GET api.anthropic.com/api/oauth/usage",
        source_timestamp=now,
        windows=parsed["windows"],
        metrics=metrics,
        notes=[
            "Allowance is shared across Claude products; it is not a separate Claude Code token pool.",
            "Weekly usage share is the distribution of recorded usage across products, not percent of the allowance consumed.",
            "Worker providers use their own accounts; their usage is shown on their own cards.",
            "Reset-credit counts, credit expiry, and subscription renewal dates are not reported by this endpoint.",
            "OAuth remains managed by Claude Code. If its login expires, open Claude Code to refresh it; this dashboard never changes credentials.",
        ],
    )


class ClaudeProvider(BaseProvider):
    id = "claude"
    title = "Claude Code"

    def collect(self, ctx: ProviderContext) -> dict[str, Any]:
        if ctx.backed_off("claude"):
            raise SourceError(f"Backoff after: {ctx.last_error.get('claude')}", retryable=True)
        try:
            return collect_claude(ctx.home, ctx.fetch, ctx.now)
        except SourceError as exc:
            ctx.mark_backoff("claude", exc)
            raise
