"""OmniRoute provider collecting local router inventory, analytics, and quota."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from modelusage_service.core import (
    finite_number,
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

OMNIROUTE_BASE = "http://127.0.0.1:20128"


def parse_omniroute(
    health: Any,
    analytics: Any,
    history: Any,
    quota: Any,
    now: datetime | None = None,
    catalog: Any = None,
    router_status: Any = None,
) -> dict[str, Any]:
    notes = [
        "OmniRoute figures are locally recorded usage for traffic it proxied. They are partial and not an invoice.",
        "Nominal catalog cost and recorded billable spend are different numbers.",
        "Null quota totals are unknown even when percentRemaining is 100. Synthetic 100% rows are not verified balances.",
        "Catalog entries include aliases and routing presets. Advertised is not verified usable; no inference probes are run.",
    ]
    metrics: dict[str, Any] = {}
    windows: list[dict[str, Any]] = []
    models: list[dict[str, Any]] = []
    connections = router_status.get("providers") if isinstance(router_status, dict) else None
    configured = None
    if isinstance(connections, dict):
        rows = connections.get("connections")
        if isinstance(rows, list):
            configured = {str(r.get("provider")) for r in rows if isinstance(r, dict) and r.get("active") is True}
            metrics["connectionStatus"] = [
                {
                    "provider": str(r.get("provider") or "unknown"),
                    "active": r.get("active") if isinstance(r.get("active"), bool) else None,
                    "reportedHealth": str(r.get("health") or "unknown"),
                }
                for r in rows
                if isinstance(r, dict)
            ]
        for k in ("configured", "active", "healthy", "disabled"):
            metrics[k + "Connections"] = finite_number(connections.get(k))
        monitoring = router_status.get("quotaMonitoring")
        if isinstance(monitoring, dict):
            metrics["quotaMonitoring"] = {
                k: finite_number(monitoring.get(k))
                for k in ("authoritative", "headerBased", "configured", "unsupported")
            }
        notes.append(
            "Connection health is router-reported state, not a fresh inference test. Quota support is independent of connection health."
        )
    entries = catalog.get("data") if isinstance(catalog, dict) else None
    routes = {}
    if isinstance(entries, list):
        for row in entries:
            if isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"]:
                caps = row.get("capabilities") if isinstance(row.get("capabilities"), dict) else {}
                routes[row["id"]] = {
                    "model": row["id"],
                    "provider": str(row.get("owned_by") or "unknown"),
                    "configured": str(row.get("owned_by")) in configured if configured is not None else None,
                    "contextTokens": finite_number(row.get("context_length")),
                    "maxOutputTokens": finite_number(row.get("max_output_tokens")),
                    "tools": caps.get("tool_calling") if isinstance(caps.get("tool_calling"), bool) else None,
                    "vision": caps.get("vision") if isinstance(caps.get("vision"), bool) else None,
                    "reasoning": caps.get("reasoning") if isinstance(caps.get("reasoning"), bool) else None,
                    "efforts": ", ".join(x for x in caps.get("effort_tiers", []) if isinstance(x, str))
                    if isinstance(caps.get("effort_tiers"), list)
                    else "",
                }
    metrics["advertisedRouteCount"] = len(routes) if isinstance(entries, list) else None
    metrics["routingPresetCount"] = (
        sum(r["provider"] == "combo" for r in routes.values()) if isinstance(entries, list) else None
    )
    metrics["advertisedCatalog"] = list(routes.values())
    catalog_counts: dict[str, int] = {}
    for row in routes.values():
        catalog_counts[row["provider"]] = catalog_counts.get(row["provider"], 0) + 1
    metrics["catalogByProvider"] = [{"provider": k, "advertisedRoutes": v} for k, v in sorted(catalog_counts.items())]
    if isinstance(health, dict):
        metrics["omnirouteStatus"] = health.get("status")
        metrics["omnirouteVersion"] = health.get("version")
        metrics["setupComplete"] = health.get("setupComplete")
    summary = analytics.get("summary") if isinstance(analytics, dict) else None
    if isinstance(summary, dict):
        for key, dest in (
            ("totalRequests", "requests"),
            ("successfulRequests", "successfulRequests"),
            ("successRatePct", "successRatePct"),
            ("promptTokens", "promptTokens"),
            ("completionTokens", "completionTokens"),
            ("totalTokens", "totalTokens"),
            ("totalCost", "nominalCostUsd"),
            ("avgLatencyMs", "avgLatencyMs"),
            ("uniqueModels", "observedModelCount"),
        ):
            metrics[dest] = finite_number(summary.get(key))
        metrics["firstRequest"] = summary.get("firstRequest")
        metrics["lastRequest"] = summary.get("lastRequest")
    if isinstance(history, dict):
        metrics["recordedBillableUsd"] = finite_number(history.get("totalCost"))
        pending = history.get("pending") if isinstance(history.get("pending"), dict) else {}
        details = pending.get("details") if isinstance(pending, dict) else None
        metrics["pendingRequests"] = len(details) if isinstance(details, dict) else None
        active = history.get("activeRequests")
        metrics["activeRequests"] = len(active) if isinstance(active, list) else None
    if isinstance(analytics, dict) and isinstance(analytics.get("byModel"), list):
        for row in analytics["byModel"]:
            if not isinstance(row, dict):
                continue
            name = str(row.get("model") or "")
            provider = str(row.get("provider") or "")
            models.append(
                {
                    "model": name,
                    "provider": provider,
                    "requests": finite_number(row.get("requests")),
                    "totalTokens": finite_number(row.get("totalTokens")),
                    "nominalCostUsd": finite_number(row.get("cost")),
                    "lastUsed": row.get("lastUsed"),
                    "successRatePct": finite_number(row.get("successRatePct")),
                    "avgLatencyMs": finite_number(row.get("avgLatencyMs")),
                    "scope": "local_omniroute_logs_partial",
                }
            )
    if isinstance(analytics, dict) and isinstance(analytics.get("byProvider"), list):
        metrics["providerActivity"] = [
            {
                "provider": str(row.get("provider") or "unknown"),
                "requests": finite_number(row.get("requests")),
                "totalTokens": finite_number(row.get("totalTokens")),
                "successRatePct": finite_number(row.get("successRatePct")),
                "avgLatencyMs": finite_number(row.get("avgLatencyMs")),
                "nominalCostUsd": finite_number(row.get("cost")),
            }
            for row in analytics["byProvider"]
            if isinstance(row, dict)
        ]
        for row in analytics["byProvider"]:
            if not isinstance(row, dict):
                continue
            if str(row.get("provider") or "").lower() != "deepseek":
                continue
            metrics["deepseekProviderRequests"] = finite_number(row.get("requests"))
            metrics["deepseekProviderTokens"] = finite_number(row.get("totalTokens"))
            metrics["deepseekProviderNominalCostUsd"] = finite_number(row.get("cost"))
    known = 0
    unknown = 0
    if isinstance(quota, dict) and isinstance(quota.get("providers"), list):
        metrics["providerQuotaCoverage"] = []
        for row in quota["providers"]:
            if not isinstance(row, dict):
                continue
            total = finite_number(row.get("quotaTotal"))
            used = finite_number(row.get("quotaUsed"))
            metrics["providerQuotaCoverage"].append(
                {
                    "provider": str(row.get("provider") or "unknown"),
                    "quotaStatus": "Reported numeric total" if total is not None else "Unknown — provider balance not reported",
                    "total": total,
                    "used": used if total is not None else None,
                    "remaining": remaining_amount(used, total) if total is not None else None,
                    "resetAt": row.get("resetAt") if total is not None else None,
                }
            )
            if total is None:
                unknown += 1
                continue
            known += 1
            windows.append(
                window(
                    id=f"omni-{row.get('provider')}-{row.get('name')}",
                    label=f"{row.get('name') or row.get('provider')} quota",
                    kind="plan_allowance",
                    unit="quota_units",
                    used=used,
                    total=total,
                    remaining=remaining_amount(used, total),
                    used_percent=percent_used(used, total),
                    remaining_percent=finite_number(row.get("percentRemaining")),
                    resets_at=row.get("resetAt"),
                    now=now,
                )
            )
        metrics["quotaEntries"] = known + unknown
        metrics["quotaKnownTotals"] = known
        metrics["quotaUnknownTotals"] = unknown
    return {"windows": windows, "metrics": metrics, "models": models, "notes": notes}


class OmniRouteProvider(BaseProvider):
    id = "omniroute"
    title = "OmniRoute · inventory and usage"

    def collect(self, ctx: ProviderContext) -> dict[str, Any]:
        now = ctx.now
        base_url = self.options.get("baseUrl") or OMNIROUTE_BASE
        # Keep the pre-framework /api/usage source string unless a custom baseUrl is configured.
        prefix = "OmniRoute" if base_url == OMNIROUTE_BASE else f"OmniRoute {base_url}"
        source = f"{prefix} /api/monitoring/health plus authenticated /api/usage/{{analytics,history,quota}}"
        key = ctx.credentials.get("OMNIROUTE_API_KEY") or ""
        title = "DeepSeek / OmniRoute local logs"

        try:
            health = ctx.fetch(f"{base_url}/api/monitoring/health", timeout=HTTP_TIMEOUT)
        except SourceError as exc:
            return provider_card(
                id="omniroute",
                title=title,
                status="error",
                scope="local_omniroute_logs_partial",
                source=source,
                source_timestamp=now,
                error=str(exc),
            )

        if not key:
            return provider_card(
                id="omniroute",
                title=title,
                status="unavailable",
                scope="local_omniroute_logs_partial",
                source=source,
                source_timestamp=now,
                error="OMNIROUTE_API_KEY is not present in ~/.zshrc",
            )

        headers = {"Authorization": f"Bearer {key}"}
        errors = []
        analytics = history = quota = catalog = router_status = None
        for name, path in (
            ("analytics", "/api/usage/analytics"),
            ("history", "/api/usage/history?limit=1"),
            ("quota", "/api/usage/quota"),
            ("catalog", "/v1/models"),
            ("router_status", "/api/omniroute/status"),
        ):
            try:
                data = ctx.fetch(base_url + path, headers=headers, timeout=30 if name == "catalog" else HTTP_TIMEOUT)
            except SourceError as exc:
                errors.append(f"{name}: {exc}")
                if exc.retryable:
                    ctx.mark_backoff("omniroute", exc)
                continue
            if name == "analytics":
                analytics = data
            elif name == "history":
                history = data
            elif name == "quota":
                quota = data
            elif name == "catalog":
                catalog = data
            else:
                router_status = data

        parsed = parse_omniroute(
            health,
            analytics,
            history,
            quota,
            now=now,
            catalog=catalog,
            router_status=router_status,
        )
        status = "ok" if analytics is not None or quota is not None else "error"
        notes = parsed["notes"] + ([f"Partial fetch: {'; '.join(errors)}"] if errors else [])
        return provider_card(
            id="omniroute",
            title=self.title,
            status=status,
            scope="local_omniroute_logs_partial",
            display_scope="Local router inventory and recorded traffic",
            source=source + "; /v1/models advertised catalog; /api/omniroute/status",
            source_timestamp=now,
            windows=parsed["windows"],
            metrics=parsed["metrics"],
            models=parsed["models"],
            notes=notes,
            error="; ".join(errors) if errors and status == "error" else None,
        )
