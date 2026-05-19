"""Managed runtime process helpers for the rewritten A2A plugin."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from ..core.utils import check_port_in_use, plugin_home
from ..plugin_state import get_config


def _agent_repo_root() -> Path:
    return Path(__file__).resolve().parents[3] / "hermes-agent"


def pid_file() -> Path:
    return plugin_home() / "a2a_runtime.pid"


def check_runtime() -> dict:
    if not pid_file().exists():
        return {"active": False, "status": "not_running"}
    try:
        pid = int(pid_file().read_text().strip())
        os.kill(pid, 0)
        return {"active": True, "status": "running", "pid": pid}
    except Exception:
        pid_file().unlink(missing_ok=True)
        return {"active": False, "status": "stale_pid"}


def start_runtime() -> dict:
    config = get_config()
    if check_runtime().get("active"):
        return {"success": True, "status": "already_running", "pid": check_runtime().get("pid")}
    probe_host = config.server.host
    if probe_host in {"0.0.0.0", "::", ""}:
        probe_host = "127.0.0.1"
    if check_port_in_use(probe_host, config.server.port):
        return {"success": False, "error": f"port {config.server.port} already in use"}
    log_file = plugin_home() / "logs" / "a2a_runtime.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    search_paths = [str(plugin_home().parent)]
    repo_root = _agent_repo_root()
    if repo_root.exists():
        search_paths.append(str(repo_root))
    current_pythonpath = env.get("PYTHONPATH", "").strip()
    if current_pythonpath:
        search_paths.append(current_pythonpath)
    env["PYTHONPATH"] = ":".join(search_paths)
    with log_file.open("a") as handle:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "a2a.runtime_server",
                "--host",
                config.server.host,
                "--port",
                str(config.server.port),
            ],
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            env=env,
        )
    pid_file().write_text(str(process.pid))
    time.sleep(1.5)
    active = check_runtime()
    if not active.get("active"):
        return {"success": False, "error": "runtime failed to stay running"}
    return {"success": True, "pid": process.pid}


def stop_runtime() -> dict:
    status = check_runtime()
    if not status.get("active"):
        return {"success": False, "error": "runtime not running"}
    pid = int(status["pid"])
    os.kill(pid, signal.SIGTERM)
    pid_file().unlink(missing_ok=True)
    return {"success": True, "pid": pid}


def restart_runtime() -> dict:
    status = check_runtime()
    if status.get("active"):
        stop_runtime()
        time.sleep(0.5)
    return start_runtime()
