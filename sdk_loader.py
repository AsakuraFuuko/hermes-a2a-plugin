"""Load the installed upstream ``a2a-sdk`` without colliding with the plugin package."""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import sys
from pathlib import Path

_SDK_ALIAS = "_hermes_upstream_a2a_sdk"


def _sdk_package_root() -> Path:
    dist = importlib.metadata.distribution("a2a-sdk")
    root = Path(dist.locate_file("a2a"))
    if not root.exists():
        raise FileNotFoundError(f"a2a-sdk package root not found: {root}")
    return root


def load_sdk_package():
    """Load upstream ``a2a`` package under a stable alias."""
    existing = sys.modules.get(_SDK_ALIAS)
    if existing is not None:
        return existing

    package_root = _sdk_package_root()
    init_py = package_root / "__init__.py"
    spec = importlib.util.spec_from_file_location(
        _SDK_ALIAS,
        init_py,
        submodule_search_locations=[str(package_root)],
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to build import spec for upstream a2a-sdk at {init_py}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[_SDK_ALIAS] = module
    spec.loader.exec_module(module)
    return module


def import_sdk(module_name: str):
    """Import a submodule from the upstream ``a2a-sdk`` package.

    The installed SDK uses absolute imports like ``from a2a.server ...``.
    Because this plugin itself is also imported as top-level package ``a2a``,
    we temporarily point ``sys.modules['a2a']`` at the upstream SDK package
    while resolving the requested SDK module.
    """
    sdk_pkg = load_sdk_package()
    plugin_pkg = sys.modules.get("a2a")
    try:
        sys.modules["a2a"] = sdk_pkg
        return importlib.import_module(f"a2a.{module_name}")
    finally:
        if plugin_pkg is not None:
            sys.modules["a2a"] = plugin_pkg
        else:
            sys.modules.pop("a2a", None)
