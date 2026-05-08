#!/usr/bin/env python3
"""A2A Plugin — Interoperability with External A2A Agents.

Provides:
  - call_a2a_agent tool: Call external A2A-compatible agents
  - discover_agent_card tool: Fetch agent capabilities
  - a2a-agent-calling skill: Usage guide
  - CLI commands: peers, config, server management

Environment Variables:
  A2A_DEFAULT_TOKEN: Default Bearer token for calling A2A agents
  HERMES_A2A_TOKEN: Bearer token for Hermes A2A Server (inbound auth)

Usage:
  # Peer management
  hermes a2a peers
  hermes a2a add-peer <name> <url> [token_env]
  hermes a2a remove-peer <name>

  # Server management
  hermes a2a server start
  hermes a2a server stop
  hermes a2a server status

  # Configuration
  hermes a2a config
  hermes a2a peers
"""

import sys
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

# Add Hermes main project to Python path for hermes_constants import
_HERMES_PROJECT = Path(__file__).parent.parent.parent / "hermes-agent"
if _HERMES_PROJECT.exists() and str(_HERMES_PROJECT) not in sys.path:
    sys.path.insert(0, str(_HERMES_PROJECT))

from .core.utils import get_logger, get_hermes_home_path
from .core.config import load_config, A2APluginConfig, create_default_config

# Module logger
logger = get_logger("plugin")

# Paths
_HERMES_HOME = get_hermes_home_path()
_CONFIG_FILE = _HERMES_HOME / "plugins" / "a2a" / "config.yaml"

# Global configuration (loaded on first access)
_config: Optional[A2APluginConfig] = None
_auto_started: bool = False


def _should_auto_start_server() -> bool:
    """Return whether plugin registration should auto-start the inbound server."""
    argv = [arg.lower() for arg in sys.argv[1:]]
    if "gateway" in argv and "run" in argv:
        return True
    value = os.environ.get("HERMES_A2A_AUTO_START", "")
    return value.lower() in {"1", "true", "yes", "on"}


def get_config() -> A2APluginConfig:
    """Get plugin configuration (cached).

    Returns:
        A2APluginConfig instance
    """
    global _config
    if _config is None:
        try:
            _config = load_config(_CONFIG_FILE)
            logger.info(f"Loaded configuration from {_CONFIG_FILE}")
        except Exception as e:
            logger.warning(f"Failed to load config: {e}, using defaults")
            _config = create_default_config()
    return _config


def reload_config() -> A2APluginConfig:
    """Reload configuration from file.

    Returns:
        Reloaded A2APluginConfig instance
    """
    global _config
    _config = load_config(_CONFIG_FILE)
    logger.info("Configuration reloaded")
    return _config


def ensure_server_running() -> bool:
    """Ensure A2A server is running (auto-start if configured).

    Returns:
        True if server is running, False otherwise
    """
    global _auto_started

    if _auto_started:
        return True

    config = get_config()

    # Check if server is enabled in config
    if not config.server or not config.server.enabled:
        logger.info("A2A server disabled in config")
        return False

    # Check if server is already running
    from .core.utils import check_port_in_use

    if check_port_in_use(config.server.host, config.server.port):
        logger.info(f"A2A server already running on port {config.server.port}")
        _auto_started = True
        return True

    # Auto-start server
    logger.info(f"Auto-starting A2A server on port {config.server.port}")
    try:
        from .storage.server import start_managed_server

        result = start_managed_server()

        if result.get("success"):
            logger.info(f"A2A server started successfully (PID: {result.get('pid')})")
            _auto_started = True
            return True
        else:
            logger.warning(f"Failed to auto-start A2A server: {result.get('error')}")
            return False
    except Exception as e:
        logger.exception(f"Error auto-starting A2A server: {e}")
        return False


# ---------------------------------------------------------------------------
# Peer Configuration (delegated to storage module)
# ---------------------------------------------------------------------------


def load_peers() -> List[Dict[str, Any]]:
    """Load configured A2A peers.

    Returns:
        List of peer configurations
    """
    from .storage.peers import load_peers_config

    config = load_peers_config()
    return config.get("peers", [])


