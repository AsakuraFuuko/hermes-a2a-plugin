"""Tests for the A2A bootstrap platform adapter."""

from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))


def test_check_requirements_needs_enabled_server_config(monkeypatch):
    from a2a import adapter

    plugin_cfg = SimpleNamespace(
        enabled=True,
        server=SimpleNamespace(enabled=True),
    )

    monkeypatch.setattr("a2a.adapter._config_path", lambda: Path("/tmp/a2a-config.yaml"))
    monkeypatch.setattr(Path, "exists", lambda self: True)
    monkeypatch.setattr("a2a.adapter._load_plugin_config", lambda: plugin_cfg)

    assert adapter.check_a2a_gateway_requirements() is True


def test_env_enablement_returns_seed_only_when_requirements_pass(monkeypatch):
    from a2a import adapter

    monkeypatch.setattr("a2a.adapter.check_a2a_gateway_requirements", lambda: True)
    assert adapter.a2a_gateway_env_enablement() == {"bootstrap_only": True}

    monkeypatch.setattr("a2a.adapter.check_a2a_gateway_requirements", lambda: False)
    assert adapter.a2a_gateway_env_enablement() is None


@pytest.mark.asyncio
async def test_disconnect_clears_running_flag():
    from a2a.adapter import A2AGatewayAdapter

    adapter = A2AGatewayAdapter(SimpleNamespace(extra={}))
    adapter._running = True

    await adapter.disconnect()

    assert adapter.is_connected is False


@pytest.mark.asyncio
async def test_platform_connect_starts_server_when_needed(monkeypatch):
    from a2a.adapter import A2AGatewayAdapter

    cfg = SimpleNamespace(extra={})
    adapter = A2AGatewayAdapter(cfg)
    plugin_cfg = SimpleNamespace(
        enabled=True,
        server=SimpleNamespace(enabled=True),
    )

    monkeypatch.setattr("a2a.adapter._load_plugin_config", lambda: plugin_cfg)
    monkeypatch.setattr("a2a.adapter.check_managed_server", lambda: {"active": False})
    monkeypatch.setattr(
        "a2a.adapter.start_managed_server",
        lambda: {"success": True, "pid": 12345},
    )

    ok = await adapter.connect()

    assert ok is True
    assert adapter.is_connected is True


@pytest.mark.asyncio
async def test_platform_connect_noops_when_server_disabled(monkeypatch):
    from a2a.adapter import A2AGatewayAdapter

    cfg = SimpleNamespace(extra={})
    adapter = A2AGatewayAdapter(cfg)
    plugin_cfg = SimpleNamespace(
        enabled=True,
        server=SimpleNamespace(enabled=False),
    )

    monkeypatch.setattr("a2a.adapter._load_plugin_config", lambda: plugin_cfg)

    ok = await adapter.connect()

    assert ok is False
    assert adapter.is_connected is False
