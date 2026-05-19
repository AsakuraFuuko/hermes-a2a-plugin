"""Integration tests for A2A plugin."""

import pytest
from pathlib import Path
import sys
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.tools import a2a_tools


class TestA2ATools:
    """A2A 工具集成测试."""

    def test_schema_exists(self):
        """测试 Schema 存在."""
        assert hasattr(a2a_tools, "call_a2a_agent_schema")
        assert hasattr(a2a_tools, "discover_agent_card_schema")

    def test_call_a2a_agent_schema_structure(self):
        """测试 call_a2a_agent Schema 结构."""
        schema = a2a_tools.call_a2a_agent_schema
        assert schema["name"] == "call_a2a_agent"
        assert "parameters" in schema
        assert "peer_name" in schema["parameters"]["properties"]
        assert "task_query" in schema["parameters"]["properties"]

    @pytest.mark.skip(reason="需要实际运行的 A2A Server")
    def test_call_example_agent_ping(self):
        """测试调用 ExampleAgent ping."""
        result = a2a_tools.call_a2a_agent_handler(
            {"peer_name": "example-agent", "task_query": "ping"}
        )
        data = json.loads(result)
        assert data["success"] is True

    @pytest.mark.skip(reason="需要实际运行的 A2A Server")
    def test_call_hermes_ping(self):
        """测试调用 Hermes ping."""
        result = a2a_tools.call_a2a_agent_handler(
            {"peer_name": "hermes", "task_query": "ping"}
        )
        data = json.loads(result)
        assert data["success"] is True


class TestPluginLoading:
    """插件加载集成测试."""

    def test_plugin_import(self):
        """测试插件导入."""
        import a2a

        assert hasattr(a2a, "get_config")
        assert hasattr(a2a, "reload_config")
        assert hasattr(a2a, "ensure_server_running")
        assert hasattr(a2a, "register")

    def test_config_loading(self):
        """测试配置加载."""
        import a2a

        config = a2a.get_config()
        assert config is not None
        assert hasattr(config, "peers")
        assert hasattr(config, "server")

    def test_storage_imports(self):
        """测试 storage 模块导入."""
        from a2a.storage import peers, server

        assert hasattr(peers, "get_peer_by_name")
        assert hasattr(server, "start_managed_server")

    def test_core_imports(self):
        """测试 core 模块导入."""
        from a2a.core import types, utils, config

        assert hasattr(types, "PeerConfig")
        assert hasattr(utils, "get_logger")
        assert hasattr(config, "load_config")


class TestSlashCommands:
    """Slash 命令集成测试."""

    def test_config_command(self):
        """测试 /a2a config 命令."""
        import a2a

        result = a2a._a2a_slash_command("config")
        assert "A2A Configuration" in result
        assert "Hermes home" in result

    def test_list_peers_command(self):
        """测试 /a2a list-peers 命令."""
        import a2a

        result = a2a._a2a_slash_command("list-peers")
        assert "Configured A2A Peers" in result
        assert "URL:" in result or "No peers configured." in result

    def test_help_command(self):
        """测试 /a2a help 命令."""
        import a2a

        result = a2a._a2a_slash_command("help")
        assert "Usage" in result
        assert "peers" in result
        assert "server" in result

    def test_server_status_command(self):
        """测试 /a2a server status 命令."""
        import a2a

        result = a2a._a2a_slash_command("server status")
        assert "A2A Server" in result or "port" in result.lower()

    def test_cli_peers_aliases_delegate_to_peer_list(self, capsys):
        import a2a

        for subcmd in ("peers", "list-peers"):
            args = SimpleNamespace(a2a_subcommand=subcmd)
            assert a2a._a2a_cli_handler(args) == 0
            assert "Configured A2A Peers" in capsys.readouterr().out

    def test_cli_peer_mutation_commands_delegate_to_slash_handler(self, monkeypatch, capsys):
        import a2a

        calls = []
        monkeypatch.setattr(a2a, "_a2a_slash_command", lambda raw: calls.append(raw) or "ok")

        add_args = SimpleNamespace(
            a2a_subcommand="add-peer",
            name="demo",
            url="http://127.0.0.1:18888",
            token_env="DEMO_TOKEN",
        )
        remove_args = SimpleNamespace(a2a_subcommand="remove-peer", name="demo")

        assert a2a._a2a_cli_handler(add_args) == 0
        assert capsys.readouterr().out.strip() == "ok"
        assert a2a._a2a_cli_handler(remove_args) == 0
        assert capsys.readouterr().out.strip() == "ok"
        assert calls == [
            "add-peer demo http://127.0.0.1:18888 DEMO_TOKEN",
            "remove-peer demo",
        ]


class TestPlatformRegistration:
    """平台注册与 bootstrap 行为测试."""

    def test_register_wires_platform_tools_and_commands(self, monkeypatch):
        import a2a

        ctx = SimpleNamespace(
            register_platform=MagicMock(),
            register_tool=MagicMock(),
            register_command=MagicMock(),
            register_skill=MagicMock(),
            register_cli_command=MagicMock(),
        )
        monkeypatch.setattr(a2a.Path, "iterdir", lambda _self: [])
        monkeypatch.setattr(a2a.Path, "exists", lambda _self: False)

        a2a.register(ctx)

        ctx.register_platform.assert_called_once()
        assert ctx.register_tool.call_count == 4
        ctx.register_command.assert_called_once()
        ctx.register_cli_command.assert_called_once()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