def get_peer_by_name(name: str) -> Optional[Dict[str, Any]]:
    """Get peer configuration by name.

    Args:
        name: Peer name (case-insensitive)

    Returns:
        Peer config or None if not found
    """
    from .storage.peers import get_peer_by_name as _get_peer

    return _get_peer(name)


def add_peer(peer: Dict[str, Any]) -> bool:
    """Add a new peer.

    Args:
        peer: Peer configuration dict

    Returns:
        True if added, False if already exists
    """
    from .storage.peers import add_peer as _add_peer

    return _add_peer(peer)


def remove_peer(name: str) -> bool:
    """Remove a peer by name.

    Args:
        name: Peer name to remove

    Returns:
        True if removed, False if not found
    """
    from .storage.peers import remove_peer as _remove_peer

    return _remove_peer(name)


def get_peer_token(peer: Dict[str, Any]) -> str:
    """Get token for a peer from environment.

    Args:
        peer: Peer configuration

    Returns:
        Token value or empty string
    """
    from .core.utils import get_token_from_env

    token_env = peer.get("token_env")
    if token_env:
        return get_token_from_env(token_env)
    return peer.get("token", "")


# ---------------------------------------------------------------------------
# CLI Command Handlers
# ---------------------------------------------------------------------------


def _peers_list_text() -> str:
    """Get formatted list of configured peers.

    Returns:
        Formatted text output
    """
    from .core.utils import mask_token

    peers = load_peers()

    if not peers:
        return "No peers configured.\n\nUse /a2a add-peer <name> <url> [token_env] to add a peer."

    lines = ["Configured A2A Peers", "=" * 50]

    for i, peer in enumerate(peers, 1):
        lines.append(f"\n{i}. {peer.get('name', 'unknown')}")
        lines.append(f"   URL: {peer.get('url', 'N/A')}")

        if peer.get("token_env"):
            token_val = get_peer_token(peer)
            token_display = mask_token(token_val) if token_val else "(not set)"
            lines.append(f"   Token: {peer['token_env']} = {token_display}")

        if peer.get("capabilities"):
            caps = ", ".join(peer["capabilities"])
            lines.append(f"   Capabilities: {caps}")

    lines.extend(
        [
            "\n\nCommands:",
            "  /a2a add-peer <name> <url> [token_env]  - Add a new peer",
            "  /a2a remove-peer <name>                 - Remove a peer",
        ]
    )

    return "\n".join(lines)


def _show_config_text() -> str:
    """Show A2A configuration and service status.

    Returns:
        Formatted text output
    """
    lines = [
        "A2A Configuration",
        "=" * 50,
        f"Hermes home: {_HERMES_HOME}",
        f"Config file: {_CONFIG_FILE}",
        "",
    ]

    # Load config
    config = get_config()

    # Show peers
    lines.append(f"Peers: {len(config.peers)}")
    for peer in config.peers:
        lines.append(f"  - {peer.name}: {peer.url}")

    # Show server config
    if config.server:
        lines.append("")
        lines.append(
            f"Server: port {config.server.port}, enabled={config.server.enabled}"
        )

    lines.extend(["", "Service Status:"])

    # Check services - Dynamic peer status
    from .core.utils import check_port_in_use

    # Check local A2A Server
    server_port = config.server.port if config.server else 18802
    server_status = (
        "✅ running"
        if check_port_in_use("127.0.0.1", server_port)
        else "❌ not reachable"
    )
    lines.append(f"  Hermes A2A Server (port {server_port}): {server_status}")

    # Check each peer
    lines.append("")
    lines.append("Peers Status:")
    for peer in config.peers:
        # Extract port from URL
        try:
            from urllib.parse import urlparse

            parsed = urlparse(peer.url)
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            host = parsed.hostname or "127.0.0.1"
        except Exception:
            host, port = "unknown", 0

        # Check if peer is reachable (simple port check for localhost, HTTP request for remote)
        if host in ["127.0.0.1", "localhost"]:
            status = (
                "✅ running" if check_port_in_use(host, port) else "❌ not reachable"
            )
        else:
            # For remote peers, try HTTP request
            import httpx

            try:
                with httpx.Client(timeout=5.0) as client:
                    resp = client.get(f"{peer.url}/.well-known/agent-card.json")
                    if resp.status_code == 200:
                        status = "✅ online"
                    else:
                        status = f"⚠️  HTTP {resp.status_code}"
            except Exception:
                status = "❌ unreachable"

        lines.append(f"  - {peer.name} ({peer.url}): {status}")

    return "\n".join(lines)


