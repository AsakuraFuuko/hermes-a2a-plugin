#!/usr/bin/env python3
"""A2A Server Manager — Manage A2A server lifecycle.

Provides:
  - start/stop/restart server in managed mode
  - server status checking

Configuration:
  ~/.hermes/plugins/a2a/config.yaml
"""

import os
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict

from ..core.config import load_config
from ..core.utils import (
    get_logger,
    get_hermes_home_path,
    check_port_in_use,
    get_token_from_env,
)

# Module logger
logger = get_logger("storage.server")

# Constants - Note: Server config is now in ~/.hermes/plugins/a2a/config.yaml
# These constants are kept for backward compatibility but not actively used
SERVER_PID_FILE = "a2a_server.pid"
SERVER_LOG_FILE = "logs/a2a_server.log"


def get_pid_file_path() -> Path:
    """Get path to PID file."""
    return get_hermes_home_path() / SERVER_PID_FILE


def _candidate_server_pythons() -> list[str]:
    """Return plausible Python interpreters for the managed A2A server."""
    hermes_home = get_hermes_home_path()
    candidates = [
        os.environ.get("HERMES_A2A_SERVER_PYTHON", "").strip(),
        sys.executable,
        str(hermes_home / "hermes-agent" / ".venv" / "bin" / "python"),
        str(hermes_home / "hermes-agent" / "venv" / "bin" / "python"),
    ]
    resolved: list[str] = []
    for candidate in candidates:
        if not candidate:
            continue
        if candidate in resolved:
            continue
        if Path(candidate).exists():
            resolved.append(candidate)
    return resolved


