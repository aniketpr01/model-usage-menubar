"""OpenAI Codex provider collecting rate limits and usage via local codex app-server."""

from __future__ import annotations

import os
import shutil
import threading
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
    remaining_from_used_percent,
    window,
)
from modelusage_service.providers.base import BaseProvider, ProviderContext, SourceError
from modelusage_service.rpc import JsonLineProcess, RpcError

CODEX_BIN = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"
LEGACY_CODEX_BIN = "/Applications/ChatGPT.app/Contents/Resources/codex"


def resolve_codex_binary(configured: str | None = None) -> str:
    """Find the Codex app-server executable, honoring an explicit override."""
    if configured:
        return os.path.expanduser(configured)

    for candidate in (CODEX_BIN, LEGACY_CODEX_BIN):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate

    return shutil.which("codex") or CODEX_BIN


class CodexAppServer:
    def __init__(self, binary: str | None = None, process: JsonLineProcess | None = None):
        self.binary = resolve_codex_binary(binary)
        self._proc = process
        self._owned = process is None
        self._lock = threading.Lock()

    def close(self) -> None:
        with self._lock:
            if self._proc is not None:
                self._proc.close()
                if self._owned:
                    self._proc = None

    def _ensure(self) -> JsonLineProcess:
        if self._proc is None:
            self._proc = JsonLineProcess([self.binary, "app-server", "--listen", "stdio://"], jsonrpc=False)
            self._owned = True
            self._proc.start()
            self._proc.call(
                "initialize",
                {
                    "clientInfo": {"name": "model-usage-dashboard", "title": "Model Usage Dashboard", "version": "0.1.1"},
                    "capabilities": {"experimentalApi": True},
                },
                timeout=8,
            )
            self._proc.notify("initialized")
        return self._proc

    def call(self, method: str, params: Any, timeout: float = 12) -> Any:
        with self._lock:
            try:
                proc = self._ensure()
                return proc.call(method, params, timeout=timeout)
            except RpcError as exc:
                if self._proc is not None:
                    self._proc.close()
                    if self._owned:
                        self._proc = None
                raise SourceError(str(exc), retryable=exc.retryable) from exc


def parse_codex_rate_limits(payload: Any, now: datetime | None = None) -> tuple[list[dict[str, Any]], dict[str, Any], list[str]]:
    windows: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {}
    notes: list[str] = []
    if not isinstance(payload, dict):
        return windows, metrics, notes
    buckets = payload.get("rateLimitsByLimitId")
    if not isinstance(buckets, dict) or not buckets:
        buckets = {"codex": payload.get("rateLimits")}
    for limit_id, snap in buckets.items():
        if not isinstance(snap, dict):
            continue
        plan = snap.get("planType")
        for name in ("primary", "secondary"):
            win = snap.get(name)
            if not isinstance(win, dict):
                continue
            used_pct = finite_number(win.get("usedPercent"))
            duration = finite_number(win.get("windowDurationMins"))
            if str(limit_id) == "codex" and name == "primary" and duration == 10080:
                display = "Weekly plan"
            elif duration == 300:
                display = "5-hour extra limit"
            elif duration == 10080:
                display = "Weekly extra limit"
            elif duration is not None:
                display = f"{int(duration)}-minute limit"
            else:
                display = "Plan limit"
            windows.append(
                window(
                    id=f"{limit_id}-{name}",
                    label=display,
                    kind="plan_allowance",
                    unit="percent",
                    used_percent=used_pct,
                    remaining_percent=remaining_from_used_percent(used_pct),
                    resets_at=win.get("resetsAt"),
                    notes="Backend reports used percent only. Absolute remaining tokens are unavailable. Reset timestamps are UTC.",
                    evidence=f"limitId={limit_id} window={name} windowDurationMins={duration}",
                    now=now,
                )
            )
        credits = snap.get("credits")
        if isinstance(credits, dict) and str(limit_id) == "codex":
            metrics["planType"] = plan
            metrics["hasCredits"] = credits.get("hasCredits")
            metrics["unlimitedCredits"] = credits.get("unlimited")
            balance = finite_number(credits.get("balance"))
            if balance is not None:
                windows.append(
                    window(
                        id="codex-credit-balance",
                        label="Credit balance",
                        kind="credit_balance",
                        unit="credits",
                        remaining=balance,
                        notes="Account credits from rateLimits.credits.balance. Unit is credits.",
                        evidence="rateLimits.credits.balance",
                        now=now,
                    )
                )
        if snap.get("spendControlReached") is True:
            notes.append(f"{limit_id}: spend control reached")
        individual = snap.get("individualLimit")
        if isinstance(individual, dict):
            used = finite_number(individual.get("used"))
            total = finite_number(individual.get("limit"))
            windows.append(
                window(
                    id=f"{limit_id}-spend-control",
                    label=f"{limit_id} spend control",
                    kind="plan_allowance",
                    unit="credits",
                    used=used,
                    total=total,
                    remaining=remaining_amount(used, total),
                    remaining_percent=finite_number(individual.get("remainingPercent")),
                    used_percent=percent_used(used, total),
                    resets_at=individual.get("resetsAt"),
                    now=now,
                )
            )
    reset = payload.get("rateLimitResetCredits")
    if isinstance(reset, dict):
        metrics["rateLimitResetCreditsAvailable"] = reset.get("availableCount")
        details = []
        rows = reset.get("credits")
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                details.append(
                    {
                        "title": row.get("title"),
                        "status": row.get("status"),
                        "expiresAt": isoformat(parse_timestamp(row.get("expiresAt"))),
                        "grantedAt": isoformat(parse_timestamp(row.get("grantedAt"))),
                    }
                )
        if details:
            metrics["rateLimitResetCredits"] = details
        notes.append("Reset credits are plan-reset cards, not cash. This dashboard does not consume them.")

    def rank(item: dict[str, Any]) -> tuple[int, str]:
        wid = str(item.get("id") or "")
        if wid == "codex-primary":
            return (0, wid)
        if wid == "codex-credit-balance":
            return (1, wid)
        if wid.startswith("codex-") and "bengalfox" not in wid:
            return (2, wid)
        if "bengalfox" in wid:
            return (8, wid)
        return (5, wid)

    windows.sort(key=rank)
    return windows, metrics, notes


