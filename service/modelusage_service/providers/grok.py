"""Grok provider collecting billing allowance and local session metrics."""

from __future__ import annotations

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any

from modelusage_service.core import (
    cents_to_dollars,
    finite_number,
    isoformat,
    parse_cent,
    parse_timestamp,
    percent_remaining,
    percent_used,
    provider_card,
    remaining_amount,
    remaining_from_used_percent,
    sum_known,
    usd_from_ticks,
    window,
)
from modelusage_service.providers.base import (
    BaseProvider,
    ProviderContext,
    SourceError,
    _child_env,
)
from modelusage_service.rpc import JsonLineProcess, RpcError

GROK_BIN = os.path.expanduser("~/.local/bin/grok")
GROK_SESSION_LIMIT = 8
GROK_AUTH_OVERRIDES = ("XAI_API_KEY", "GROK_API_KEY")


def parse_grok_usage_payload(payload: Any) -> dict[str, Any]:
    session = payload.get("session") if isinstance(payload, dict) else None
    if not isinstance(session, dict):
        session = {}
    model_usage = session.get("modelUsage") if isinstance(session.get("modelUsage"), dict) else {}
    models = []
    for model_id, row in model_usage.items():
        if not isinstance(row, dict):
            continue
        models.append(
            {
                "model": model_id,
                "inputTokens": finite_number(row.get("inputTokens")),
                "outputTokens": finite_number(row.get("outputTokens")),
                "reasoningTokens": finite_number(row.get("reasoningTokens")),
                "cachedReadTokens": finite_number(row.get("cachedReadTokens")),
                "totalTokens": finite_number(row.get("totalTokens")),
                "modelCalls": finite_number(row.get("modelCalls")),
                "estimatedCostUsd": usd_from_ticks(row.get("costUsdTicks")),
            }
        )
    return {
        "sessionId": payload.get("sessionId") if isinstance(payload, dict) else None,
        "updatedAt": payload.get("updatedAt") if isinstance(payload, dict) else None,
        "inputTokens": finite_number(session.get("inputTokens")),
        "outputTokens": finite_number(session.get("outputTokens")),
        "reasoningTokens": finite_number(session.get("reasoningTokens")),
        "cachedReadTokens": finite_number(session.get("cachedReadTokens")),
        "totalTokens": finite_number(session.get("totalTokens")),
        "modelCalls": finite_number(session.get("modelCalls")),
        "turnCount": finite_number(session.get("turnCount")),
        "estimatedCostUsd": usd_from_ticks(session.get("costUsdTicks")),
        "primaryModelId": session.get("primaryModelId"),
        "costIsPartial": session.get("costIsPartial"),
        "models": models,
    }


