"""Helpers for normalizing A2A Agent Cards across protocol versions."""

from __future__ import annotations

from typing import Any


def detect_protocol_version(card: dict[str, Any]) -> str:
    """Return the declared A2A protocol version from an Agent Card."""
    if not isinstance(card, dict):
        return ""

    direct = str(card.get("protocolVersion") or "").strip()
    if direct:
        return direct

    for iface in card.get("additionalInterfaces") or []:
        if not isinstance(iface, dict):
            continue
        version = str(iface.get("protocolVersion") or "").strip()
        if version:
            return version

    for iface in card.get("supportedInterfaces") or []:
        if not isinstance(iface, dict):
            continue
        version = str(iface.get("protocolVersion") or "").strip()
        if version:
            return version

    return ""


def extract_primary_endpoint(card: dict[str, Any]) -> str:
    """Return the primary callable endpoint advertised by an Agent Card."""
    if not isinstance(card, dict):
        return ""

    direct = str(card.get("url") or "").strip()
    if direct:
        return direct

    for iface in card.get("additionalInterfaces") or []:
        if not isinstance(iface, dict):
            continue
        url = str(iface.get("url") or "").strip()
        if url:
            return url

    for iface in card.get("supportedInterfaces") or []:
        if not isinstance(iface, dict):
            continue
        url = str(iface.get("url") or "").strip()
        if url:
            return url

    return ""


def normalize_agent_card(card: dict[str, Any]) -> dict[str, Any]:
    """Normalize a raw Agent Card into a version-agnostic summary."""
    if not isinstance(card, dict):
        return {
            "protocol_version": "",
            "name": "",
            "description": "",
            "version": "",
            "url": "",
            "streaming": False,
            "push_notifications": False,
            "skills": [],
            "interfaces": [],
            "raw": card,
        }

    capabilities = card.get("capabilities") or {}
    interfaces: list[dict[str, str]] = []

    primary_url = str(card.get("url") or "").strip()
    if primary_url:
        interfaces.append(
            {
                "url": primary_url,
                "transport": "JSONRPC",
                "protocol_version": str(card.get("protocolVersion") or "").strip(),
            }
        )

    for collection_name in ("additionalInterfaces", "supportedInterfaces"):
        for iface in card.get(collection_name) or []:
            if not isinstance(iface, dict):
                continue
            url = str(iface.get("url") or "").strip()
            if not url:
                continue
            candidate = {
                "url": url,
                "transport": str(iface.get("transport") or "").strip(),
                "protocol_version": str(iface.get("protocolVersion") or "").strip(),
            }
            if candidate not in interfaces:
                interfaces.append(candidate)

    return {
        "protocol_version": detect_protocol_version(card),
        "name": str(card.get("name") or "").strip(),
        "description": str(card.get("description") or "").strip(),
        "version": str(card.get("version") or "").strip(),
        "url": extract_primary_endpoint(card),
        "streaming": bool(capabilities.get("streaming")),
        "push_notifications": bool(capabilities.get("pushNotifications")),
        "skills": card.get("skills") or [],
        "interfaces": interfaces,
        "raw": card,
    }
