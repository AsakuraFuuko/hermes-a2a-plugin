"""Peer helpers for the A2A plugin rewrite."""

from __future__ import annotations

import os

from ..core.types import PeerConfig
from ..plugin_state import delete_peer, get_config, upsert_peer


def list_peers() -> list[dict]:
    config = get_config()
    return [
        {
            "name": peer.name,
            "url": peer.url,
            "token_env": peer.token_env,
            "capabilities": list(peer.capabilities),
        }
        for peer in config.peers
    ]


def get_peer_by_name(name: str) -> dict | None:
    wanted = str(name or "").strip().lower()
    for peer in list_peers():
        if peer["name"].strip().lower() == wanted:
            return peer
    return None


def get_peer_token(peer: dict) -> str:
    token_env = str(peer.get("token_env", "")).strip()
    if not token_env:
        return ""
    return os.environ.get(token_env, "").strip()


def add_or_update_peer(
    name: str,
    url: str,
    token_env: str = "",
    capabilities: list[str] | None = None,
) -> dict:
    peer = PeerConfig(
        name=str(name).strip(),
        url=str(url).strip(),
        token_env=str(token_env).strip(),
        capabilities=[str(item).strip() for item in (capabilities or []) if str(item).strip()],
    )
    config = upsert_peer(peer)
    return {
        "success": True,
        "peer": {
            "name": peer.name,
            "url": peer.url,
            "token_env": peer.token_env,
            "capabilities": list(peer.capabilities),
        },
        "peer_count": len(config.peers),
    }


def remove_peer(name: str) -> dict:
    _config, changed = delete_peer(name)
    if not changed:
        return {"success": False, "error": f"peer '{name}' not found"}
    return {"success": True, "removed": name}
