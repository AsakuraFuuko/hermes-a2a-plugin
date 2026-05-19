"""Hermes A2A plugin rewrite."""

from __future__ import annotations

from .adapter import register_platform
from .cli import a2a_command, register_cli
from .plugin_state import get_config
from .tools.outbound import (
    CALL_A2A_AGENT_SCHEMA,
    CANCEL_TASK_SCHEMA,
    DISCOVER_AGENT_CARD_SCHEMA,
    GET_TASK_STATUS_SCHEMA,
    LIST_TASKS_SCHEMA,
    call_a2a_agent_handler,
    cancel_task_handler,
    discover_agent_card_handler,
    get_task_status_handler,
    list_tasks_handler,
)


def register(ctx):
    """Register the rewritten A2A plugin."""
    register_platform(ctx)
    ctx.register_tool(
        name="call_a2a_agent",
        toolset="a2a",
        schema=CALL_A2A_AGENT_SCHEMA,
        handler=call_a2a_agent_handler,
        emoji="🛰️",
    )
    ctx.register_tool(
        name="discover_agent_card",
        toolset="a2a",
        schema=DISCOVER_AGENT_CARD_SCHEMA,
        handler=discover_agent_card_handler,
        emoji="🪪",
    )
    ctx.register_tool(
        name="get_task_status",
        toolset="a2a",
        schema=GET_TASK_STATUS_SCHEMA,
        handler=get_task_status_handler,
        emoji="📍",
    )
    ctx.register_tool(
        name="cancel_task",
        toolset="a2a",
        schema=CANCEL_TASK_SCHEMA,
        handler=cancel_task_handler,
        emoji="🛑",
    )
    ctx.register_tool(
        name="list_tasks",
        toolset="a2a",
        schema=LIST_TASKS_SCHEMA,
        handler=list_tasks_handler,
        emoji="📋",
    )
    ctx.register_command(
        "a2a",
        a2a_command,
        description="A2A plugin session command",
        args_hint="peers|call|discover|status|tasks|runtime-start",
    )
    ctx.register_cli_command(
        name="a2a",
        help="A2A plugin commands",
        setup_fn=register_cli,
        handler_fn=a2a_command,
    )
