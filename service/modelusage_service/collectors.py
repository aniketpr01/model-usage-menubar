"""Collector orchestrator using the provider registry.

Backward-compatible: re-exports every parse function and constant that tests and
shims reference, so ``from modelusage_service.collectors import X`` keeps working.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

# ── core helpers (re-export for backward compat) ──────────────────────────────
from modelusage_service.core import (
    isoformat,
    load_credentials,
    load_env_file,
    load_named_keys_from_text,
    parse_timestamp,
    provider_card,
    utc_now,
    window,
)

# ── base provider types (re-export) ──────────────────────────────────────────
from modelusage_service.providers.base import (
    BACKOFF_SECONDS,
    BaseProvider,
    ProviderContext,
    SourceError,
    _http_json,
    _loopback_json,
)

# ── per-provider parse functions (re-export) ──────────────────────────────────
from modelusage_service.providers.codex import (
    CodexAppServer,
    parse_codex_rate_limits,
    parse_codex_usage,
)
from modelusage_service.providers.claude import (
    collect_claude,
    parse_claude_usage,
    read_claude_oauth,
)
from modelusage_service.providers.openrouter import parse_openrouter
from modelusage_service.providers.omniroute import parse_omniroute
from modelusage_service.providers.zai import parse_zai_quota
from modelusage_service.providers.grok import (
    parse_grok_billing,
    parse_grok_usage_payload,
)
from modelusage_service.providers.gemini import (
    GeminiProvider,
    _remaining_percent_from_fraction,
    parse_agy_quota,
    parse_antigravity_local_quota,
    parse_antigravity_processes,
    _fill_agy_quota_from_text,
)

# ── config support ────────────────────────────────────────────────────────────
from modelusage_service.config import get_provider_options, load_config

# ── provider registry ────────────────────────────────────────────────────────
from modelusage_service.providers import get_enabled_providers

# ── constants ────────────────────────────────────────────────────────────────
REFRESH_SECONDS = 600
STALE_AFTER = REFRESH_SECONDS + 90

# Loading cards for the initial snapshot before any provider has reported.
_LOADING_CARDS: list[tuple[str, str, str, str]] = [
    ("codex", "OpenAI Codex", "ChatGPT account", "codex app-server"),
    ("claude", "Claude Code", "Claude account · shared allowance", "Claude Code OAuth usage"),
    ("openrouter", "DeepSeek V4.1 Flash (OpenRouter)", "OpenRouter account and key", "OpenRouter credits/key"),
    ("omniroute", "DeepSeek / OmniRoute local logs", "Local OmniRoute logs (partial)", "OmniRoute local API"),
    ("zai", "GLM 5.3 Flash (Z.ai Coding Plan)", "Z.ai Coding Plan", "Z.ai quota/limit"),
    ("grok", "Grok", "Grok account (shared allowance)", "grok usage --json"),
    ("gemini", "Google Gemini (agy / Antigravity)", "agy / Antigravity account", "Antigravity localhost LanguageServer or agy CLI quota"),
]


def loading_card(id: str, title: str, scope: str, source: str) -> dict[str, Any]:
    return provider_card(
        id=id,
        title=title,
        status="loading",
        scope=scope,
        source=source,
        notes=["Waiting for the first successful poll of this source."],
    )


def loading_snapshot(providers: list[BaseProvider] | None = None) -> dict[str, Any]:
    """Initial snapshot; with *providers*, only those (enabled) providers get loading cards."""
    now = utc_now()
    cards = [loading_card(pid, title, scope, src) for pid, title, scope, src in _LOADING_CARDS]
    if providers is not None:
        by_id = {card["id"]: card for card in cards}
        cards = [
            by_id.get(p.id) or loading_card(p.id, getattr(p, "title", p.id), "unknown", p.id)
            for p in providers
        ]
    return {
        "generatedAt": isoformat(now),
        "refreshSeconds": REFRESH_SECONDS,
        "staleAfterSeconds": STALE_AFTER,
        "bind": "127.0.0.1:17321",
        "stale": False,
        "loading": True,
        "serverTime": isoformat(now),
        "providers": cards,
    }


def _fingerprint_identity(value: str | None) -> str | None:
    if not value or not isinstance(value, str):
        return None
    text = value.strip().lower()
    if not text:
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def snapshot_stale(generated_at: datetime | None, now: datetime | None = None) -> bool:
    if generated_at is None:
        return True
    now = now or utc_now()
    return (now - generated_at).total_seconds() > STALE_AFTER


class Collector:
    """Provider-based Collector with the same public API as the original."""

    def __init__(
        self,
        home: Path | None = None,
        fetch: Callable[..., Any] | None = None,
        antigravity_probe: Callable[[], tuple[Any, Any]] | None = None,
        loopback_fetch: Callable[..., Any] | None = None,
        agy_cli_probe: Callable[[], tuple[Any, Any]] | None = None,
        config: dict[str, Any] | None = None,
    ):
        self.home = home or Path.home()
        self.fetch = fetch or _http_json
        self._loopback_fetch = loopback_fetch or _loopback_json
        self._antigravity_probe = antigravity_probe
        self._agy_cli_probe = agy_cli_probe
        self._config = config or load_config()
        service_config = self._config.get("service", {})
        # Keep the configured numeric type so /api/usage still reports 600 (not 600.0) by default.
        self.refresh_seconds = service_config.get("refreshSeconds", REFRESH_SECONDS)
        self.stale_after_seconds = service_config.get("staleAfterSeconds", STALE_AFTER)
        self.web_page = bool(service_config.get("webPage", True))
        self._providers = get_enabled_providers(self._config)
        # CodexAppServer is shared across collect cycles.
        codex_bin = get_provider_options(self._config, "codex").get("codexBin")
        self.codex = CodexAppServer(binary=os.path.expanduser(codex_bin)) if isinstance(codex_bin, str) and codex_bin else CodexAppServer()
        self._lock = threading.Lock()
        self._collect_lock = threading.Lock()
        self._snapshot: dict[str, Any] | None = None
        self._generated_at: datetime | None = None
        self._backoff_until: dict[str, float] = {}
        self._last_error: dict[str, str] = {}
        self._last_good: dict[str, dict[str, Any]] = {}
        self._last_parts: dict[str, dict[str, dict[str, Any]]] = {}

    def close(self) -> None:
        self.codex.close()

    def _env_files(self, provider_id: str, default: str) -> list[Path]:
        opts = get_provider_options(self._config, provider_id)
        files = opts.get("envFiles")
        if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
            files = [default]
        # "~" means the collector's home so tests with a fake home never read the real one.
        return [self.home / f[2:] if f.startswith("~/") else Path(f) for f in files]

    def credentials(self) -> dict[str, str]:
        key_files = self._env_files("openrouter", "~/.env") + self._env_files("zai", "~/.env")
        omniroute_files = self._env_files("omniroute", "~/.zshrc")
        if key_files == [self.home / ".env"] * 2 and omniroute_files == [self.home / ".zshrc"]:
            return load_credentials(self.home)
        env: dict[str, str] = {}
        for path in dict.fromkeys(key_files):
            env.update(load_env_file(path))
        for path in omniroute_files:
            env.update(load_named_keys_from_text(path, ("OMNIROUTE_API_KEY",)))
        return env

    # ── backoff / retain / part_or_stale (unchanged logic) ────────────────
    def _backed_off(self, name: str) -> bool:
        return time.monotonic() < self._backoff_until.get(name, 0)

    def _mark_backoff(self, name: str, exc: SourceError) -> None:
        if exc.retryable:
            self._backoff_until[name] = time.monotonic() + max(BACKOFF_SECONDS, exc.retry_after or 0)
        self._last_error[name] = str(exc)

    def _retain(self, card: dict[str, Any]) -> dict[str, Any]:
        pid = str(card.get("id") or "")
        if card.get("status") == "ok" and card.get("primaryStatus") in (None, "ok"):
            self._last_good[pid] = dict(card)
            return card
        prior = self._last_good.get(pid)
        if not prior:
            return card
        if card.get("primaryStatus") in {"ok", "unavailable"}:
            return card
        merged = dict(prior)
        merged["stale"] = True
        merged["status"] = "stale"
        merged["primaryStatus"] = "stale"
        merged["error"] = card.get("error") or prior.get("error")
        notes = list(prior.get("notes") or [])
        notes.append("Showing last good observation; latest poll failed or is stale.")
        if card.get("error"):
            notes.append(f"Latest error: {card.get('error')}")
        merged["notes"] = notes
        return merged

    def _part_or_stale(self, pid: str, name: str, current: dict[str, Any]) -> dict[str, Any]:
        if current.get("status") == "ok":
            self._last_parts.setdefault(pid, {})[name] = dict(current)
            return current
        prior = (self._last_parts.get(pid) or {}).get(name)
        if not prior:
            if not current.get("status"):
                current["status"] = "unavailable"
            return current
        merged = dict(prior)
        merged["stale"] = True
        merged["status"] = "stale"
        merged["error"] = current.get("error") or prior.get("error")
        notes = list(prior.get("notes") or [])
        notes.append(f"Last good {name} retained; latest {name} poll failed.")
        if current.get("error"):
            notes.append(str(current["error"]))
        merged["notes"] = notes
        return merged

    # ── publish / collect / latest (provider-registry driven) ─────────────
    def _publish_provider(self, card: dict[str, Any]) -> None:
        with self._lock:
            snap = self._snapshot or loading_snapshot(self._providers)
            providers = []
            found = False
            for existing in snap.get("providers") or []:
                if existing.get("id") == card.get("id"):
                    providers.append(card)
                    found = True
                else:
                    providers.append(existing)
            if not found:
                providers.append(card)
            loading = any(p.get("status") == "loading" for p in providers)
            snap = dict(snap)
            snap["providers"] = providers
            snap["loading"] = loading
            snap["refreshSeconds"] = self.refresh_seconds
            stamp = utc_now()
            snap["generatedAt"] = isoformat(stamp)
            self._snapshot = snap
            self._generated_at = stamp

    def _build_context(self, now: datetime, creds: dict[str, str]) -> ProviderContext:
        return ProviderContext(
            home=self.home,
            now=now,
            fetch=self.fetch,
            loopback_fetch=self._loopback_fetch,
            credentials=creds,
            codex_server=self.codex,
            backed_off_fn=self._backed_off,
            mark_backoff_fn=self._mark_backoff,
            last_error=self._last_error,
            retain_fn=self._retain,
            part_or_stale_fn=self._part_or_stale,
            antigravity_probe=self._antigravity_probe,
            agy_cli_probe=self._agy_cli_probe,
        )

    def collect(self, *, wait: bool = False) -> dict[str, Any]:
        if not self._collect_lock.acquire(blocking=False):
            if wait:
                with self._collect_lock:
                    return self.latest()
            return self.latest()
        try:
            with self._lock:
                if self._snapshot is None:
                    self._snapshot = loading_snapshot(self._providers)
            now = utc_now()
            creds = self.credentials()
            ctx = self._build_context(now, creds)

            def _run_provider(provider: BaseProvider) -> tuple[str, dict[str, Any]]:
                pctx = ProviderContext(
                    home=ctx.home,
                    now=ctx.now,
                    options=provider.options,
                    fetch=ctx.fetch,
                    loopback_fetch=ctx.loopback_fetch,
                    credentials=ctx.credentials,
                    codex_server=ctx.codex_server,
                    backed_off_fn=ctx.backed_off_fn,
                    mark_backoff_fn=ctx.mark_backoff_fn,
                    last_error=ctx.last_error,
                    retain_fn=ctx.retain_fn,
                    part_or_stale_fn=ctx.part_or_stale_fn,
                    antigravity_probe=ctx.antigravity_probe,
                    agy_cli_probe=ctx.agy_cli_probe,
                )
                return provider.id, provider.collect(pctx)

            with ThreadPoolExecutor(max_workers=7) as pool:
                futs = {pool.submit(_run_provider, p): p for p in self._providers}
                for fut in as_completed(futs):
                    p = futs[fut]
                    try:
                        name, card = fut.result()
                    except Exception as exc:
                        name = p.id
                        card = provider_card(
                            id=name,
                            title=p.title,
                            status="error",
                            primary_status="error",
                            scope="unknown",
                            source="collector",
                            source_timestamp=now,
                            error=str(exc),
                        )
                    if name in {"openrouter", "omniroute", "zai", "claude"}:
                        card = self._retain(card)
                    self._publish_provider(card)
            with self._lock:
                if self._snapshot is not None:
                    self._snapshot["loading"] = False
                    done = utc_now()
                    self._snapshot["generatedAt"] = isoformat(done)
                    self._generated_at = done
            return self.latest()
        finally:
            self._collect_lock.release()

    def latest(self) -> dict[str, Any]:
        with self._lock:
            snap = self._snapshot
            generated = self._generated_at
        if snap is None:
            return loading_snapshot(self._providers)
        stale = generated is None or (utc_now() - generated).total_seconds() > self.stale_after_seconds
        return self._decorate(snap, stale=stale)

    def _decorate(self, snap: dict[str, Any], stale: bool) -> dict[str, Any]:
        out = dict(snap)
        stale_ids = [
            str(p.get("id"))
            for p in (out.get("providers") or [])
            if isinstance(p, dict) and (p.get("stale") or p.get("status") == "stale")
        ]
        out["stale"] = stale
        out["staleComponents"] = stale_ids
        out["refreshSeconds"] = self.refresh_seconds
        out["staleAfterSeconds"] = self.stale_after_seconds
        out["serverTime"] = isoformat(utc_now())
        return out

    # ── direct provider method access (used by some tests) ────────────────
    def _gemini(self, creds: dict[str, str], now: datetime) -> dict[str, Any]:
        """Backward compat: delegate to GeminiProvider directly."""
        provider = None
        for p in self._providers:
            if p.id == "gemini":
                provider = p
                break
        if provider is None:
            provider = GeminiProvider()
        ctx = ProviderContext(
            home=self.home,
            now=now,
            options=provider.options,
            fetch=self.fetch,
            loopback_fetch=self._loopback_fetch,
            credentials=creds,
            backed_off_fn=self._backed_off,
            mark_backoff_fn=self._mark_backoff,
            last_error=self._last_error,
            retain_fn=self._retain,
            part_or_stale_fn=self._part_or_stale,
            antigravity_probe=self._antigravity_probe,
            agy_cli_probe=self._agy_cli_probe,
        )
        return provider.collect(ctx)

    def _codex(self, now: datetime) -> dict[str, Any]:
        """Backward compat: delegate to CodexProvider directly."""
        from modelusage_service.providers.codex import CodexProvider
        provider = None
        for p in self._providers:
            if p.id == "codex":
                provider = p
                break
        if provider is None:
            provider = CodexProvider()
        ctx = ProviderContext(
            home=self.home,
            now=now,
            fetch=self.fetch,
            loopback_fetch=self._loopback_fetch,
            codex_server=self.codex,
            backed_off_fn=self._backed_off,
            mark_backoff_fn=self._mark_backoff,
            last_error=self._last_error,
            retain_fn=self._retain,
            part_or_stale_fn=self._part_or_stale,
        )
        return provider.collect(ctx)

    def _openrouter(self, creds: dict[str, str], now: datetime) -> dict[str, Any]:
        """Backward compat: delegate to OpenRouterProvider directly."""
        from modelusage_service.providers.openrouter import OpenRouterProvider
        provider = None
        for p in self._providers:
            if p.id == "openrouter":
                provider = p
                break
        if provider is None:
            provider = OpenRouterProvider()
        ctx = ProviderContext(
            home=self.home,
            now=now,
            fetch=self.fetch,
            loopback_fetch=self._loopback_fetch,
            credentials=creds,
            backed_off_fn=self._backed_off,
            mark_backoff_fn=self._mark_backoff,
            last_error=self._last_error,
            retain_fn=self._retain,
            part_or_stale_fn=self._part_or_stale,
        )
        return provider.collect(ctx)

    def _probe_antigravity_local(self) -> tuple[Any, Any]:
        """Backward compat for tests that patch this."""
        provider = GeminiProvider()
        ctx = ProviderContext(
            home=self.home,
            now=utc_now(),
            fetch=self.fetch,
            loopback_fetch=self._loopback_fetch,
            agy_cli_probe=self._agy_cli_probe,
        )
        return provider._probe_antigravity_local(ctx)

    def _probe_antigravity_cli(self) -> tuple[Any, Any]:
        """Backward compat for tests that patch this."""
        provider = GeminiProvider()
        ctx = ProviderContext(home=self.home, now=utc_now(), fetch=self.fetch, loopback_fetch=self._loopback_fetch)
        return provider._probe_antigravity_cli(ctx)

    def _grok(self, now: datetime) -> dict[str, Any]:
        """Backward-compatible direct Grok provider access."""
        from modelusage_service.providers.grok import GrokProvider

        provider = GrokProvider()
        if hasattr(self, "_grok_billing"):
            provider._grok_billing = self._grok_billing  # type: ignore[method-assign]
        ctx = ProviderContext(
            home=self.home,
            now=now,
            fetch=self.fetch,
            backed_off_fn=self._backed_off,
            mark_backoff_fn=self._mark_backoff,
            last_error=self._last_error,
            part_or_stale_fn=self._part_or_stale,
        )
        return provider.collect(ctx)
