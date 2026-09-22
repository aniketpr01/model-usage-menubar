"""Gemini provider reading quota from local Antigravity LanguageServer or agy CLI."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from modelusage_service.core import (
    finite_number,
    isoformat,
    parse_timestamp,
    provider_card,
    window,
)
from modelusage_service.providers.base import (
    BaseProvider,
    ProviderContext,
    SourceError,
    _child_env,
    _safe_stderr,
)

AGY_BIN = os.path.expanduser("~/.local/bin/agy")
GEMINI_AUTH_OVERRIDES = (
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "AGY_ADC_AUTH",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "GOOGLE_GENAI_USE_VERTEXAI",
    "GOOGLE_GEMINI_BASE_URL",
)


def _remaining_percent_from_fraction(value: Any) -> float | None:
    if isinstance(value, str) and value.strip().endswith("%"):
        pct = finite_number(value.strip()[:-1])
        return None if pct is None else max(0.0, min(100.0, pct))
    fraction = finite_number(value)
    if fraction is None:
        return None
    return fraction * 100.0


def _is_gemini_38_flash(model_id: str) -> bool:
    mid = str(model_id).lower()
    return "gemini-3.8" in mid and "flash" in mid


def _quota_buckets(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    raw = payload.get("buckets")
    rows: list[dict[str, Any]] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                rows.append(item)
    elif isinstance(raw, dict):
        for key, item in raw.items():
            if isinstance(item, dict):
                row = dict(item)
                row.setdefault("modelId", key)
                rows.append(row)
    return rows


def parse_agy_quota(
    quota: Any,
    summary: Any = None,
    models_payload: Any = None,
    load: Any = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    notes = [
        "Quota remainingFraction and resetTime come from Antigravity local LanguageServer or agy CLI quota command.",
        "Gemini 3.8 Flash remaining% is shown only for quota keys that contain gemini-3.8. Other model ids are details only.",
        "retrieveUserQuotaSummary weekly/5-hour rows are the Gemini Models group, not a single-model exclusive bucket.",
        "Absolute token totals are not returned. remainingFraction is the official remaining share.",
    ]
    windows: list[dict[str, Any]] = []
    models: list[dict[str, Any]] = []
    flash38: list[dict[str, Any]] = []
    seen_38: set[str] = set()

    def add_model_row(model_id: str, remaining_fraction: Any, reset_time: Any, token_type: Any, source: str) -> None:
        remaining_pct = _remaining_percent_from_fraction(remaining_fraction)
        entry = {
            "model": model_id,
            "remainingFraction": finite_number(remaining_fraction),
            "remainingPercent": remaining_pct,
            "usedPercent": None if remaining_pct is None else max(0.0, min(100.0, 100.0 - remaining_pct)),
            "resetsAt": reset_time,
            "tokenType": token_type,
            "quotaSource": source,
        }
        models.append(entry)
        if not _is_gemini_38_flash(model_id) or model_id in seen_38:
            return
        if remaining_pct is None:
            return
        seen_38.add(model_id)
        flash38.append(entry)
        windows.append(
            window(
                id=f"gemini-{model_id}",
                label=f"{model_id} remaining",
                kind="plan_allowance",
                unit="percent",
                used_percent=entry["usedPercent"],
                remaining_percent=remaining_pct,
                resets_at=reset_time,
                notes="Exact retrieveUserQuota modelId containing gemini-3.8. Absolute remaining tokens unknown.",
                evidence=f"modelId={model_id} quotaSource={source} tokenType={token_type}",
                now=now,
            )
        )

    for row in _quota_buckets(quota):
        model_id = str(row.get("modelId") or row.get("model") or row.get("id") or "")
        if not model_id:
            continue
        add_model_row(model_id, row.get("remainingFraction"), row.get("resetTime") or row.get("resetAt"), row.get("tokenType"), "retrieveUserQuota")

    model_map = models_payload.get("models") if isinstance(models_payload, dict) else None
    if isinstance(model_map, dict):
        for model_id, info in model_map.items():
            if not isinstance(info, dict):
                continue
            quota_info = info.get("quotaInfo") if isinstance(info.get("quotaInfo"), dict) else {}
            if _is_gemini_38_flash(str(model_id)) and str(model_id) not in seen_38:
                add_model_row(
                    str(model_id),
                    quota_info.get("remainingFraction"),
                    quota_info.get("resetTime"),
                    quota_info.get("tokenType"),
                    "fetchAvailableModels",
                )

    other_groups: list[dict[str, Any]] = []
    if isinstance(summary, dict):
        groups = summary.get("groups") if isinstance(summary.get("groups"), list) else []
        for group in groups:
            if not isinstance(group, dict):
                continue
            group_name = str(group.get("displayName") or group.get("name") or "Quota group")
            group_key = group_name.lower()
            gemini_group = "gemini" in group_key
            claude_gpt_group = "claude" in group_key and "gpt" in group_key
            group_row = {
                "displayName": group_name,
                "description": group.get("description"),
                "buckets": [],
            }
            for bucket in group.get("buckets") or []:
                if not isinstance(bucket, dict):
                    continue
                bucket_id = str(bucket.get("bucketId") or bucket.get("id") or "")
                rf = bucket.get("remainingFraction") if "remainingFraction" in bucket else bucket.get("remaining_fraction")
                remaining_pct = _remaining_percent_from_fraction(rf)
                bucket_name = bucket.get("displayName") or bucket.get("name") or bucket_id
                reset_time = bucket.get("resetTime") or bucket.get("reset_time") or bucket.get("resetsAt")
                item = {
                    "bucketId": bucket_id,
                    "displayName": bucket_name,
                    "window": bucket.get("window"),
                    "remainingFraction": finite_number(rf),
                    "remainingPercent": remaining_pct,
                    "resetsAt": reset_time,
                    "description": bucket.get("description"),
                }
                group_row["buckets"].append(item)
                if (gemini_group or claude_gpt_group) and bucket_id:
                    prefix = "agy" if gemini_group else "agy-claudegpt"
                    normalized_bucket_id = bucket_id
                    if claude_gpt_group:
                        lowered_bucket = bucket_id.lower()
                        if "weekly" in lowered_bucket:
                            normalized_bucket_id = "weekly"
                        elif "5h" in lowered_bucket or "five" in lowered_bucket:
                            normalized_bucket_id = "5h"
                    shared_family = "Gemini Models" if gemini_group else "Claude and GPT models"
                    windows.append(
                        window(
                            id=f"{prefix}-{normalized_bucket_id}",
                            label=f"{group_name}: {bucket_name}",
                            kind="plan_allowance",
                            unit="percent",
                            used_percent=None if remaining_pct is None else max(0.0, min(100.0, 100.0 - remaining_pct)),
                            remaining_percent=remaining_pct,
                            resets_at=reset_time,
                            notes=f"Shared {shared_family} group from retrieveUserQuotaSummary.",
                            evidence=f"bucketId={bucket_id} group={group_name} window={bucket.get('window')}",
                            now=now,
                        )
                    )
            other_groups.append(group_row)

    if not flash38:
        notes.append("No retrieveUserQuota/fetchAvailableModels key contains gemini-3.8. Gemini 3.8 Flash remaining allowance is unavailable.")

    metrics: dict[str, Any] = {
        "quotaModelCount": len(models),
        "gemini38FlashQuotaRows": len(flash38),
        "gemini38FlashAllowance": "available" if flash38 else "unavailable",
        "subscriptionTierId": None,
        "subscriptionTierName": None,
    }
    if isinstance(load, dict):
        tier = load.get("currentTier") if isinstance(load.get("currentTier"), dict) else {}
        metrics["subscriptionTierId"] = tier.get("id")
        metrics["subscriptionTierName"] = tier.get("name")
        paid = load.get("paidTier") if isinstance(load.get("paidTier"), dict) else {}
        metrics["paidTierId"] = paid.get("id")
        metrics["paidTierName"] = paid.get("name")
        metrics["cloudaicompanionProject"] = load.get("cloudaicompanionProject")
        metrics["gcpManaged"] = load.get("gcpManaged")
    if other_groups:
        metrics["quotaSummaryGroups"] = other_groups
    return {"windows": windows, "metrics": metrics, "models": models, "notes": notes}


def parse_antigravity_local_quota(
    user_status_payload: Any,
    summary_payload: Any,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Normalize Antigravity's localhost LanguageServer quota responses."""
    user_status = (
        user_status_payload.get("userStatus")
        if isinstance(user_status_payload, dict) and isinstance(user_status_payload.get("userStatus"), dict)
        else {}
    )
    configs = (
        (user_status.get("cascadeModelConfigData") or {}).get("clientModelConfigs")
        if isinstance(user_status.get("cascadeModelConfigData"), dict)
        else []
    )
    buckets: list[dict[str, Any]] = []
    for config in configs or []:
        if not isinstance(config, dict):
            continue
        quota_info = config.get("quotaInfo") if isinstance(config.get("quotaInfo"), dict) else {}
        model_id = config.get("modelId") or config.get("label")
        if not model_id or not quota_info:
            continue
        buckets.append(
            {
                "modelId": model_id,
                "remainingFraction": quota_info.get("remainingFraction"),
                "resetTime": quota_info.get("resetTime"),
                "tokenType": quota_info.get("tokenType"),
            }
        )
    summary = summary_payload.get("response") if isinstance(summary_payload, dict) else None
    if not isinstance(summary, dict):
        summary = summary_payload if isinstance(summary_payload, dict) else {}
    tier = user_status.get("userTier") if isinstance(user_status.get("userTier"), dict) else {}
    parsed = parse_agy_quota(
        {"buckets": buckets},
        summary=summary,
        load={"currentTier": tier},
        now=now,
    )
    from_cli = isinstance(summary_payload, dict) and summary_payload.get("quotaSource") == "agy-cli"
    parsed["metrics"].update(
        {
            "identitySource": "agy-cli-quota-command" if from_cli else "antigravity-local-language-server",
            "accountEmail": user_status.get("email"),
            "agyCliAccountMatched": None,
        }
    )
    parsed["notes"] = [
        "Quota is read from the local non-inference `agy --print /quota` command (Antigravity app not reachable)."
        if from_cli
        else "Quota is read from the active Antigravity LanguageServer on localhost.",
        "Gemini weekly and five-hour buckets are shared by the Gemini Models family.",
        "Absolute token totals are not returned; remainingFraction is the authoritative remaining share.",
    ]
    return parsed


