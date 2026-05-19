"""Lightweight shutdown helpers for the A2A plugin server."""

from __future__ import annotations

from types import ModuleType
from typing import Mapping


def close_loaded_http_client(modules: Mapping[str, ModuleType]) -> bool:
    """Close the plugin HTTP client if the tool module is already loaded."""
    module = modules.get("a2a.tools.a2a_tools") or modules.get("tools.a2a_tools")
    if module is None:
        return False

    getter = getattr(module, "_get_http_client", None)
    if not callable(getter):
        return False

    client = getter()
    if getattr(client, "is_closed", True):
        return False

    client.close()
    return True
