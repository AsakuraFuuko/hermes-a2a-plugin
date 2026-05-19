"""Configuration loading for the A2A plugin rewrite."""

from __future__ import annotations

from pathlib import Path

import yaml

from .types import PeerConfig, PluginConfig, RuntimeConfig, ServerConfig


def default_config() -> PluginConfig:
    return PluginConfig()


def load_config(path: Path) -> PluginConfig:
    if not path.exists():
        return default_config()

    raw = yaml.safe_load(path.read_text()) or {}
    peers = [
        PeerConfig(
            name=str(item.get("name", "")).strip(),
            url=str(item.get("url", "")).strip(),
            token_env=str(item.get("token_env", "")).strip(),
            capabilities=[str(v) for v in item.get("capabilities", []) if str(v).strip()],
        )
        for item in raw.get("peers", []) or []
        if isinstance(item, dict)
    ]
    server_raw = raw.get("server", {}) or {}
    runtime_raw = raw.get("runtime", {}) or {}
    return PluginConfig(
        enabled=bool(raw.get("enabled", True)),
        peers=peers,
        server=ServerConfig(
            enabled=bool(server_raw.get("enabled", True)),
            host=str(server_raw.get("host", "0.0.0.0")).strip(),
            port=int(server_raw.get("port", 18802)),
            token_env=str(server_raw.get("token_env", "HERMES_A2A_TOKEN")).strip(),
            public_host=str(server_raw.get("public_host", "127.0.0.1")).strip(),
            public_base_url=str(server_raw.get("public_base_url", "")).strip(),
        ),
        runtime=RuntimeConfig(
            provider=str(runtime_raw.get("provider", "")).strip(),
            model=str(runtime_raw.get("model", "")).strip(),
            api_key_env=str(runtime_raw.get("api_key_env", "")).strip(),
            base_url=str(runtime_raw.get("base_url", "")).strip(),
            api_mode=str(runtime_raw.get("api_mode", "")).strip(),
            session_id_prefix=str(
                runtime_raw.get("session_id_prefix", "a2a-inbound")
            ).strip()
            or "a2a-inbound",
            use_main_toolsets=bool(runtime_raw.get("use_main_toolsets", True)),
            platform_tool_key=str(
                runtime_raw.get("platform_tool_key", "api_server")
            ).strip()
            or "api_server",
            enabled_toolsets=[
                str(item).strip()
                for item in (runtime_raw.get("enabled_toolsets", []) or [])
                if str(item).strip()
            ],
            disabled_toolsets=[
                str(item).strip()
                for item in (runtime_raw.get("disabled_toolsets", []) or [])
                if str(item).strip()
            ],
            skip_memory=bool(runtime_raw.get("skip_memory", False)),
            skip_context_files=bool(runtime_raw.get("skip_context_files", False)),
            max_iterations=int(runtime_raw.get("max_iterations", 90)),
        ),
    )


def _peer_to_dict(peer: PeerConfig) -> dict:
    return {
        "name": peer.name,
        "url": peer.url,
        "token_env": peer.token_env,
        "capabilities": list(peer.capabilities),
    }


def save_config(config: PluginConfig, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "enabled": bool(config.enabled),
        "peers": [_peer_to_dict(peer) for peer in config.peers],
        "server": {
            "enabled": bool(config.server.enabled),
            "host": config.server.host,
            "port": int(config.server.port),
            "token_env": config.server.token_env,
            "public_host": config.server.public_host,
            "public_base_url": config.server.public_base_url,
        },
        "runtime": {
            "provider": config.runtime.provider,
            "model": config.runtime.model,
            "api_key_env": config.runtime.api_key_env,
            "base_url": config.runtime.base_url,
            "api_mode": config.runtime.api_mode,
            "session_id_prefix": config.runtime.session_id_prefix,
            "use_main_toolsets": bool(config.runtime.use_main_toolsets),
            "platform_tool_key": config.runtime.platform_tool_key,
            "enabled_toolsets": list(config.runtime.enabled_toolsets),
            "disabled_toolsets": list(config.runtime.disabled_toolsets),
            "skip_memory": bool(config.runtime.skip_memory),
            "skip_context_files": bool(config.runtime.skip_context_files),
            "max_iterations": int(config.runtime.max_iterations),
        },
    }
    path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=False),
        encoding="utf-8",
    )
