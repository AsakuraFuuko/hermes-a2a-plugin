"""Tests for managed A2A server launcher behavior."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))


def test_resolve_server_python_prefers_current_runtime(tmp_path, monkeypatch):
    from a2a.storage import server

    current_python = tmp_path / "current-python"
    current_python.write_text("")

    monkeypatch.setattr(server.sys, "executable", str(current_python))
    monkeypatch.delenv("HERMES_A2A_SERVER_PYTHON", raising=False)
    monkeypatch.setattr(
        server,
        "_python_supports_a2a_sdk",
        lambda python_bin: python_bin == str(current_python),
    )

    assert server.resolve_server_python() == str(current_python)


def test_resolve_server_python_honors_env_override(tmp_path, monkeypatch):
    from a2a.storage import server

    hermes_home = tmp_path / ".hermes"
    override_python = hermes_home / "custom-python"
    override_python.parent.mkdir(parents=True, exist_ok=True)
    override_python.write_text("")
    current_python = hermes_home / "current-python"
    current_python.write_text("")

    monkeypatch.setattr(server, "get_hermes_home_path", lambda: hermes_home)
    monkeypatch.setattr(server.sys, "executable", str(current_python))
    monkeypatch.setenv("HERMES_A2A_SERVER_PYTHON", str(override_python))
    monkeypatch.setattr(
        server,
        "_python_supports_a2a_sdk",
        lambda python_bin: python_bin == str(override_python),
    )

    assert server.resolve_server_python() == str(override_python)


def test_candidate_server_pythons_only_exposes_override_and_current_runtime(
    tmp_path, monkeypatch
):
    from a2a.storage import server

    hermes_home = tmp_path / ".hermes"
    current_python = hermes_home / "current-python"
    current_python.parent.mkdir(parents=True, exist_ok=True)
    current_python.write_text("")

    monkeypatch.setattr(server, "get_hermes_home_path", lambda: hermes_home)
    monkeypatch.setattr(server.sys, "executable", str(current_python))
    monkeypatch.delenv("HERMES_A2A_SERVER_PYTHON", raising=False)

    assert server._candidate_server_pythons() == [str(current_python)]


def test_start_managed_server_uses_resolved_python(tmp_path, monkeypatch):
    from a2a.storage import server

    hermes_home = tmp_path / ".hermes"
    server_script = hermes_home / "plugins" / "a2a" / "server.py"
    server_script.parent.mkdir(parents=True, exist_ok=True)
    server_script.write_text("# test server script\n")

    monkeypatch.setattr(server, "get_hermes_home_path", lambda: hermes_home)
    monkeypatch.setattr(
        server,
        "load_server_config",
        lambda: {"port": 18802, "host": "0.0.0.0", "timeout": 120},
    )
    monkeypatch.setattr(server, "get_server_token", lambda: "")
    monkeypatch.setattr(server, "resolve_server_python", lambda: "/chosen/python")
    monkeypatch.setattr(server.time, "sleep", lambda _seconds: None)

    calls = {"port_checks": 0}

    def fake_check_port_in_use(_host, _port):
        calls["port_checks"] += 1
        return calls["port_checks"] >= 2

    monkeypatch.setattr(server, "check_port_in_use", fake_check_port_in_use)

    popen_calls = {}

    class FakeProcess:
        pid = 4321

    def fake_popen(cmd, **kwargs):
        popen_calls["cmd"] = cmd
        popen_calls["kwargs"] = kwargs
        return FakeProcess()

    monkeypatch.setattr(server.subprocess, "Popen", fake_popen)

    result = server.start_managed_server()

    assert result["success"] is True
    assert result["pid"] == 4321
    assert popen_calls["cmd"][0] == "/chosen/python"
    assert popen_calls["cmd"][1] == str(server_script)
    assert (hermes_home / server.SERVER_PID_FILE).read_text().strip() == "4321"
