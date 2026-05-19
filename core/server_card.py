"""Agent Card spec builder for the Hermes A2A server."""

from __future__ import annotations

import os
from typing import Any


def _default_skills() -> list[dict[str, Any]]:
    return [
        {
            "id": "general-assistant",
            "name": "General Assistant",
            "description": "General-purpose Q&A, research, writing, and analysis",
            "tags": [],
        },
        {
            "id": "coding",
            "name": "Coding",
            "description": "Code review, debugging, refactoring, and implementation",
            "tags": [],
        },
        {
            "id": "file-operations",
            "name": "File Operations",
            "description": "Read, write, search, and edit files on the filesystem",
            "tags": [],
        },
        {
            "id": "web-search",
            "name": "Web Search",
            "description": "Search the web and extract content from URLs",
            "tags": [],
        },
        {
            "id": "terminal",
            "name": "Terminal",
            "description": "Execute shell commands and manage processes",
            "tags": [],
        },
    ]


def build_agent_card_spec(port: int, host: str) -> dict[str, Any]:
    """Build a plain-data Agent Card spec with env var overrides."""
    agent_name = os.environ.get("HERMES_A2A_AGENT_NAME", "Hermes")
    agent_skills_env = os.environ.get("HERMES_A2A_AGENT_SKILLS", "")
    protocol_version = (
        os.environ.get("HERMES_A2A_PROTOCOL_VERSION", "1.0.0").strip() or "1.0.0"
    )

    default_skills = _default_skills()
    if agent_skills_env:
        skill_ids = {s.strip() for s in agent_skills_env.split(",") if s.strip()}
        skills = [skill for skill in default_skills if skill["id"] in skill_ids] or default_skills
    else:
        skills = default_skills

    base_url = f"http://{host}:{port}"
    jsonrpc_url = f"{base_url}/a2a/jsonrpc"
    v1_protocol_version = protocol_version
    legacy_protocol_version = "0.3.0"
    supported_interfaces = [
        {
            "url": jsonrpc_url,
            "protocol_binding": "JSONRPC",
            "protocol_version": v1_protocol_version,
        }
    ]
    legacy_supported_interface = {
        "url": jsonrpc_url,
        "protocol_binding": "JSONRPC",
        "protocol_version": legacy_protocol_version,
    }
    if legacy_protocol_version != v1_protocol_version:
        supported_interfaces.append(legacy_supported_interface)

    supported_interfaces_legacy = [
        {
            "url": iface["url"],
            "transport": iface["protocol_binding"],
            "protocolVersion": iface["protocol_version"],
        }
        for iface in supported_interfaces
    ]

    additional_interfaces = [
        iface for iface in supported_interfaces_legacy if iface["protocolVersion"] == legacy_protocol_version
    ]

    return {
        "name": agent_name,
        "description": (
            "Hermes Agent — a general-purpose AI assistant powered by Claude. "
            "Supports tools, file operations, web search, terminal commands, and more. "
            "Connect via A2A for bidirectional agent-to-agent communication."
        ),
        "version": "1.0",
        "protocolVersion": protocol_version,
        "supportsAuthenticatedExtendedCard": True,
        "preferredTransport": "JSONRPC",
        "protocol_version": protocol_version,
        "url": jsonrpc_url,
        "additionalInterfaces": additional_interfaces,
        "supported_interfaces": supported_interfaces,
        "supportedInterfaces": supported_interfaces_legacy,
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain"],
        "provider": {
            "organization": "hermes-agent",
            "url": base_url,
        },
        "skills": skills,
        "capabilities": {
            "streaming": True,
            "pushNotifications": False,
            "stateTransitionHistory": True,
            "push_notifications": False,
            "extended_agent_card": True,
        },
    }


def build_agent_card(port: int, host: str) -> dict[str, Any]:
    """Backward-compatible wrapper returning the Agent Card spec."""
    return build_agent_card_spec(port, host)