def parse_antigravity_processes(output: str) -> list[dict[str, Any]]:
    """Find local Antigravity app/CLI quota servers without retaining command lines."""
    processes: list[dict[str, Any]] = []
    for raw_line in output.splitlines():
        match = re.match(r"\s*(\d+)\s+(.+)$", raw_line)
        if not match:
            continue
        pid = int(match.group(1))
        command = match.group(2).strip()
        executable = command.split(None, 1)[0].strip("\"'")
        basename = Path(executable).name.lower()
        lower = command.lower()
        if basename == "agy":
            processes.append({"pid": pid, "csrfToken": None, "kind": "cli"})
            continue
        if "language_server" not in basename:
            continue
        if "antigravity.app/" not in lower and "--app_data_dir antigravity" not in lower and "--app_data_dir=antigravity" not in lower:
            continue
        token_match = re.search(r"--csrf_token(?:=|\s+)([^\s]+)", command, flags=re.IGNORECASE)
        if not token_match:
            continue
        processes.append({"pid": pid, "csrfToken": token_match.group(1), "kind": "app"})
    return sorted(processes, key=lambda item: int(item["pid"]), reverse=True)


def _fill_agy_quota_from_text(data: dict[str, Any], text: Any) -> dict[str, Any]:
    """Fill buckets missing remaining_fraction from agy's tab table ("Group\tBucket\t43%\treset")."""
    table: dict[tuple[str, str], str] = {}
    if isinstance(text, str):
        for line in text.splitlines():
            cols = line.split("\t")
            if len(cols) >= 3 and cols[2].strip().endswith("%"):
                table[(cols[0].strip(), cols[1].strip())] = cols[2].strip()
    if not table:
        return data
    groups = []
    for group in data.get("groups") or []:
        if not isinstance(group, dict):
            groups.append(group)
            continue
        group = dict(group)
        buckets = []
        for bucket in group.get("buckets") or []:
            if isinstance(bucket, dict) and bucket.get("remaining_fraction") is None and bucket.get("remainingFraction") is None:
                pct = table.get((str(group.get("name") or group.get("displayName") or ""), str(bucket.get("name") or bucket.get("displayName") or "")))
                if pct is not None:
                    bucket = {**bucket, "remaining_fraction": pct}
            buckets.append(bucket)
        group["buckets"] = buckets
        groups.append(group)
    return {**data, "groups": groups}


