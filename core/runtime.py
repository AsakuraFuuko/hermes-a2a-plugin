#!/usr/bin/env python3
"""A2A runtime resolution helpers.

Keeps A2A server runtime selection independent from the main Hermes chat model
while still reusing Hermes' provider credential resolution.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, Optional

from .types import A2ARuntimeConfig


def _normalize_model(provider: str, model: str) -> str:
    if not model:
        return model
    if "/" in model or not provider:
        return model
    return f"{provider}/{model}"


def resolve_runtime_settings(
    *,
    main_model_cfg: Dict[str, Any],
    plugin_runtime_cfg: Optional[A2ARuntimeConfig],
    resolver: Callable[..., Dict[str, Any]],
    model_override: str = "",
) -> Dict[str, Any]:
    """Resolve the effective runtime settings for the A2A server.

    Priority:
    1. HERMES_A2A_MODEL env override (`provider/model`)
    2. plugins/a2a/config.yaml runtime block
    3. main Hermes model config
    """

    plugin_runtime_cfg = plugin_runtime_cfg or A2ARuntimeConfig()

    explicit_api_key = None
    if plugin_runtime_cfg.api_key_env:
        explicit_api_key = os.environ.get(plugin_runtime_cfg.api_key_env, "") or None
    else:
        inherited_api_key = main_model_cfg.get("api_key") or main_model_cfg.get("api")
        if isinstance(inherited_api_key, str) and inherited_api_key.strip():
            explicit_api_key = inherited_api_key.strip()

    explicit_base_url = plugin_runtime_cfg.base_url or main_model_cfg.get("base_url")

    requested_provider = main_model_cfg.get("provider")
    requested_model = main_model_cfg.get("default") or "anthropic/claude-sonnet-4"
    requested_api_mode = plugin_runtime_cfg.api_mode or main_model_cfg.get("api_mode")
    config_source = "hermes.model"

    if model_override and "/" in model_override:
        requested_provider, requested_model = model_override.split("/", 1)
        config_source = "env:HERMES_A2A_MODEL"
    elif plugin_runtime_cfg.provider or plugin_runtime_cfg.model:
        requested_provider = plugin_runtime_cfg.provider or requested_provider
        requested_model = plugin_runtime_cfg.model or requested_model
        config_source = "plugins.a2a.runtime"

    runtime = resolver(
        requested=requested_provider,
        explicit_api_key=explicit_api_key,
        explicit_base_url=explicit_base_url,
    )

    provider = runtime.get("provider") or requested_provider or ""
    model = _normalize_model(provider, requested_model)
    api_mode = runtime.get("api_mode") or requested_api_mode or ""
    base_url = runtime.get("base_url") or explicit_base_url or ""
    api_key = runtime.get("api_key")
    credential_pool = runtime.get("credential_pool")
    credential_source = runtime.get("source", "unknown")

    return {
        "provider": provider,
        "model": model,
        "api_key": api_key,
        "base_url": base_url,
        "api_mode": api_mode,
        "credential_pool": credential_pool,
        "credential_source": credential_source,
        "credential_available": bool(api_key or credential_pool),
        "requested_provider": requested_provider,
        "requested_model": requested_model,
        "config_source": config_source,
    }


def summarize_runtime_for_health(runtime_settings: Dict[str, Any]) -> Dict[str, Any]:
    """Return the public runtime diagnostics shown by /health."""

    return {
        "provider": runtime_settings.get("provider"),
        "model": runtime_settings.get("model"),
        "api_mode": runtime_settings.get("api_mode"),
        "base_url": runtime_settings.get("base_url"),
        "credential_source": runtime_settings.get("credential_source"),
        "credential_available": runtime_settings.get("credential_available"),
        "config_source": runtime_settings.get("config_source"),
        "requested_provider": runtime_settings.get("requested_provider"),
    }