def parse_grok_billing(payload: Any, now: datetime | None = None) -> dict[str, Any]:
    data = payload if isinstance(payload, dict) else {}
    cfg = data.get("config") if isinstance(data.get("config"), dict) else {}
    windows: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {
        "subscriptionTier": data.get("subscription_tier") or data.get("subscriptionTier"),
        "onDemandEnabled": data.get("onDemandEnabled") if "onDemandEnabled" in data else data.get("on_demand_enabled"),
        "isUnifiedBillingUser": cfg.get("isUnifiedBillingUser"),
    }
    notes = [
        "Grok Build billing is account-wide and shared across Grok products, not Grok 4.6-only.",
        "Cent values are USD cents. An existing Cent object of {} is $0; a missing Cent is unknown.",
        "Prefer creditUsagePercent and currentPeriod over deprecated monthlyLimit/used.",
    ]
    used_pct = finite_number(cfg.get("creditUsagePercent"))
    period = cfg.get("currentPeriod") if isinstance(cfg.get("currentPeriod"), dict) else {}
    period_type = period.get("type") if period else None
    period_end = period.get("end") if period else cfg.get("billingPeriodEnd")
    period_start = period.get("start") if period else cfg.get("billingPeriodStart")
    period_name = (
        "Weekly"
        if period_type and "WEEKLY" in str(period_type).upper()
        else ("Monthly" if period_type and "MONTHLY" in str(period_type).upper() else "Included")
    )
    if used_pct is not None or period:
        windows.append(
            window(
                id="grok-included-allowance",
                label=f"{period_name} included usage",
                kind="plan_allowance",
                unit="percent",
                used_percent=used_pct,
                remaining_percent=remaining_from_used_percent(used_pct),
                resets_at=period_end,
                notes="Shared Grok product allowance. Reset is currentPeriod.end (UTC).",
                evidence=f"creditUsagePercent currentPeriod.type={period_type} start={period_start}",
                now=now,
            )
        )
    metrics["currentPeriodType"] = period_type
    metrics["currentPeriodStart"] = period_start
    metrics["currentPeriodEnd"] = period_end
    monthly_limit = parse_cent(cfg.get("monthlyLimit")) if "monthlyLimit" in cfg else None
    used_legacy = parse_cent(cfg.get("used")) if "used" in cfg else None
    if used_pct is None and (monthly_limit is not None or used_legacy is not None):
        windows.append(
            window(
                id="grok-legacy-monthly",
                label="Deprecated monthly included credits",
                kind="plan_allowance",
                unit="usd_cents",
                used=used_legacy,
                total=monthly_limit,
                remaining=remaining_amount(used_legacy, monthly_limit),
                used_percent=percent_used(used_legacy, monthly_limit),
                remaining_percent=percent_remaining(used_legacy, monthly_limit),
                resets_at=cfg.get("billingPeriodEnd"),
                notes="Legacy monthlyLimit/used in USD cents. Used only because creditUsagePercent was absent.",
                now=now,
            )
        )
    prepaid = cents_to_dollars(cfg["prepaidBalance"]) if "prepaidBalance" in cfg else None
    if "prepaidBalance" in cfg:
        windows.append(
            window(
                id="grok-prepaid",
                label="Prepaid credits",
                kind="cash_balance",
                unit="usd",
                remaining=prepaid,
                notes="Purchased prepaid balance (USD cents / 100). Distinct from included allowance.",
                evidence="config.prepaidBalance",
                now=now,
            )
        )
    if "onDemandCap" in cfg or "onDemandUsed" in cfg:
        cap = cents_to_dollars(cfg["onDemandCap"]) if "onDemandCap" in cfg else None
        used = cents_to_dollars(cfg["onDemandUsed"]) if "onDemandUsed" in cfg else None
        windows.append(
            window(
                id="grok-on-demand",
                label="On-demand usage",
                kind="cash_balance",
                unit="usd",
                used=used,
                total=cap,
                remaining=remaining_amount(used, cap) if used is not None and cap is not None else None,
                notes="On-demand cap and used, USD cents / 100.",
                evidence="config.onDemandCap / onDemandUsed",
                now=now,
            )
        )
    history = cfg.get("history")
    if isinstance(history, list):
        hist_rows = []
        for row in history:
            if not isinstance(row, dict):
                continue
            cycle = row.get("billingCycle") if isinstance(row.get("billingCycle"), dict) else {}
            period = row.get("period") if isinstance(row.get("period"), dict) else {}
            hist_rows.append(
                {
                    "year": cycle.get("year"),
                    "month": cycle.get("month"),
                    "periodType": period.get("type"),
                    "periodStart": period.get("start"),
                    "periodEnd": period.get("end"),
                    "includedUsedUsd": cents_to_dollars(row["includedUsed"]) if "includedUsed" in row else None,
                    "onDemandUsedUsd": cents_to_dollars(row["onDemandUsed"]) if "onDemandUsed" in row else None,
                    "totalUsedUsd": cents_to_dollars(row["totalUsed"]) if "totalUsed" in row else None,
                }
            )
        metrics["billingHistory"] = hist_rows
        metrics["billingHistoryPeriods"] = len(hist_rows)
    return {"windows": windows, "metrics": metrics, "notes": notes}