# Skip the optional `agy models` call when the quota probe took longer than one timeout.
CATALOG_SKIP_AFTER_SECONDS = 45
_clock = time.monotonic


class _CatalogSkipped(Exception):
    pass


class GeminiProvider(BaseProvider):
    id = "gemini"
    title = "Gemini 3.8 Flash (agy / Antigravity)"

    def _get_agy_bin(self) -> str:
        bin_path = self.options.get("agyBin") or AGY_BIN
        bin_path = os.path.expanduser(bin_path)
        return bin_path if Path(bin_path).exists() else "agy"

    def _probe_antigravity_cli(self, ctx: ProviderContext) -> tuple[Any, Any]:
        if ctx.agy_cli_probe is not None:
            return ctx.agy_cli_probe()
        agy = self._get_agy_bin()
        try:
            argv = [agy, "--print", "/quota", "--output-format", "json"]
            kwargs = {
                "capture_output": True,
                "text": True,
                "timeout": 45,
                "env": _child_env(GEMINI_AUTH_OVERRIDES),
            }
            try:
                proc = subprocess.run(argv, **kwargs)
            except subprocess.TimeoutExpired:
                # agy can be slow to warm immediately after launchd starts the service.
                # Retry before the provider-level backoff is recorded.
                proc = subprocess.run(argv, **kwargs)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SourceError(f"agy quota command failed: {type(exc).__name__}", retryable=True) from exc
        if proc.returncode != 0:
            err = _safe_stderr(proc.stderr) or f"exited {proc.returncode}"
            raise SourceError(f"agy quota error: {err}", retryable=True)
        try:
            payload = json.loads(proc.stdout)
        except Exception as exc:
            raise SourceError(f"agy quota returned invalid JSON: {type(exc).__name__}", retryable=True) from exc
        cmd = payload.get("command") if isinstance(payload, dict) else {}
        data = cmd.get("data") if isinstance(cmd, dict) else {}
        if not isinstance(data, dict) or not data.get("groups"):
            raise SourceError("agy quota returned no quota groups", retryable=True)
        return {"userStatus": {}}, {"response": _fill_agy_quota_from_text(data, payload.get("response")), "quotaSource": "agy-cli"}

    def _probe_antigravity_local(self, ctx: ProviderContext) -> tuple[Any, Any]:
        if ctx.antigravity_probe is not None:
            return ctx.antigravity_probe()
        server_error = None
        candidates = []
        try:
            ps = subprocess.run(
                ["/bin/ps", "-ax", "-o", "pid=,command="],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if ps.returncode == 0:
                candidates = parse_antigravity_processes(ps.stdout)
            else:
                server_error = f"ps exited {ps.returncode}"
        except (OSError, subprocess.TimeoutExpired) as exc:
            server_error = f"process discovery failed: {type(exc).__name__}"

        if not candidates and server_error is None:
            server_error = "Antigravity local quota server is not running"

        for candidate in candidates:
            token = candidate.get("csrfToken")
            if not token:
                if server_error is None:
                    server_error = "candidate process has no CSRF token"
                continue
            try:
                lsof = subprocess.run(
                    ["/usr/sbin/lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-a", "-p", str(candidate["pid"])],
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
            except (OSError, subprocess.TimeoutExpired):
                server_error = "lsof port lookup failed"
                continue
            ports = sorted(
                {
                    int(match.group(1))
                    for match in re.finditer(r":(\d+)\s+\(LISTEN\)", lsof.stdout if lsof.returncode == 0 else "")
                }
            )
            if not ports and server_error is None:
                server_error = "no listening ports found"
            headers: dict[str, str] = {"X-Codeium-Csrf-Token": str(token)}
            for port in ports:
                for scheme in ("https", "http"):
                    base = f"{scheme}://127.0.0.1:{port}/exa.language_server_pb.LanguageServerService"
                    try:
                        user_status = ctx.loopback_fetch(
                            f"{base}/GetUserStatus",
                            headers=headers,
                            body={"metadata": {"ideName": "antigravity", "extensionName": "antigravity", "ideVersion": "unknown", "locale": "en"}},
                            timeout=5,
                        )
                        if not isinstance(user_status, dict) or not isinstance(user_status.get("userStatus"), dict):
                            continue
                        summary = ctx.loopback_fetch(
                            f"{base}/RetrieveUserQuotaSummary",
                            headers=headers,
                            body={"forceRefresh": True},
                            timeout=8,
                        )
                        return user_status, summary
                    except SourceError as exc:
                        server_error = str(exc)

        # Fall back to agy CLI probe
        try:
            return self._probe_antigravity_cli(ctx)
        except SourceError as cli_exc:
            cli_reason = str(cli_exc)
            ls_reason = server_error or "LanguageServer not reachable"
            raise SourceError(
                f"Antigravity local quota unavailable: {ls_reason}; {cli_reason}",
                retryable=True,
            ) from cli_exc

    def collect(self, ctx: ProviderContext) -> dict[str, Any]:
        now = ctx.now
        source = "Antigravity localhost LanguageServer, else local `agy --print /quota`"
        title = self.title
        quota_part: dict[str, Any] = {
            "status": "unavailable",
            "windows": [],
            "metrics": {"agyCliAccountMatched": None},
            "models": [],
            "notes": [
                "Quota is read from local Antigravity LanguageServer or agy CLI quota command.",
                "OmniRoute is not used for Gemini quota. google_accounts.json is not treated as agy identity.",
            ],
            "error": None,
            "sourceTimestamp": isoformat(now),
        }
        catalog_part: dict[str, Any] = {"status": "unavailable", "metrics": {}, "models": [], "error": None, "notes": []}

        # Retry backoff check for Gemini
        quota_started = _clock()
        if ctx.backed_off("gemini"):
            quota_part["status"] = "error"
            quota_part["error"] = f"Backoff after: {ctx.last_error.get('gemini')}"
        else:
            try:
                user_status, summary = self._probe_antigravity_local(ctx)
                parsed = parse_antigravity_local_quota(user_status, summary, now=now)
                quota_part["windows"] = parsed["windows"]
                quota_part["metrics"].update(parsed["metrics"])
                quota_part["models"] = parsed["models"]
                quota_part["notes"] = parsed["notes"]
                usable = [w for w in parsed["windows"] if w.get("usedPercent") is not None]
                quota_part["status"] = "ok" if usable else "unavailable"
                if not usable:
                    quota_part["error"] = "Antigravity quota source returned no usable Gemini quota buckets"
            except SourceError as exc:
                ctx.mark_backoff("gemini", exc)
                quota_part["status"] = "unavailable"
                quota_part["error"] = str(exc)

        quota_part = ctx.part_or_stale("gemini", "quota", quota_part)

        agy = self._get_agy_bin()
        try:
            if _clock() - quota_started > CATALOG_SKIP_AFTER_SECONDS:
                # A cold quota probe (timeout plus retry) already used the budget; the catalog
                # is optional, so publish the windows now and fetch it next cycle.
                raise _CatalogSkipped()
            proc = subprocess.run([agy, "models"], capture_output=True, text=True, timeout=20, env=_child_env(GEMINI_AUTH_OVERRIDES))
            catalog = []
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    if "\t" not in line:
                        continue
                    model_id, label = line.split("\t", 1)
                    catalog.append({"model": model_id.strip(), "label": label.strip(), "scope": "agy_model_catalog"})
            catalog_part["metrics"] = {
                "agyModelsExit": proc.returncode,
                "catalogCount": len(catalog),
                "gemini38FlashVariants": len([m for m in catalog if "gemini-3.8-flash" in m.get("model", "")]),
            }
            catalog_part["models"] = [m for m in catalog if "gemini-3.8-flash" in m.get("model", "")]
            catalog_part["status"] = "ok" if proc.returncode == 0 else "error"
            if proc.returncode != 0:
                catalog_part["error"] = f"agy models: {_safe_stderr(proc.stderr) or f'exited {proc.returncode}'}"
        except _CatalogSkipped:
            catalog_part["notes"] = ["agy models skipped this cycle because the quota probe was slow."]
        except (OSError, subprocess.TimeoutExpired) as exc:
            catalog_part["status"] = "error"
            catalog_part["error"] = f"agy models: {type(exc).__name__}"

        flash38 = int((quota_part.get("metrics") or {}).get("gemini38FlashQuotaRows") or 0)
        primary = quota_part.get("status") or "unavailable"
        if primary == "ok" and flash38 == 0:
            primary_status = "unavailable"
            status = "ok"
        else:
            primary_status = primary
            status = primary if primary in {"ok", "stale", "unavailable"} else "error"

        metrics = {**(catalog_part.get("metrics") or {}), **(quota_part.get("metrics") or {})}
        models = list(quota_part.get("models") or []) + list(catalog_part.get("models") or [])
        notes = list(quota_part.get("notes") or []) + list(catalog_part.get("notes") or [])
        errors = [e for e in (quota_part.get("error"), catalog_part.get("error")) if e]

        return provider_card(
            id="gemini",
            title=title,
            status=status,
            primary_status=primary_status,
            scope="agy_antigravity_account",
            display_scope="agy / Antigravity account",
            source=source,
            source_timestamp=parse_timestamp(quota_part.get("sourceTimestamp")) or now,
            windows=list(quota_part.get("windows") or []),
            metrics=metrics,
            models=models[:40],
            notes=notes,
            stale=primary == "stale",
            error="; ".join(errors) if errors else None,
        )
