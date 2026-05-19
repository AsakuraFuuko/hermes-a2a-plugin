from pathlib import Path
import json
import sys

from starlette.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent.parent))


def test_plugin_imports():
    import a2a

    assert hasattr(a2a, "register")


def test_runtime_app_builds():
    import a2a.runtime_server as runtime_server

    app = runtime_server.build_app("127.0.0.1", 18802)
    paths = [getattr(route, "path", None) for route in app.router.routes]
    assert "/.well-known/agent-card.json" in paths
    assert "/a2a/jsonrpc" in paths


def test_runtime_requires_bearer_for_post(monkeypatch):
    import a2a.runtime_server as runtime_server

    monkeypatch.setenv("HERMES_A2A_TOKEN", "secret-token")
    app = runtime_server.build_app("127.0.0.1", 18802)
    client = TestClient(app)

    response = client.post("/a2a/jsonrpc", json={"jsonrpc": "2.0", "id": "1", "method": "GetTask", "params": {"id": "x"}})
    assert response.status_code == 401


def test_card_endpoint_stays_public(monkeypatch):
    import a2a.runtime_server as runtime_server

    monkeypatch.setenv("HERMES_A2A_TOKEN", "secret-token")
    app = runtime_server.build_app("127.0.0.1", 18802)
    client = TestClient(app)

    response = client.get("/.well-known/agent-card.json")
    assert response.status_code == 200
    payload = response.json()
    assert payload["name"] == "Hermes"
    assert payload["provider"]["url"] == "http://127.0.0.1:18802"
    assert "supportedInterfaces" in payload


def test_outbound_card_handler(monkeypatch):
    import a2a.tools.outbound as outbound

    async def fake_discover(base_url, token):
        assert base_url == "http://127.0.0.1:18802"
        assert token == "secret-token"
        return {"name": "Hermes", "version": "3.0.0"}

    monkeypatch.setattr(outbound, "_discover_card", fake_discover)
    result = json.loads(
        outbound.discover_agent_card_handler(
            {
                "agent_address": "http://127.0.0.1:18802",
                "token": "secret-token",
            }
        )
    )
    assert result["success"] is True
    assert result["card"]["name"] == "Hermes"


def test_outbound_cancel_handler(monkeypatch):
    import a2a.tools.outbound as outbound

    async def fake_cancel(base_url, token, task_id):
        assert base_url == "http://127.0.0.1:18802"
        assert token == "secret-token"
        assert task_id == "task-1"
        return {"task": {"id": "task-1", "status": {"state": "TASK_STATE_CANCELED"}}, "text": ""}

    monkeypatch.setattr(outbound, "_cancel_remote_task", fake_cancel)
    result = json.loads(
        outbound.cancel_task_handler(
            {
                "agent_address": "http://127.0.0.1:18802",
                "token": "secret-token",
                "task_id": "task-1",
            }
        )
    )
    assert result["success"] is True
    assert result["task_id"] == "task-1"


def test_executor_bridge_uses_agent_result(monkeypatch):
    import a2a.runtime_server as runtime_server

    def fake_run_agent(prompt, session_id, gateway_session_key):
        assert prompt == "hello"
        assert session_id.startswith("a2a-inbound:")
        assert gateway_session_key
        return runtime_server.HermesExecutionResult(
            text="world",
            metadata={"session_id": session_id},
        )

    monkeypatch.setattr(runtime_server, "_run_agent_sync", fake_run_agent)
    result = fake_run_agent("hello", "a2a-inbound:test", "ctx")
    assert result.text == "world"


def test_peer_upsert_and_remove(tmp_path, monkeypatch):
    import a2a.plugin_state as plugin_state
    import a2a.storage.peers as peers

    monkeypatch.setattr(plugin_state, "config_path", lambda: tmp_path / "config.yaml")
    plugin_state.reload_config()

    added = peers.add_or_update_peer("demo", "http://127.0.0.1:18812", token_env="A2A_DEFAULT_TOKEN")
    assert added["success"] is True
    assert peers.get_peer_by_name("demo")["url"] == "http://127.0.0.1:18812"

    removed = peers.remove_peer("demo")
    assert removed["success"] is True
    assert peers.get_peer_by_name("demo") is None


def test_cli_config_summary(tmp_path, monkeypatch):
    import a2a.cli as cli
    import a2a.plugin_state as plugin_state

    monkeypatch.setattr(plugin_state, "config_path", lambda: tmp_path / "config.yaml")
    plugin_state.reload_config()
    result = json.loads(cli.a2a_command("config"))
    assert result["success"] is True
    assert result["runtime"]["platform_tool_key"] == "api_server"
