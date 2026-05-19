"""Utility helpers for the A2A plugin rewrite."""

from __future__ import annotations

import logging
import os
import socket
from urllib.parse import urljoin
from pathlib import Path


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"a2a-plugin.{name}")


def get_hermes_home_path() -> Path:
    hermes_home = os.environ.get("HERMES_HOME")
    if hermes_home:
        return Path(hermes_home).expanduser()
    return Path.home() / ".hermes"


def plugin_home() -> Path:
    return get_hermes_home_path() / "plugins" / "a2a"


def check_port_in_use(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def getenv_str(name: str, default: str = "") -> str:
    value = os.environ.get(name, default)
    return value.strip() if isinstance(value, str) else default


def normalize_base_url(value: str) -> str:
    return str(value or "").strip().rstrip("/")


def agent_card_url(base_url: str) -> str:
    base = normalize_base_url(base_url)
    return urljoin(f"{base}/", ".well-known/agent-card.json")


def rpc_url(base_url: str) -> str:
    base = normalize_base_url(base_url)
    if base.endswith("/a2a/jsonrpc"):
        return base
    return urljoin(f"{base}/", "a2a/jsonrpc")
