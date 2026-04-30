#!/usr/bin/env python3
"""A2A Plugin Core Utilities — Common helper functions.

Provides:
  - YAML loading/saving with fallback
  - Configuration management
  - Logging setup
  - Common error handling
"""

import logging
import os
from pathlib import Path
from typing import Any, Dict, TypeVar

try:
    import yaml

    HAS_YAML = True
except ImportError:
    HAS_YAML = False
    yaml = None  # type: ignore

from hermes_constants import get_hermes_home

# Module logger
logger = logging.getLogger("a2a-plugin.core")

# Type variables
T = TypeVar("T")

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


def get_logger(name: str) -> logging.Logger:
    """Get a logger with the A2A plugin prefix.

    Args:
        name: Module name (e.g., 'server', 'tools')

    Returns:
        Configured logger instance
    """
    logger_name = f"a2a-plugin.{name}"
    logger = logging.getLogger(logger_name)

    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s [%(levelname)s] a2a: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)

    return logger


# ---------------------------------------------------------------------------
# YAML Utilities
# ---------------------------------------------------------------------------


def load_yaml_file(path: Path) -> Dict[str, Any]:
    """Load a YAML file with fallback to manual parsing.

    Args:
        path: Path to YAML file

    Returns:
        Parsed YAML content as dict, or empty dict on error
    """
    if not path.exists():
        return {}

    if HAS_YAML:
        try:
            with open(path) as f:
                content = yaml.safe_load(f)
                return content if content else {}
        except (yaml.YAMLError, IOError):
            # Fallback to manual parsing
            pass

    # Manual YAML parsing (simple key: value format)
    result = {}
    current_list_key = None
    current_list = []

    with open(path) as f:
        for line in f:
            line = line.rstrip()

            # Skip comments and empty lines
            if not line or line.startswith("#"):
                continue

            # List item
            if line.startswith("  - "):
                if current_list_key:
                    item = line.strip()[2:].strip()  # Remove "- "
                    if ":" in item:
                        # Dict item in list
                        key, val = item.split(":", 1)
                        current_list.append({key.strip(): val.strip()})
                    else:
                        current_list.append(item)
                continue

            # Nested list item (capabilities)
            if line.startswith("    - "):
                if current_list_key and current_list:
                    item = line.strip()[2:].strip()
                    if isinstance(current_list[-1], dict):
                        # Add to capabilities list in last dict
                        last_dict = current_list[-1]
                        if "capabilities" in last_dict:
                            last_dict["capabilities"].append(item)
                        else:
                            last_dict["capabilities"] = [item]
                    else:
                        current_list.append(item)
                continue

            # Key-value pair
            if ":" in line:
                # Save previous list if any
                if current_list_key and current_list:
                    result[current_list_key] = current_list
                    current_list = []
                    current_list_key = None

                key, val = line.split(":", 1)
                key = key.strip()
                val = val.strip()

                # Check if it's a list start
                if val == "" or val.startswith("-"):
                    current_list_key = key
                    if val.startswith("-"):
                        current_list = [val[1:].strip()]
                else:
                    # Simple value
                    if val.startswith("[") and val.endswith("]"):
                        # Inline list
                        val = [v.strip() for v in val[1:-1].split(",")]
                    result[key] = val

    # Save last list if any
    if current_list_key and current_list:
        result[current_list_key] = current_list

    return result


def save_yaml_file(path: Path, data: Dict[str, Any]) -> None:
    """Save a dict to YAML file.

    Args:
        path: Path to YAML file
        data: Data to save
    """
    path.parent.mkdir(parents=True, exist_ok=True)

    if HAS_YAML:
        with open(path, "w") as f:
            yaml.safe_dump(data, f, default_flow_style=False, sort_keys=False)
        return

    # Manual YAML writing
    lines = []
    for key, val in data.items():
        if isinstance(val, list):
            lines.append(f"{key}:")
            for item in val:
                if isinstance(item, dict):
                    first = True
                    for k, v in item.items():
                        if isinstance(v, list):
                            lines.append(f"  - {k}:")
                            for subitem in v:
                                lines.append(f"      - {subitem}")
                        elif first:
                            lines.append(f"  - {k}: {v}")
                            first = False
                        else:
                            lines.append(f"    {k}: {v}")
                else:
                    lines.append(f"  - {item}")
        else:
            lines.append(f"{key}: {val}")

    path.write_text("\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# Configuration Helpers
# ---------------------------------------------------------------------------


def get_hermes_home_path() -> Path:
    """Get HERMES_HOME path with fallback.

    Returns:
        Path to HERMES_HOME directory
    """
    try:
        return get_hermes_home()
    except Exception:
        return Path(os.environ.get("HERMES_HOME", str(Path.home() / ".hermes")))


# ---------------------------------------------------------------------------
# Error Handling
# ---------------------------------------------------------------------------


def check_port_in_use(host: str, port: int) -> bool:
    """Check if a TCP port is already in use.

    Args:
        host: Host to check
        port: Port number

    Returns:
        True if port is in use, False otherwise
    """
    import socket

    try:
        sock = socket.create_connection((host, port), timeout=1)
        sock.close()
        return True
    except (socket.error, OSError, ConnectionRefusedError):
        return False


# ---------------------------------------------------------------------------
# Token Management
# ---------------------------------------------------------------------------


def get_token_from_env(token_env: str) -> str:
    """Get token value from environment variable.

    Args:
        token_env: Environment variable name

    Returns:
        Token value or empty string
    """
    return os.environ.get(token_env, "")


def mask_token(token: str, visible_chars: int = 4) -> str:
    """Mask a token for safe display.

    Args:
        token: Token to mask
        visible_chars: Number of characters to show at start and end

    Returns:
        Masked token string
    """
    if not token or len(token) <= visible_chars * 2:
        return "***"

    return f"{token[:visible_chars]}...{token[-visible_chars:]}"
