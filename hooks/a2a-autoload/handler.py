"""Auto-load A2A plugin and server on gateway startup."""

import logging
import sys
from pathlib import Path

logger = logging.getLogger("a2a-autoload")


async def handle(event_type: str, context: dict):
    """Called when the Hermes gateway emits gateway:startup."""
    try:
        logger.info("Loading plugins...")

        from hermes_cli.plugins import discover_plugins

        discover_plugins()
        logger.info("Plugins loaded successfully")

        hermes_home = Path.home() / ".hermes"
        plugin_parent = hermes_home / "plugins"
        plugin_dir = plugin_parent / "a2a"
        if str(plugin_parent) not in sys.path:
            sys.path.insert(0, str(plugin_parent))

        # Prefer the user-installed Hermes plugin over any third-party `a2a`
        # package that may already be importable in the gateway environment.
        existing = sys.modules.get("a2a")
        if existing is not None and not hasattr(existing, "ensure_server_running"):
            sys.modules.pop("a2a", None)

        import a2a

        if a2a.ensure_server_running():
            logger.info("A2A server is running")
        else:
            logger.warning("A2A server is not running")
    except Exception as e:
        logger.error("Failed to load A2A plugin/server: %s", e, exc_info=True)
        raise