class GrokProvider(BaseProvider):
    id = "grok"
    title = "Grok 4.6"

    def _grok_billing(self) -> tuple[Any, Any]:
        env = _child_env(GROK_AUTH_OVERRIDES)
        grok_bin = os.path.expanduser(self.options.get("grokBin") or GROK_BIN)
        grok = grok_bin if Path(grok_bin).exists() else "grok"
        proc = JsonLineProcess([grok, "agent", "--no-leader", "stdio"], env=env, jsonrpc=True)
        try:
            proc.start()
            proc.call(
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientInfo": {"name": "model-usage-dashboard", "version": "0.1.1"},
                    "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}},
                },
                timeout=12,
            )
            proc.notify("notifications/initialized", {})
            proc.call("authenticate", {"methodId": "cached_token"}, timeout=12)
            billing = proc.call("_x.ai/billing", {}, timeout=15)
            topup = None
            try:
                topup = proc.call("_x.ai/auto-topup-rule", {}, timeout=8)
            except RpcError:
                topup = None
            return billing, topup
        finally:
            proc.close()

    def collect(self, ctx: ProviderContext) -> dict[str, Any]:
        now = ctx.now
        source = "Official grok agent stdio ACP _x.ai/billing after cached_token; plus bounded grok usage session files"
        notes: list[str] = []
        billing_part: dict[str, Any] = {
            "status": "unavailable",
            "windows": [],
            "metrics": {},
            "notes": [],
            "error": None,
            "sourceTimestamp": isoformat(now),
        }
        try:
            billing, topup = self._grok_billing()
            parsed = parse_grok_billing(billing, now=now)
            billing_part["windows"] = parsed["windows"]
            billing_part["metrics"] = parsed["metrics"]
            billing_part["notes"] = parsed["notes"]
            if isinstance(topup, dict) and topup:
                rule = topup.get("rule") if isinstance(topup.get("rule"), dict) else topup
                if isinstance(rule, dict):
                    billing_part["metrics"]["autoTopup"] = {
                        "enabled": rule.get("enabled"),
                        "minBeforeHittingSlUsd": cents_to_dollars(rule["minBeforeHittingSl"]) if "minBeforeHittingSl" in rule else None,
                        "topupAmountUsd": cents_to_dollars(rule["topupAmount"]) if "topupAmount" in rule else None,
                        "maxAmountPerMonthUsd": cents_to_dollars(rule["maxAmountPerMonth"]) if "maxAmountPerMonth" in rule else None,
                    }
            billing_part["status"] = "ok"
        except (RpcError, OSError, SourceError) as exc:
            billing_part["status"] = "error"
            billing_part["error"] = f"billing: {exc}"

        billing_part = ctx.part_or_stale("grok", "billing", billing_part)

        # Bounded local session scan — never sum missing costs as zero.
        sessions_root = ctx.home / ".grok" / "sessions"
        session_dirs: list[tuple[float, str]] = []
        if sessions_root.is_dir():
            for group in sessions_root.iterdir():
                if not group.is_dir():
                    continue
                for sid_dir in group.iterdir():
                    if sid_dir.is_dir():
                        session_dirs.append((sid_dir.stat().st_mtime, sid_dir.name))
        session_dirs.sort(reverse=True)
        selected = session_dirs[:GROK_SESSION_LIMIT]
        grok_bin = os.path.expanduser(self.options.get("grokBin") or GROK_BIN)
        grok = grok_bin if Path(grok_bin).exists() else "grok"

        def one_usage(session_id: str):
            try:
                proc = subprocess.run(
                    [grok, "usage", session_id],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    env=_child_env(GROK_AUTH_OVERRIDES),
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                return None, f"{session_id}: {type(exc).__name__}"
            if proc.returncode != 0:
                return None, None
            try:
                return json.loads(proc.stdout), None
            except json.JSONDecodeError:
                return None, f"{session_id}: invalid JSON"

        recorded = []
        local_errors = []
        with ThreadPoolExecutor(max_workers=3) as pool:
            futs = [pool.submit(one_usage, sid) for _, sid in selected]
            for fut in as_completed(futs):
                payload, err = fut.result()
                if err:
                    local_errors.append(err)
                if payload:
                    recorded.append(parse_grok_usage_payload(payload))

        token_sum, token_partial = sum_known(row.get("totalTokens") for row in recorded)
        cost_values = [row.get("estimatedCostUsd") for row in recorded]
        if any(row.get("costIsPartial") for row in recorded) or any(v is None for v in cost_values):
            cost_sum, _ = sum_known(v for v in cost_values if v is not None)
            cost_partial = True
        else:
            cost_sum, cost_partial = sum_known(cost_values)
        missing_lookups = len(selected) - len(recorded)
        local_part: dict[str, Any] = {
            "status": "ok" if recorded or not selected else "unavailable",
            "windows": [],
            "metrics": {
                "localSessionsSeen": len(session_dirs),
                "localSessionsScanned": len(selected),
                "localSessionsWithUsage": len(recorded),
                "localLookupsFailedOrEmpty": missing_lookups,
                "localTotalTokens": token_sum,
                "localTotalTokensPartial": token_partial or bool(local_errors) or missing_lookups > 0,
                "localEstimatedCostUsd": cost_sum,
                "localEstimatedCostPartial": cost_partial or bool(local_errors) or missing_lookups > 0,
                "authFilePresent": (ctx.home / ".grok" / "auth.json").is_file(),
            },
            "models": [],
            "notes": ["Local grok usage is persisted CLI history, not the account allowance."],
            "error": None,
            "sourceTimestamp": isoformat(now),
        }
        if recorded:
            local_part["windows"].append(
                window(
                    id="grok-local-tokens",
                    label="Local recorded tokens",
                    kind="local_partial",
                    unit="tokens",
                    used=token_sum,
                    notes="Sum of finite grok usage session totals only. Missing session costs/tokens stay unknown, not zero.",
                    now=now,
                )
            )
            for row in recorded:
                if row.get("primaryModelId"):
                    local_part["models"].append(
                        {
                            "model": row.get("primaryModelId"),
                            "sessionId": row.get("sessionId"),
                            "totalTokens": row.get("totalTokens"),
                            "estimatedCostUsd": row.get("estimatedCostUsd"),
                            "costIsPartial": row.get("costIsPartial"),
                            "scope": "local_grok_session_logs_partial",
                        }
                    )
        if local_errors:
            local_part["notes"].append(f"{len(local_errors)} local grok usage lookups failed or timed out; aggregate is partial.")

        primary = billing_part.get("status") or "unavailable"
        status = "ok" if primary == "ok" else ("stale" if primary == "stale" else "error")
        metrics = {**(local_part.get("metrics") or {}), **(billing_part.get("metrics") or {})}
        all_notes = list(billing_part.get("notes") or []) + list(local_part.get("notes") or [])

        return provider_card(
            id="grok",
            title="Grok 4.6",
            status=status,
            primary_status=primary,
            scope="grok_account_shared_allowance",
            display_scope="Grok account (shared allowance)",
            source=source,
            source_timestamp=parse_timestamp(billing_part.get("sourceTimestamp")) or now,
            windows=list(billing_part.get("windows") or []) + list(local_part.get("windows") or []),
            metrics=metrics,
            models=(local_part.get("models") or [])[:12],
            notes=all_notes,
            stale=primary == "stale",
            error=billing_part.get("error"),
        )
