"""CLI surfaces for the rewritten A2A plugin."""

from __future__ import annotations

import json
from types import SimpleNamespace

from .plugin_state import config_path, get_config
from .storage.peers import add_or_update_peer, list_peers, remove_peer
from .storage.server import (
    check_runtime,
    restart_runtime,
    start_runtime,
    stop_runtime,
)
from .tools.outbound import (
    call_a2a_agent_handler,
    cancel_task_handler,
    discover_agent_card_handler,
    get_task_status_handler,
    list_tasks_handler,
)


USAGE = (
    "Usage: /a2a config|peers|add-peer|remove-peer|runtime-status|runtime-start|"
    "runtime-stop|runtime-restart|call|discover|status|cancel|tasks"
)


def register_cli(subparser) -> None:
    subs = subparser.add_subparsers(dest="a2a_subcommand")
    subs.add_parser("config", help="Show plugin config summary")
    subs.add_parser("peers", help="List configured peers")
    add_peer = subs.add_parser("add-peer", help="Add or update a peer")
    add_peer.add_argument("name")
    add_peer.add_argument("url")
    add_peer.add_argument("--token-env", default="")
    add_peer.add_argument("--capability", action="append", default=[])
    remove = subs.add_parser("remove-peer", help="Remove a peer")
    remove.add_argument("name")
    subs.add_parser("runtime-status", help="Show inbound runtime status")
    subs.add_parser("runtime-start", help="Start inbound runtime")
    subs.add_parser("runtime-stop", help="Stop inbound runtime")
    subs.add_parser("runtime-restart", help="Restart inbound runtime")
    call = subs.add_parser("call", help="Call a peer")
    call.add_argument("peer_name")
    call.add_argument("task_query")
    discover = subs.add_parser("discover", help="Discover a peer card")
    discover.add_argument("peer_name")
    status = subs.add_parser("status", help="Fetch remote task status")
    status.add_argument("peer_name")
    status.add_argument("task_id")
    cancel = subs.add_parser("cancel", help="Cancel remote task")
    cancel.add_argument("peer_name")
    cancel.add_argument("task_id")
    tasks = subs.add_parser("tasks", help="List remote tasks")
    tasks.add_argument("peer_name")


def _config_summary() -> dict:
    config = get_config()
    return {
        "success": True,
        "config_path": str(config_path()),
        "enabled": config.enabled,
        "peers": list_peers(),
        "server": {
            "enabled": config.server.enabled,
            "host": config.server.host,
            "port": config.server.port,
            "token_env": config.server.token_env,
            "public_host": config.server.public_host,
            "public_base_url": config.server.public_base_url,
        },
        "runtime": {
            "provider": config.runtime.provider,
            "model": config.runtime.model,
            "api_key_env": config.runtime.api_key_env,
            "base_url": config.runtime.base_url,
            "api_mode": config.runtime.api_mode,
            "session_id_prefix": config.runtime.session_id_prefix,
            "use_main_toolsets": config.runtime.use_main_toolsets,
            "platform_tool_key": config.runtime.platform_tool_key,
            "enabled_toolsets": list(config.runtime.enabled_toolsets),
            "disabled_toolsets": list(config.runtime.disabled_toolsets),
            "skip_memory": config.runtime.skip_memory,
            "skip_context_files": config.runtime.skip_context_files,
            "max_iterations": config.runtime.max_iterations,
        },
    }


def _string_result(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _slash_args(raw: list[str]) -> str:
    if not raw:
        return USAGE
    command = raw[0]
    if command == "config":
        return _string_result(_config_summary())
    if command == "peers":
        return _string_result({"success": True, "peers": list_peers()})
    if command == "add-peer" and len(raw) >= 3:
        return _string_result(add_or_update_peer(raw[1], raw[2]))
    if command == "remove-peer" and len(raw) >= 2:
        return _string_result(remove_peer(raw[1]))
    if command == "runtime-status":
        return _string_result(check_runtime())
    if command == "runtime-start":
        return _string_result(start_runtime())
    if command == "runtime-stop":
        return _string_result(stop_runtime())
    if command == "runtime-restart":
        return _string_result(restart_runtime())
    if command == "call" and len(raw) >= 3:
        return call_a2a_agent_handler({"peer_name": raw[1], "task_query": " ".join(raw[2:])})
    if command == "discover" and len(raw) >= 2:
        return discover_agent_card_handler({"peer_name": raw[1]})
    if command == "status" and len(raw) >= 3:
        return get_task_status_handler({"peer_name": raw[1], "task_id": raw[2]})
    if command == "cancel" and len(raw) >= 3:
        return cancel_task_handler({"peer_name": raw[1], "task_id": raw[2]})
    if command == "tasks" and len(raw) >= 2:
        return list_tasks_handler({"peer_name": raw[1]})
    return USAGE


def a2a_command(args):
    if isinstance(args, str):
        return _slash_args(args.strip().split())

    subcmd = getattr(args, "a2a_subcommand", None)
    if subcmd == "config":
        print(_string_result(_config_summary()))
        return 0
    if subcmd == "peers":
        print(_string_result({"success": True, "peers": list_peers()}))
        return 0
    if subcmd == "add-peer":
        print(
            _string_result(
                add_or_update_peer(
                    args.name,
                    args.url,
                    token_env=args.token_env,
                    capabilities=list(args.capability or []),
                )
            )
        )
        return 0
    if subcmd == "remove-peer":
        print(_string_result(remove_peer(args.name)))
        return 0
    if subcmd == "runtime-status":
        print(_string_result(check_runtime()))
        return 0
    if subcmd == "runtime-start":
        print(_string_result(start_runtime()))
        return 0
    if subcmd == "runtime-stop":
        print(_string_result(stop_runtime()))
        return 0
    if subcmd == "runtime-restart":
        print(_string_result(restart_runtime()))
        return 0
    if subcmd == "call":
        print(call_a2a_agent_handler({"peer_name": args.peer_name, "task_query": args.task_query}))
        return 0
    if subcmd == "discover":
        print(discover_agent_card_handler({"peer_name": args.peer_name}))
        return 0
    if subcmd == "status":
        print(get_task_status_handler({"peer_name": args.peer_name, "task_id": args.task_id}))
        return 0
    if subcmd == "cancel":
        print(cancel_task_handler({"peer_name": args.peer_name, "task_id": args.task_id}))
        return 0
    if subcmd == "tasks":
        print(list_tasks_handler({"peer_name": args.peer_name}))
        return 0

    print(USAGE)
    return 1
