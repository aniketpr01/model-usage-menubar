"""Configuration loader with layered merging: defaults -> user override -> env vars."""

from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path
from typing import Any, Mapping

REPO_DEFAULTS_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "defaults.json"
USER_CONFIG_PATH = Path.home() / "Library" / "Application Support" / "ModelUsage" / "config.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "service": {
        "host": "127.0.0.1",
        "port": 17321,
        "refreshSeconds": 600,
        "staleAfterSeconds": 690,
        "allowNetworks": [],
        "allowHosts": [],
        "webPage": True,
        "providers": {
            "codex": {"enabled": True, "options": {}},
            "claude": {"enabled": True, "options": {}},
            "openrouter": {"enabled": True, "options": {"envFiles": ["~/.env"]}},
            "omniroute": {"enabled": True, "options": {"envFiles": ["~/.zshrc"]}},
            "zai": {"enabled": True, "options": {"envFiles": ["~/.env"]}},
            "grok": {"enabled": True, "options": {}},
            "gemini": {"enabled": True, "options": {"agyBin": "~/.local/bin/agy"}},
        },
    },
    "menubar": {
        "endpoint": "http://127.0.0.1:17321",
        "pollSeconds": 60,
        "timeZone": "system",
        "columns": [
            {"label": "OAI", "provider": "codex", "window": "codex-primary", "metric": "remainingPercent", "field": "remainingPercent", "title": "OpenAI Codex", "enabled": True},
            {"label": "CC", "provider": "claude", "window": "claude-weekly", "metric": "remainingPercent", "field": "remainingPercent", "title": "Claude Code", "fiveHourWindow": "claude-five-hour", "enabled": True},
            {"label": "GRK", "provider": "grok", "window": "grok-included-allowance", "metric": "remainingPercent", "field": "remainingPercent", "title": "Grok 4.6", "enabled": True},
            {"label": "GEM", "provider": "gemini", "window": "agy-gemini-weekly", "metric": "remainingPercent", "field": "remainingPercent", "title": "Google Gemini", "fiveHourWindow": "agy-gemini-5h", "enabled": True},
            {"label": "AGC", "provider": "gemini", "window": "agy-claudegpt-weekly", "metric": "remainingPercent", "field": "remainingPercent", "title": "AGY Claude/GPT", "fiveHourWindow": "agy-claudegpt-5h", "enabled": True},
            {"label": "OR", "provider": "openrouter", "window": "openrouter-account-credits", "metric": "usd", "field": "remaining", "title": "OpenRouter", "enabled": True},
        ],
        "thresholds": {"green": 30, "orange": 10},
        "notifications": {"enabled": True, "belowPercent": 10},
        "menuExtraWindows": [],
        "layout": {
            "gap": 10.0,
            "paddingX": 3.0,
            "slotGap": 3.0,
            "internalPadding": 1.0,
            "labelFontSize": 8.5,
            "valueFontSize": 9.0,
            "countdownFontSize": 8.0,
        },
    },
}


class ConfigError(Exception):
    pass


def deep_merge(base: Any, override: Any) -> Any:
    """Deeply merge dictionaries.

    Non-dict values (including lists like columns or allowNetworks) replace wholesale.
    """
    if not isinstance(base, dict) or not isinstance(override, dict):
        return copy.deepcopy(override)
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def load_defaults(defaults_path: Path | str | None = None) -> dict[str, Any]:
    path = Path(defaults_path) if defaults_path else REPO_DEFAULTS_PATH
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return copy.deepcopy(DEFAULT_CONFIG)


