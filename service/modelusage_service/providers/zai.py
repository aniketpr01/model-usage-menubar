"""Z.ai provider collecting GLM Coding Plan credits."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from modelusage_service.core import (
    finite_number,
    percent_remaining,
    percent_used,
    provider_card,
    remaining_from_used_percent,
    window,
)
from modelusage_service.providers.base import (
    HTTP_TIMEOUT,
    BaseProvider,
    ProviderContext,
    SourceError,
)

ZAI_QUOTA = "https://api.z.ai/api/monitor/usage/quota/limit"

ZAI_WINDOW_MAP = {
    (3, 5): ("rolling_5h", "5-hour rolling credits", "plan_allowance"),
    (6, 1): ("weekly", "Weekly credits", "plan_allowance"),
}


def parse_zai_quota(payload: Any, now: datetime | None = None) -> dict[str, Any]:
    data = payload.get("data") if isinstance(payload, dict) else None
    windows = []
    metrics: dict[str, Any] = {}
    notes = [
        "Z.ai Coding Plan credits are a subscription allowance, not a cash wallet.",
        "percentage from this API is used percent of the credit pool.",
    ]
    if not isinstance(data, dict):
        return {"windows": windows, "metrics": metrics, "notes": notes, "level": None}
    metrics["planLevel"] = data.get("level")
    limits = data.get("limits") if isinstance(data.get("limits"), list) else []
    for index, row in enumerate(limits):
        if not isinstance(row, dict):
            continue
        unit = int(finite_number(row.get("unit")) or 0)
        number = int(finite_number(row.get("number")) or 0)
        mapped = ZAI_WINDOW_MAP.get((unit, number))
        if mapped:
            win_id, label, kind = mapped
        else:
            win_id, label, kind = (f"credit-{index}", f"Credit limit unit={unit} number={number}", "plan_allowance")
        total = finite_number(row.get("usage"))
        used = finite_number(row.get("currentValue"))
        remaining = finite_number(row.get("remaining"))
        used_pct = finite_number(row.get("percentage"))
        windows.append(
            window(
                id=win_id,
                label=f"{label} (GLM Coding Plan)",
                kind=kind,
                unit="credits",
                used=used,
                total=total,
                remaining=remaining,
                used_percent=used_pct if used_pct is not None else percent_used(used, total),
                remaining_percent=percent_remaining(used, total)
                if used is not None and total is not None
                else remaining_from_used_percent(used_pct),
                resets_at=row.get("nextResetTime"),
                notes=f"API type={row.get('type')} unit={unit} number={number}. Reset timestamps converted from unix ms to UTC.",
                now=now,
            )
        )
    return {"windows": windows, "metrics": metrics, "notes": notes, "level": data.get("level")}


class ZaiProvider(BaseProvider):
    id = "zai"
    title = "GLM 5.3 Flash (Z.ai Coding Plan)"

    def collect(self, ctx: ProviderContext) -> dict[str, Any]:
        now = ctx.now
        source = "Z.ai GET /api/monitor/usage/quota/limit (Authorization: raw API key)"
        key = ctx.credentials.get("ZAI_API_KEY") or ""
        title = self.title

        if not key:
            return provider_card(
                id="zai",
                title=title,
                status="unavailable",
                scope="zai_coding_plan",
                source=source,
                source_timestamp=now,
                error="ZAI_API_KEY is not present in ~/.env",
            )
        if ctx.backed_off("zai"):
            return provider_card(
                id="zai",
                title=title,
                status="error",
                scope="zai_coding_plan",
                source=source,
                source_timestamp=now,
                error=f"Backoff after: {ctx.last_error.get('zai')}",
            )
        try:
            payload = ctx.fetch(ZAI_QUOTA, headers={"Authorization": key}, timeout=HTTP_TIMEOUT)
            if isinstance(payload, dict) and payload.get("success") is False:
                raise SourceError(f"Z.ai quota API success=false code={payload.get('code')}", retryable=False)
            parsed = parse_zai_quota(payload, now=now)
            return provider_card(
                id="zai",
                title=title,
                status="ok",
                scope="zai_coding_plan",
                display_scope="Z.ai Coding Plan",
                source=source,
                source_timestamp=now,
                windows=parsed["windows"],
                metrics=parsed["metrics"],
                notes=parsed["notes"]
                + ["This endpoint is the Coding Plan credit pool shared by supported GLM models, including GLM-5.3-Flash."],
            )
        except SourceError as exc:
            ctx.mark_backoff("zai", exc)
            return provider_card(
                id="zai",
                title=title,
                status="error",
                scope="zai_coding_plan",
                source=source,
                source_timestamp=now,
                error=str(exc),
            )