def _add_peer_text(args: List[str]) -> str:
    """Add a new peer.

    Args:
        args: Command arguments [name, url, token_env?]

    Returns:
        Result message
    """
    if len(args) < 2:
        return "Usage: /a2a add-peer <name> <url> [token_env]\n\nExample: /a2a add-peer hermes http://127.0.0.1:18802 HERMES_A2A_TOKEN"

    name = args[0]
    url = args[1]
    token_env = args[2] if len(args) > 2 else None

    # Check if exists
    if get_peer_by_name(name):
        return f"Error: Peer '{name}' already exists."

    # Build peer config
    peer = {"name": name, "url": url}
    if token_env:
        peer["token_env"] = token_env

    if add_peer(peer):
        return f"✅ Peer '{name}' added successfully.\n\nUse /a2a list-peers to see all peers."
    else:
        return f"Failed to add peer '{name}'."


def _remove_peer_text(args: List[str]) -> str:
    """Remove a peer.

    Args:
        args: Command arguments [name]

    Returns:
        Result message
    """
    if not args:
        return "Usage: /a2a remove-peer <name>\n\nExample: /a2a remove-peer hermes"

    name = args[0]

    if not get_peer_by_name(name):
        return f"Error: Peer '{name}' not found."

    if remove_peer(name):
        return f"✅ Peer '{name}' removed successfully."
    else:
        return f"Failed to remove peer '{name}'."


# ---------------------------------------------------------------------------
# Slash Command Handler
# ---------------------------------------------------------------------------


def _a2a_slash_command(raw_args: str) -> str:
    """Handle /a2a slash command.

    Args:
        raw_args: Raw command arguments

    Returns:
        Command output
    """
    args = raw_args.strip().split()

    # Help
    if not args or args[0] in ("--help", "-h", "help"):
        return """Usage: /a2a <command>

Commands:
  config             - Show A2A configuration and service status
  server             - A2A Server management
  server start       - Start the A2A server
  server stop        - Stop the A2A server
  server restart     - Restart the A2A server
  server status      - Show server status
  list-peers         - List configured A2A peers
  add-peer           - Add a new peer (args: name url [token_env])
  remove-peer        - Remove a peer by name
  help               - Show this message
"""

    cmd = args[0]

    # Delegate to server manager
    if cmd == "server":
        from .storage.server import (
            _server_start,
            _server_stop,
            _server_restart,
            _server_status,
        )

        subcmd = args[1] if len(args) > 1 else "status"

        if subcmd == "start":
            return _server_start()
        elif subcmd == "stop":
            return _server_stop()
        elif subcmd == "restart":
            return _server_restart()
        elif subcmd == "status":
            return _server_status()
        else:
            return f"Unknown server command: {subcmd}\n\nUse: /a2a server <start|stop|restart|status>"

    # Peer commands
    if cmd == "list-peers":
        return _peers_list_text()
    elif cmd == "add-peer":
        return _add_peer_text(args[1:])
    elif cmd == "remove-peer":
        return _remove_peer_text(args[1:])
    elif cmd == "config":
        return _show_config_text()
    else:
        return f"Unknown command: {cmd}\n\nUse /a2a help for usage."


def _a2a_cli_handler(args):
    """Handle ``hermes a2a`` CLI commands."""
    from .storage.server import (
        _server_start,
        _server_stop,
        _server_restart,
        _server_status,
    )

    subcmd = getattr(args, "a2a_subcommand", None)

    result: str
    if subcmd == "server":
        server_cmd = getattr(args, "server_subcommand", "status")
        if server_cmd == "start":
            result = _server_start()
        elif server_cmd == "stop":
            result = _server_stop()
        elif server_cmd == "restart":
            result = _server_restart()
        elif server_cmd == "status":
            result = _server_status()
        else:
            result = f"Unknown server command: {server_cmd}"
            print(result)
            return 2
    elif subcmd == "config":
        result = _show_config_text()
    elif subcmd in {"peers", "list-peers"}:
        result = _peers_list_text()
    elif subcmd == "add-peer":
        token_env = getattr(args, "token_env", "") or ""
        result = _a2a_slash_command(
            f"add-peer {args.name} {args.url} {token_env}".strip()
        )
    elif subcmd == "remove-peer":
        result = _a2a_slash_command(f"remove-peer {args.name}")
    else:
        result = _a2a_slash_command("")
    if result:
        print(result)
    return 0


