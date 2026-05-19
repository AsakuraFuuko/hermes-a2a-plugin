#!/usr/bin/env python3
"""A2A bootstrap platform adapter.

This adapter exists purely to bind the plugin's inbound A2A server lifecycle
to the Hermes gateway platform lifecycle. It does not participate in normal
chat delivery.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from gateway.config import Platform, PlatformConfig, _build_dynamic_platform_member
from gateway.platforms.base import BasePlatformAdapter, SendResult

from .core.config import load_config
from .core.utils import get_logger, get_hermes_home_path
from .storage.server import check_managed_server, start_managed_server

logger = get_logger("adapter")

_PLATFORM_NAME = "a2a_gateway"


def _platform_member() -> Platform:
    """Return a stable dynamic Platform member for the A2A gateway shim."""
    existing = Platform._value2member_map_.get(_PLATFORM_NAME)
    if existing is not None:
        return existing
    return _build_dynamic_platform_member(Platform, _PLATFORM_NAME)


def _config_path() -> Path:
    return get_hermes_home_path() / "plugins" / "a2a" / "config.yaml"


def _load_plugin_config():
    return load_config(_config_path())


def check_a2a_gateway_requirements() -> bool:
    """Return True when the plugin is configured for inbound server use."""
    config_path = _config_path()
    if not config_path.exists():
        return False
    try:
        config = _load_plugin_config()
    except Exception as exc:
        logger.warning("A2A gateway config unavailable: %s", exc)
        return False
    return bool(config.enabled and config.server and config.server.enabled)


def a2a_gateway_env_enablement() -> Optional[dict]:
    """Seed a minimal platform config from plugin-owned config state."""
    if not check_a2a_gateway_requirements():
        return None
    return {"bootstrap_only": True}


def a2a_gateway_is_connected(config: PlatformConfig) -> bool:
    """Report live status based on the managed server state."""
    return bool(check_managed_server().get("active"))


class A2AGatewayAdapter(BasePlatformAdapter):
    """Gateway lifecycle shim for the embedded inbound A2A server."""

    def __init__(self, config: PlatformConfig, **kwargs):
        super().__init__(config=config, platform=_platform_member())
        self._running = False

    async def connect(self) -> bool:
        """Ensure the managed A2A server is running."""
        try:
            plugin_config = _load_plugin_config()
        except Exception as exc:
            logger.error("A2A gateway config load failed: %s", exc)
            return False

        if not plugin_config.enabled:
            logger.info("A2A gateway disabled in plugin config")
            return False
        if not plugin_config.server or not plugin_config.server.enabled:
            logger.info("A2A server disabled in plugin config")
            return False

        status = check_managed_server()
        if status.get("active"):
            self._running = True
            logger.info("A2A managed server already running (PID: %s)", status.get("pid"))
            return True

        result = start_managed_server()
        if not result.get("success"):
            logger.error("A2A managed server start failed: %s", result.get("error"))
            return False

        self._running = True
        logger.info("A2A managed server started (PID: %s)", result.get("pid"))
        return True

    async def disconnect(self) -> None:
        """Detach from the gateway lifecycle without stopping the managed server."""
        self._running = False
        logger.info("A2A gateway adapter disconnected")

    async def send(
        self,
        chat_id: str,
        content: str,
        reply_to: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> SendResult:
        return SendResult(
            success=False,
            error="a2a_gateway is a bootstrap-only platform and does not send chat messages",
        )

    async def get_chat_info(self, chat_id: str) -> Dict[str, Any]:
        return {
            "name": "A2A Gateway",
            "type": "service",
            "chat_id": chat_id,
        }


def register_platform(ctx) -> None:
    """Register the bootstrap-only A2A gateway platform."""
    ctx.register_platform(
        name=_PLATFORM_NAME,
        label="A2A Gateway",
        adapter_factory=lambda cfg: A2AGatewayAdapter(cfg),
        check_fn=check_a2a_gateway_requirements,
        is_connected=a2a_gateway_is_connected,
        env_enablement_fn=a2a_gateway_env_enablement,
        emoji="🛰️",
        allow_update_command=False,
        platform_hint=(
            "You are operating through the internal A2A gateway bootstrap "
            "platform. This platform is for service lifecycle only, not user chat."
        ),
    )
