"""Shared plugin state."""

from __future__ import annotations

from pathlib import Path

from .core.config import load_config, save_config
from .core.types import PeerConfig, PluginConfig
from .core.utils import plugin_home

_config_cache: PluginConfig | None = None


def config_path() -> Path:
    return plugin_home() / "config.yaml"


def get_config() -> PluginConfig:
    global _config_cache
    if _config_cache is None:
        _config_cache = load_config(config_path())
    return _config_cache


def reload_config() -> PluginConfig:
    global _config_cache
    _config_cache = load_config(config_path())
    return _config_cache


def save_current_config(config: PluginConfig) -> PluginConfig:
    global _config_cache
    save_config(config, config_path())
    _config_cache = config
    return _config_cache


def upsert_peer(peer: PeerConfig) -> PluginConfig:
    config = get_config()
    peers = [item for item in config.peers if item.name.strip().lower() != peer.name.strip().lower()]
    peers.append(peer)
    config.peers = sorted(peers, key=lambda item: item.name.lower())
    return save_current_config(config)


def delete_peer(name: str) -> tuple[PluginConfig, bool]:
    config = get_config()
    original_len = len(config.peers)
    config.peers = [
        peer for peer in config.peers if peer.name.strip().lower() != name.strip().lower()
    ]
    changed = len(config.peers) != original_len
    return save_current_config(config), changed