# ---------------------------------------------------------------------------
# Plugin Registration
# ---------------------------------------------------------------------------


def register(ctx):
    """Register A2A plugin components.

    Args:
        ctx: Plugin context
    """
    from .tools.a2a_tools import (
        call_a2a_agent_schema,
        call_a2a_agent_handler,
        discover_agent_card_schema,
        discover_agent_card_handler,
        get_task_status_schema,
        get_task_status_handler,
        list_tasks_schema,
        list_tasks_handler,
    )

    # Auto-start only in gateway runtime or when explicitly requested. This keeps
    # CLI imports/tool discovery from unexpectedly binding a local port.
    if _should_auto_start_server():
        ensure_server_running()

    # Register tools
    ctx.register_tool(
        name="call_a2a_agent",
        toolset="a2a",
        schema=call_a2a_agent_schema,
        handler=call_a2a_agent_handler,
    )
    logger.debug("Registered tool: call_a2a_agent")

    ctx.register_tool(
        name="discover_agent_card",
        toolset="a2a",
        schema=discover_agent_card_schema,
        handler=discover_agent_card_handler,
    )
    logger.debug("Registered tool: discover_agent_card")

    ctx.register_tool(
        name="get_task_status",
        toolset="a2a",
        schema=get_task_status_schema,
        handler=get_task_status_handler,
    )
    logger.debug("Registered tool: get_task_status")

    ctx.register_tool(
        name="list_tasks",
        toolset="a2a",
        schema=list_tasks_schema,
        handler=list_tasks_handler,
    )
    logger.debug("Registered tool: list_tasks")

    # Register slash command
    ctx.register_command(
        name="a2a",
        handler=_a2a_slash_command,
        description="A2A plugin commands — peers, config, server",
    )
    logger.debug("Registered command: /a2a")

    # Register skills
    skills_dir = Path(__file__).parent / "skills"
    if skills_dir.exists():
        for child in sorted(skills_dir.iterdir()):
            skill_md = child / "SKILL.md"
            if child.is_dir() and skill_md.exists():
                ctx.register_skill(child.name, skill_md)
                logger.debug(f"Registered skill: {child.name}")

    ctx.register_cli_command(
        name="a2a",
        help="A2A plugin commands — peers, config, server management",
        setup_fn=_setup_argparse,
        handler_fn=_a2a_cli_handler,
    )
    logger.debug("Registered CLI command: hermes a2a")


def _setup_argparse(subparser):
    """Setup argparse for CLI commands.

    Args:
        subparser: Argparse subparser
    """
    # Subcommands
    subs = subparser.add_subparsers(dest="a2a_subcommand")
    subs.add_parser("peers", help="List configured A2A peers")
    subs.add_parser("list-peers", help="List configured A2A peers")
    add_peer = subs.add_parser("add-peer", help="Add a configured A2A peer")
    add_peer.add_argument("name", help="Peer name")
    add_peer.add_argument("url", help="A2A server URL")
    add_peer.add_argument("token_env", nargs="?", default="", help="Environment variable containing the peer token")
    remove_peer = subs.add_parser("remove-peer", help="Remove a configured A2A peer")
    remove_peer.add_argument("name", help="Peer name")
    subs.add_parser("config", help="Show A2A configuration")

    # Server management with nested subcommands
    server_parser = subs.add_parser("server", help="A2A Server management")
    server_subs = server_parser.add_subparsers(dest="server_subcommand")
    server_subs.add_parser("start", help="Start A2A server")
    server_subs.add_parser("stop", help="Stop A2A server")
    server_subs.add_parser("restart", help="Restart A2A server")
    server_subs.add_parser("status", help="Show server status")

    # Do not set ``func`` here.  Hermes core wires ``handler_fn`` from
    # ctx.register_cli_command() after setup_fn runs; setting a default here
    # would override that dispatcher and bypass _a2a_cli_handler().
