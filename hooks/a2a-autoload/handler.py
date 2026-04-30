"""Auto-load A2A plugin and server on gateway startup."""

import logging

logger = logging.getLogger("a2a-autoload")


async def handle(event_type: str, context: dict):
    """Called when the Hermes gateway emits gateway:startup."""
    try:
        logger.info("Loading plugins...")

        from hermes_cli.plugins import discover_plugins

        discover_plugins()
        logger.info("Plugins loaded successfully")

        import a2a

        if a2a.ensure_server_running():
            logger.info("A2A server is running")
        else:
            logger.warning("A2A server is not running")
    except Exception as e:
        logger.error("Failed to load A2A plugin/server: %s", e, exc_info=True)
        raise
