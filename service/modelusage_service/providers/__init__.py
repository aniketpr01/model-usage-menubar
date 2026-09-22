"""Provider discovery and registry."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from typing import Any

from modelusage_service.providers.base import BaseProvider, Provider

_REGISTRY: dict[str, type[Provider]] = {}
_ORDER = ("codex", "claude", "openrouter", "omniroute", "zai", "grok", "gemini")


def register(provider_class: type[Provider]) -> type[Provider]:
    provider_id = getattr(provider_class, "id", "")
    if not isinstance(provider_id, str) or not provider_id:
        raise ValueError("provider class must define a non-empty id")
    _REGISTRY[provider_id] = provider_class
    return provider_class


def discover() -> dict[str, type[Provider]]:
    for module_info in pkgutil.iter_modules(__path__):
        if module_info.name == "base" or module_info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{__name__}.{module_info.name}")
        for _, candidate in inspect.getmembers(module, inspect.isclass):
            if candidate is BaseProvider or not issubclass(candidate, BaseProvider):
                continue
            if candidate.__module__ == module.__name__ and not inspect.isabstract(candidate):
                register(candidate)
    return dict(_REGISTRY)


def all_provider_classes() -> list[type[Provider]]:
    """Return all known provider classes in canonical order."""
    discovered = discover()
    ordered = [discovered[provider_id] for provider_id in _ORDER if provider_id in discovered]
    ordered.extend(discovered[key] for key in sorted(discovered) if key not in _ORDER)
    return ordered


def get_enabled_providers(config: dict[str, Any]) -> list[BaseProvider]:
    """Instantiate providers that are enabled in *config*.

    Each provider's constructor receives the per-provider options dict from
    ``config["service"]["providers"][<id>]["options"]``.
    """
    from modelusage_service.config import get_provider_options, is_provider_enabled

    result: list[BaseProvider] = []
    for cls in all_provider_classes():
        if is_provider_enabled(config, cls.id):
            opts = get_provider_options(config, cls.id)
            result.append(cls(options=opts))
    return result