def load_config(
    config_path: Path | str | None = None,
    defaults_path: Path | str | None = None,
    env: Mapping[str, str] | None = None,
    raise_on_error: bool = False,
) -> dict[str, Any]:
    """Load layered configuration: repo defaults -> user config -> env vars.

    - defaults: from defaults_path or config/defaults.json or embedded DEFAULT_CONFIG.
    - user override: from config_path or MODELUSAGE_CONFIG or USER_CONFIG_PATH.
    - env vars: MODELUSAGE_HOST, MODELUSAGE_PORT, MODELUSAGE_REFRESH_SECONDS,
                MODELUSAGE_STALE_AFTER_SECONDS.
    """
    environ = os.environ if env is None else env
    defaults = load_defaults(defaults_path)

    # Determine user override path
    user_path: Path | None = None
    if config_path is not None:
        user_path = Path(config_path).expanduser()
    elif environ.get("MODELUSAGE_CONFIG"):
        user_path = Path(environ["MODELUSAGE_CONFIG"]).expanduser()
    else:
        user_path = USER_CONFIG_PATH

    cfg = copy.deepcopy(defaults)
    if user_path and user_path.is_file():
        try:
            content = user_path.read_text(encoding="utf-8")
            user_data = json.loads(content)
            if not isinstance(user_data, dict):
                raise ConfigError("top level must be a JSON object")
            cfg = deep_merge(cfg, user_data)
            validate_config(cfg)
        except Exception as exc:
            if raise_on_error:
                raise ConfigError(f"Failed to load user config from {user_path}: {exc}") from exc
            # Invalid user config never stops the service: fall back to the defaults.
            print(f"Config error in {user_path}: {exc}; using defaults", file=sys.stderr)
            cfg = copy.deepcopy(defaults)

    try:
        _apply_env(cfg, environ)
        validate_config(cfg)
    except ConfigError as exc:
        if raise_on_error:
            raise
        print(f"Config error: {exc}; using defaults", file=sys.stderr)
        cfg = copy.deepcopy(DEFAULT_CONFIG)
    return cfg


def _apply_env(cfg: dict[str, Any], environ: Mapping[str, str]) -> None:
    """Apply MODELUSAGE_* scalar overrides; raise ConfigError on malformed values."""
    service = cfg.setdefault("service", {})
    if "MODELUSAGE_HOST" in environ:
        service["host"] = environ["MODELUSAGE_HOST"]
    for env_key, cfg_key in (
        ("MODELUSAGE_PORT", "port"),
        ("MODELUSAGE_REFRESH_SECONDS", "refreshSeconds"),
        ("MODELUSAGE_STALE_AFTER_SECONDS", "staleAfterSeconds"),
    ):
        if env_key in environ:
            try:
                service[cfg_key] = int(environ[env_key])
            except ValueError:
                raise ConfigError(f"Invalid {env_key}: {environ[env_key]}") from None


def validate_config(cfg: dict[str, Any]) -> None:
    service = cfg.get("service")
    if not isinstance(service, dict):
        raise ConfigError("service must be an object")
    host = service.get("host")
    port = service.get("port")
    if not isinstance(host, str) or not host.strip():
        raise ConfigError("service.host must be a non-empty string")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ConfigError("service.port must be an integer from 1 to 65535")
    for key in ("refreshSeconds", "staleAfterSeconds"):
        value = service.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise ConfigError(f"service.{key} must be a positive number")
    for key in ("allowNetworks", "allowHosts"):
        if not isinstance(service.get(key), list):
            raise ConfigError(f"service.{key} must be an array")
    if not isinstance(service.get("providers"), dict):
        raise ConfigError("service.providers must be an object")


def is_provider_enabled(config: dict[str, Any], provider_id: str) -> bool:
    providers = config.get("service", {}).get("providers", {})
    prov_cfg = providers.get(provider_id)
    if isinstance(prov_cfg, dict):
        return bool(prov_cfg.get("enabled", True))
    return True


def get_provider_options(config: dict[str, Any], provider_id: str) -> dict[str, Any]:
    providers = config.get("service", {}).get("providers", {})
    prov_cfg = providers.get(provider_id)
    if isinstance(prov_cfg, dict):
        opts = prov_cfg.get("options")
        if isinstance(opts, dict):
            return dict(opts)
    return {}