def parse_codex_usage(payload: Any) -> dict[str, Any]:
    metrics: dict[str, Any] = {}
    if not isinstance(payload, dict):
        return metrics
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    for key in ("lifetimeTokens", "peakDailyTokens", "currentStreakDays", "longestStreakDays", "longestRunningTurnSec"):
        number = finite_number(summary.get(key))
        if number is not None:
            metrics[key] = int(number) if number == int(number) else number
    buckets = payload.get("dailyUsageBuckets")
    if isinstance(buckets, list):
        recent = []
        for row in buckets[-7:]:
            if not isinstance(row, dict):
                continue
            tokens = finite_number(row.get("tokens"))
            recent.append({"startDate": row.get("startDate"), "tokens": int(tokens) if tokens is not None else None})
        metrics["recentDailyTokens"] = recent
        if buckets:
            last = buckets[-1]
            if isinstance(last, dict):
                today = finite_number(last.get("tokens"))
                metrics["latestDailyDate"] = last.get("startDate")
                metrics["latestDailyTokens"] = int(today) if today is not None else None
    return metrics


class CodexProvider(BaseProvider):
    id = "codex"
    title = "OpenAI Codex"

    def __init__(self, options: dict[str, Any] | None = None):
        super().__init__(options)
        self._codex_server: CodexAppServer | None = None

    def close(self) -> None:
        if self._codex_server is not None:
            self._codex_server.close()
            self._codex_server = None

    def _get_server(self, ctx: ProviderContext) -> CodexAppServer:
        if ctx.codex_server is not None:
            return ctx.codex_server
        if self._codex_server is None:
            self._codex_server = CodexAppServer(binary=self.options.get("codexBin"))
        return self._codex_server

    def collect(self, ctx: ProviderContext) -> dict[str, Any]:
        now = ctx.now
        source = "codex app-server account/read, account/rateLimits/read, account/usage/read"
        notes = [
            "OpenAI Codex plan windows are account-level used percents, not model-specific remaining tokens.",
            "Credit balance is credits. Reset cards are separate from that balance.",
        ]
        limits_part: dict[str, Any] = {
            "status": "unavailable",
            "windows": [],
            "metrics": {},
            "notes": [],
            "error": None,
            "sourceTimestamp": isoformat(now),
        }
        usage_part: dict[str, Any] = {
            "status": "unavailable",
            "windows": [],
            "metrics": {},
            "notes": [],
            "error": None,
            "sourceTimestamp": isoformat(now),
        }

        if ctx.backed_off("codex"):
            limits_part["status"] = "error"
            limits_part["error"] = f"Backoff after: {ctx.last_error.get('codex')}"
        else:
            server = self._get_server(ctx)
            try:
                account = server.call("account/read", {}, timeout=8)
                acc = account.get("account") if isinstance(account, dict) else None
                if isinstance(acc, dict):
                    limits_part["metrics"]["accountType"] = acc.get("type")
                    limits_part["metrics"]["planType"] = acc.get("planType")
            except SourceError as exc:
                limits_part["metrics"]["accountReadError"] = str(exc)
            try:
                limits = server.call("account/rateLimits/read", None, timeout=12)
                w, m, n = parse_codex_rate_limits(limits, now=now)
                limits_part["windows"] = w
                limits_part["metrics"].update(m)
                limits_part["notes"].extend(n)
                limits_part["status"] = "ok"
            except SourceError as exc:
                ctx.mark_backoff("codex", exc)
                limits_part["status"] = "error"
                limits_part["error"] = str(exc)
            try:
                usage = server.call("account/usage/read", {}, timeout=12)
                usage_part["metrics"] = parse_codex_usage(usage)
                usage_part["status"] = "ok"
            except SourceError as exc:
                usage_part["status"] = "error"
                usage_part["error"] = str(exc)

        limits_part = ctx.part_or_stale("codex", "limits", limits_part)
        usage_part = ctx.part_or_stale("codex", "usage", usage_part)
        metrics = {**(usage_part.get("metrics") or {}), **(limits_part.get("metrics") or {})}
        all_notes = notes + list(limits_part.get("notes") or []) + list(usage_part.get("notes") or [])
        primary = limits_part.get("status") or "unavailable"
        status = "ok" if primary == "ok" else ("stale" if primary == "stale" else "error")
        errors = [e for e in (limits_part.get("error"), usage_part.get("error")) if e]

        return provider_card(
            id="codex",
            title="OpenAI Codex",
            status=status,
            primary_status=primary,
            scope="chatgpt_account",
            display_scope="ChatGPT account",
            source=source,
            source_timestamp=parse_timestamp(limits_part.get("sourceTimestamp")) or now,
            windows=list(limits_part.get("windows") or []),
            metrics=metrics,
            notes=all_notes,
            stale=primary == "stale",
            error="; ".join(errors) if errors else None,
        )
