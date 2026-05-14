#!/usr/bin/env python3
"""Peer configuration compatibility helpers.

This module preserves the historical ``a2a.storage.peers`` interface while
delegating the actual config parsing and persistence to ``core.config``.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.config import load_config, save_config
from ..core.types import A2APluginConfig, PeerAuthConfig, PeerConfig
from ..core.utils import get_hermes_home_path, get_token_from_env


def get_config_path() -> Path:
    """Return the canonical plugin config path."""
    return get_hermes_home_path() / "plugins" / "a2a" / "config.yaml"


def _peer_to_dict(peer: PeerConfig) -> Dict[str, Any]:
    data = asdict(peer)
    if not data.get("auth"):
        data.pop("auth", None)
    if not data.get("capabilities"):
        data.pop("capabilities", None)
    if not data.get("token_env"):
        data.pop("token_env", None)
    return data


def _peer_from_dict(raw: Dict[str, Any]) -> PeerConfig:
    auth = raw.get("auth")
    auth_cfg = None
    if isinstance(auth, dict):
        auth_cfg = PeerAuthConfig(
            type=auth.get("type", "bearer"),
            token=auth.get("token", ""),
        )

    return PeerConfig(
        name=raw.get("name", ""),
        url=raw.get("url", ""),
        auth=auth_cfg,
        token_env=raw.get("token_env", "A2A_DEFAULT_TOKEN"),
        capabilities=list(raw.get("capabilities", []) or []),
    )


def load_peers_config() -> Dict[str, List[Dict[str, Any]]]:
    """Load peer configuration from the canonical plugin config file."""
    config_path = get_config_path()
    if not config_path.exists():
        return {"peers": []}

    config = load_config(config_path)
    return {"peers": [_peer_to_dict(peer) for peer in config.peers]}


def save_peers_config(config_data: Dict[str, Any]) -> None:
    """Persist peer configuration into the canonical plugin config file."""
    config_path = get_config_path()
    config = load_config(config_path) if config_path.exists() else A2APluginConfig()
    raw_peers = config_data.get("peers", []) or []
    config.peers = [_peer_from_dict(peer) for peer in raw_peers if isinstance(peer, dict)]
    save_config(config, config_path)


def get_peer_by_name(name: str) -> Optional[Dict[str, Any]]:
    """Look up a peer by name, case-insensitively."""
    target = name.strip().lower()
    for peer in load_peers_config()["peers"]:
        if peer.get("name", "").strip().lower() == target:
            return peer
    return None


def add_peer(peer: Dict[str, Any]) -> bool:
    """Add a peer if the name is not already present."""
    if get_peer_by_name(peer.get("name", "")):
        return False

    config = load_peers_config()
    config["peers"].append(dict(peer))
    save_peers_config(config)
    return True


def remove_peer(name: str) -> bool:
    """Remove a peer by name, case-insensitively."""
    config = load_peers_config()
    target = name.strip().lower()
    kept = [
        peer
        for peer in config["peers"]
        if peer.get("name", "").strip().lower() != target
    ]
    if len(kept) == len(config["peers"]):
        return False

    save_peers_config({"peers": kept})
    return True


def get_peer_token(peer: Dict[str, Any]) -> str:
    """Resolve the configured token for a peer."""
    token_env = str(peer.get("token_env") or "").strip()
    if token_env:
        return get_token_from_env(token_env)
    return str(peer.get("token") or "")
