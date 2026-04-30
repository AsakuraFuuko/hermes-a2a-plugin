#!/usr/bin/env python3
"""A2A Peer Configuration Management.

Manages A2A peer configurations from plugins/a2a/config.yaml.

Configuration format:
```yaml
peers:
  - name: example-agent
    url: http://127.0.0.1:18800
    token_env: A2A_DEFAULT_TOKEN
    capabilities: [memory-core, multi-agent-routing]
```
"""

from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.utils import (
    get_logger,
    get_hermes_home_path,
    load_yaml_file,
    save_yaml_file,
    get_token_from_env,
)

# Module logger
logger = get_logger("storage.peers")

# Constants
CONFIG_FILE = "plugins/a2a/config.yaml"


def get_config_path() -> Path:
    """Get path to config file."""
    return get_hermes_home_path() / CONFIG_FILE


def load_peers_config() -> Dict[str, Any]:
    """Load peers configuration from config.yaml.

    Returns:
        Config dict with 'peers' key
    """
    config_path = get_config_path()

    if not config_path.exists():
        logger.warning(f"Config not found: {config_path}")
        return {"peers": []}

    raw = load_yaml_file(config_path)

    if not raw:
        return {"peers": []}

    return {"peers": raw.get("peers", [])}


def save_peers_config(config: Dict[str, Any]) -> None:
    """Save peers configuration to config.yaml."""
    config_path = get_config_path()

    raw = {}
    if config_path.exists():
        raw = load_yaml_file(config_path)

    raw["peers"] = config.get("peers", [])

    save_yaml_file(config_path, raw)
    logger.info("Updated peers in config.yaml")


def get_peer_by_name(name: str) -> Optional[Dict[str, Any]]:
    """Get peer by name (case-insensitive).

    Args:
        name: Peer name

    Returns:
        Peer config or None
    """
    config = load_peers_config()
    name_lower = name.lower()

    for peer in config.get("peers", []):
        if peer.get("name", "").lower() == name_lower:
            return peer

    return None


def add_peer(peer: Dict[str, Any]) -> bool:
    """Add a new peer.

    Args:
        peer: Peer config dict

    Returns:
        True if added, False if duplicate
    """
    config = load_peers_config()
    name = peer.get("name", "").lower()

    # Check for duplicate
    if any(p.get("name", "").lower() == name for p in config.get("peers", [])):
        logger.warning(f"Peer '{name}' already exists")
        return False

    config["peers"].append(peer)
    save_peers_config(config)
    logger.info(f"Added peer: {peer.get('name')}")
    return True


def remove_peer(name: str) -> bool:
    """Remove peer by name.

    Args:
        name: Peer name to remove

    Returns:
        True if removed, False if not found
    """
    config = load_peers_config()
    name_lower = name.lower()
    peers = config.get("peers", [])
    original_len = len(peers)

    config["peers"] = [p for p in peers if p.get("name", "").lower() != name_lower]

    if len(config["peers"]) < original_len:
        save_peers_config(config)
        logger.info(f"Removed peer: {name}")
        return True

    logger.warning(f"Peer '{name}' not found")
    return False


def list_peers() -> List[Dict[str, Any]]:
    """List all configured peers.

    Returns:
        List of peer configs
    """
    config = load_peers_config()
    return config.get("peers", [])


def get_peer_token(peer: Dict[str, Any]) -> str:
    """Get token for peer from environment.

    Args:
        peer: Peer config

    Returns:
        Token value or empty string
    """
    token_env = peer.get("token_env")
    if token_env:
        return get_token_from_env(token_env)

    # Fallback: direct token (not recommended)
    return peer.get("token", "")


def create_default_config() -> None:
    """Create default peers configuration."""
    config_path = get_config_path()
    config_path.parent.mkdir(parents=True, exist_ok=True)

    config = {
        "peers": [
            {
                "name": "example-agent",
                "url": "http://127.0.0.1:18800",
                "token_env": "A2A_DEFAULT_TOKEN",
                "capabilities": ["memory-core", "multi-agent-routing"],
            },
        ],
    }
    save_yaml_file(config_path, config)
    logger.info("Created default peers config")
