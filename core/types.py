"""Core types for the rewritten A2A plugin."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PeerConfig:
    name: str
    url: str
    token_env: str = ""
    capabilities: list[str] = field(default_factory=list)


@dataclass
class ServerConfig:
    enabled: bool = True
    host: str = "0.0.0.0"
    port: int = 18802
    token_env: str = "HERMES_A2A_TOKEN"
    public_host: str = "127.0.0.1"
    public_base_url: str = ""


@dataclass
class RuntimeConfig:
    provider: str = ""
    model: str = ""
    api_key_env: str = ""
    base_url: str = ""
    api_mode: str = ""
    session_id_prefix: str = "a2a-inbound"
    use_main_toolsets: bool = True
    platform_tool_key: str = "api_server"
    enabled_toolsets: list[str] = field(default_factory=list)
    disabled_toolsets: list[str] = field(default_factory=list)
    skip_memory: bool = False
    skip_context_files: bool = False
    max_iterations: int = 90


@dataclass
class PluginConfig:
    enabled: bool = True
    peers: list[PeerConfig] = field(default_factory=list)
    server: ServerConfig = field(default_factory=ServerConfig)
    runtime: RuntimeConfig = field(default_factory=RuntimeConfig)
