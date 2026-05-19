"""Gateway runtime adapter for the rewritten A2A plugin."""

from __future__ import annotations

from gateway.config import Platform, PlatformConfig, _build_dynamic_platform_member
from gateway.platforms.base import BasePlatformAdapter, SendResult

from .plugin_state import get_config
from .storage.server import check_runtime, start_runtime

_PLATFORM_NAME = "a2a_gateway"


def _platform_member() -> Platform:
    existing = Platform._value2member_map_.get(_PLATFORM_NAME)
    if existing is not None:
        return existing
    return _build_dynamic_platform_member(Platform, _PLATFORM_NAME)


def check_requirements() -> bool:
    config = get_config()
    return bool(config.enabled and config.server.enabled)


def env_enablement():
    if not check_requirements():
        return None
    return {"bootstrap_only": True}


def is_connected(config: PlatformConfig) -> bool:
    return bool(check_runtime().get("active"))


class A2AGatewayAdapter(BasePlatformAdapter):
    def __init__(self, config: PlatformConfig, **kwargs):
        super().__init__(config=config, platform=_platform_member())

    async def connect(self) -> bool:
        status = check_runtime()
        if status.get("active"):
            return True
        result = start_runtime()
        return bool(result.get("success"))

    async def disconnect(self) -> None:
        return None

    async def send(self, chat_id: str, content: str, reply_to=None, metadata=None) -> SendResult:
        return SendResult(success=False, error="a2a_gateway is runtime-only")

    async def get_chat_info(self, chat_id: str) -> dict:
        return {"name": "A2A Gateway", "type": "service", "chat_id": chat_id}


def register_platform(ctx) -> None:
    ctx.register_platform(
        name=_PLATFORM_NAME,
        label="A2A Gateway",
        adapter_factory=lambda cfg: A2AGatewayAdapter(cfg),
        check_fn=check_requirements,
        is_connected=is_connected,
        env_enablement_fn=env_enablement,
        emoji="🛰️",
        allow_update_command=False,
        platform_hint="This is an internal A2A runtime platform.",
    )