def _python_supports_a2a_sdk(python_bin: str) -> bool:
    """Check whether an interpreter can import the upstream A2A SDK."""
    try:
        result = subprocess.run(
            [
                python_bin,
                "-c",
                (
                    "import importlib.util, sys; "
                    "sys.exit(0 if importlib.util.find_spec('a2a.server.agent_execution') else 1)"
                ),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
    except Exception:
        return False
    return result.returncode == 0


def resolve_server_python() -> str:
    """Pick a Python interpreter that can launch the managed A2A server."""
    candidates = _candidate_server_pythons()
    for candidate in candidates:
        if _python_supports_a2a_sdk(candidate):
            if candidate != sys.executable:
                logger.info("Using alternate Python for managed A2A server: %s", candidate)
            return candidate

    logger.warning(
        "No Python interpreter with the upstream A2A SDK was detected; "
        "falling back to %s",
        sys.executable,
    )
    return sys.executable


def load_server_config() -> Dict[str, Any]:
    """Load server configuration from main config.yaml.

    Returns:
        Server config dict with defaults
    """
    main_config_path = get_hermes_home_path() / "plugins" / "a2a" / "config.yaml"
    config = load_config(main_config_path)
    return asdict(config.server) if config.server else {
        "enabled": True,
        "port": 18802,
        "host": "0.0.0.0",
        "token_env": "HERMES_A2A_TOKEN",
        "timeout": 120,
    }


def save_server_config(config: Dict[str, Any]) -> None:
    """Save server configuration to main config.yaml.

    Note: This function is deprecated. Use the main plugin config instead.
    """
    logger.warning(
        "save_server_config is deprecated. Update ~/.hermes/plugins/a2a/config.yaml manually."
    )


def create_default_server_config() -> Dict[str, Any]:
    """Create default server configuration.

    Returns:
        Default config dict

    Note: This function is deprecated. Use the main plugin config instead.
    """
    logger.warning(
        "create_default_server_config is deprecated. Use ~/.hermes/plugins/a2a/config.yaml template."
    )
    return {
        "enabled": True,
        "port": 18802,
        "host": "0.0.0.0",
        "token_env": "HERMES_A2A_TOKEN",
        "timeout": 120,
    }


def get_server_token() -> str:
    """Get Bearer token from environment.

    Returns:
        Token value or empty string
    """
    config = load_server_config()
    token_env = config.get("token_env", "HERMES_A2A_TOKEN")
    return get_token_from_env(token_env)


def check_managed_server() -> Dict[str, Any]:
    """Check managed server status.

    Returns:
        Status dict
    """
    pid_file = get_pid_file_path()

    if not pid_file.exists():
        return {"mode": "managed", "active": False, "status": "not_running"}

    try:
        pid = int(pid_file.read_text().strip())
        os.kill(pid, 0)
        return {"mode": "managed", "active": True, "status": "running", "pid": pid}
    except (ValueError, ProcessLookupError, PermissionError):
        pid_file.unlink()
        return {"mode": "managed", "active": False, "status": "stale_pid"}


def get_server_status() -> Dict[str, Any]:
    """Get current server status.

    Returns:
        Status dict
    """
    return check_managed_server()


def start_managed_server() -> Dict[str, Any]:
    """Start A2A server in managed mode.

    Returns:
        Result dict with success status
    """
    config = load_server_config()
    port = config.get("port", 18802)
    host = config.get("host", "0.0.0.0")
    token = get_server_token()
    timeout = config.get("timeout", 120)

    # Check if port is in use
    if check_port_in_use(host, port):
        return {
            "success": False,
            "error": f"Port {port} is already in use",
        }

    # Check if already running
    status = check_managed_server()
    if status["active"]:
        return {
            "success": False,
            "error": f"Server already running (PID: {status.get('pid', 'unknown')})",
        }

    # Find server script
    hermes_home = get_hermes_home_path()
    server_script = hermes_home / "plugins" / "a2a" / "server.py"

    if not server_script.exists():
        return {"success": False, "error": f"Server script not found: {server_script}"}

    # Build command
    python_bin = resolve_server_python()
    cmd = [python_bin, str(server_script), "--port", str(port), "--host", host]

    if token:
        cmd.extend(["--token", token])

    # Setup environment
    env = os.environ.copy()
    env["HERMES_HOME"] = str(hermes_home)
    env["HERMES_A2A_TIMEOUT"] = str(timeout)

    # Start in background
    log_file = hermes_home / SERVER_LOG_FILE
    log_file.parent.mkdir(parents=True, exist_ok=True)

    with open(log_file, "a") as log:
        process = subprocess.Popen(
            cmd,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
            start_new_session=True,
        )

    # Write PID file
    pid_file = get_pid_file_path()
    pid_file.write_text(str(process.pid))

    # Wait for startup
    time.sleep(2)

    # Verify
    if check_port_in_use(host, port):
        return {
            "success": True,
            "mode": "managed",
            "pid": process.pid,
            "port": port,
            "url": f"http://{host}:{port}/a2a/jsonrpc",
        }
    else:
        return {"success": False, "error": "Server failed to start", "pid": process.pid}


def stop_managed_server() -> Dict[str, Any]:
    """Stop managed server.

    Returns:
        Result dict
    """
    status = check_managed_server()

    if not status["active"]:
        return {"success": False, "error": "Server not running"}

    pid = status.get("pid")
    if not pid:
        return {"success": False, "error": "PID not found"}

    try:
        os.kill(pid, 15)  # SIGTERM
        time.sleep(1)

        try:
            os.kill(pid, 0)
            os.kill(pid, 9)  # SIGKILL
        except ProcessLookupError:
            pass

        pid_file = get_pid_file_path()
        if pid_file.exists():
            pid_file.unlink()

        return {"success": True, "message": f"Server stopped (PID: {pid})"}
    except ProcessLookupError:
        pid_file = get_pid_file_path()
        if pid_file.exists():
            pid_file.unlink()
        return {"success": True, "message": "Server was already stopped"}
    except PermissionError:
        return {"success": False, "error": "Permission denied"}


def restart_managed_server() -> Dict[str, Any]:
    """Restart managed server.

    Returns:
        Result dict
    """
    stop_managed_server()
    time.sleep(1)
    return start_managed_server()


# ---------------------------------------------------------------------------
# CLI Handlers
# ---------------------------------------------------------------------------


def _server_start() -> str:
    """Start server."""
    result = start_managed_server()

    if result.get("success"):
        lines = [
            "✅ A2A Server started",
            f"   Status: {result.get('status', 'running')}",
        ]
        if result.get("url"):
            lines.append(f"   URL: {result['url']}")
        if result.get("pid"):
            lines.append(f"   PID: {result['pid']}")
        return "\n".join(lines)
    else:
        return f"❌ Failed to start: {result.get('error', 'unknown error')}"


def _server_stop() -> str:
    """Stop server."""
    result = stop_managed_server()

    if result.get("success"):
        return "✅ A2A Server stopped"
    else:
        return f"❌ Failed to stop: {result.get('error', 'unknown error')}"


def _server_restart() -> str:
    """Restart server."""
    result = restart_managed_server()

    if result.get("success"):
        lines = [
            "✅ A2A Server restarted",
            f"   Status: {result.get('status', 'running')}",
        ]
        return "\n".join(lines)
    else:
        return f"❌ Failed to restart: {result.get('error', 'unknown error')}"


def _server_status() -> str:
    """Show server status."""
    managed_status = check_managed_server()

    # Config path
    config_path = get_hermes_home_path() / "plugins" / "a2a" / "config.yaml"

    lines = [
        "A2A Server Status",
        "=" * 50,
        f"Config file: {config_path}",
        "",
    ]

    lines.append("Status:")
    lines.append(f"  Status: {managed_status['status']}")
    if managed_status.get("pid"):
        lines.append(f"  PID: {managed_status['pid']}")

    if managed_status["active"]:
        lines.append("")
        lines.append(f"✅ Active (PID {managed_status['pid']})")
    else:
        lines.append("")
        lines.append("❌ Server not running")

    return "\n".join(lines)
