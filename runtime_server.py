"""Inbound A2A runtime for the rewritten plugin."""

from __future__ import annotations

import argparse
import asyncio
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import uvicorn
from google.protobuf.timestamp_pb2 import Timestamp
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .plugin_state import get_config
from .sdk_loader import import_sdk

DefaultRequestHandlerV2 = import_sdk(
    "server.request_handlers.default_request_handler_v2"
).DefaultRequestHandlerV2
create_agent_card_routes = import_sdk(
    "server.routes.agent_card_routes"
).create_agent_card_routes
create_jsonrpc_routes = import_sdk(
    "server.routes.jsonrpc_routes"
).create_jsonrpc_routes
InMemoryTaskStore = import_sdk(
    "server.tasks.inmemory_task_store"
).InMemoryTaskStore
AgentExecutor = import_sdk("server.agent_execution").AgentExecutor
a2a_pb2 = import_sdk("types.a2a_pb2")
AgentCapabilities = a2a_pb2.AgentCapabilities
AgentCard = a2a_pb2.AgentCard
AgentInterface = a2a_pb2.AgentInterface
AgentProvider = a2a_pb2.AgentProvider
AgentSkill = a2a_pb2.AgentSkill
Message = a2a_pb2.Message
Part = a2a_pb2.Part
Role = a2a_pb2.Role
Task = a2a_pb2.Task
TaskState = a2a_pb2.TaskState
TaskStatus = a2a_pb2.TaskStatus
TaskStatusUpdateEvent = a2a_pb2.TaskStatusUpdateEvent


def _task_state(name: str) -> int:
    return int(getattr(TaskState, name))


def _role(name: str) -> int:
    return int(getattr(Role, name))


@dataclass
class HermesExecutionResult:
    text: str
    metadata: dict[str, Any]
    error: str | None = None


def _utc_timestamp() -> Timestamp:
    timestamp = Timestamp()
    timestamp.FromDatetime(datetime.now(timezone.utc))
    return timestamp


def _message_from_text(task_id: str, context_id: str, text: str) -> Message:
    return Message(
        message_id=f"{task_id}-reply-{uuid.uuid4().hex[:8]}",
        context_id=context_id,
        task_id=task_id,
        role=_role("ROLE_AGENT"),
        parts=[Part(text=text)],
    )


def _build_runtime_kwargs(config) -> tuple[str, dict[str, Any]]:
    from gateway.run import (
        GatewayRunner,
        _load_gateway_config,
        _resolve_gateway_model,
        _resolve_runtime_agent_kwargs,
    )
    from hermes_cli.runtime_provider import resolve_runtime_provider
    from hermes_cli.tools_config import _get_platform_tools

    user_config = _load_gateway_config()
    runtime_kwargs = _resolve_runtime_agent_kwargs()
    model = _resolve_gateway_model(user_config)

    if config.runtime.provider or config.runtime.model or config.runtime.base_url:
        runtime = resolve_runtime_provider(
            requested=config.runtime.provider or None,
            target_model=config.runtime.model or model or None,
            explicit_base_url=config.runtime.base_url or None,
        )
        runtime_kwargs = {
            "api_key": runtime.get("api_key"),
            "base_url": runtime.get("base_url"),
            "provider": runtime.get("provider"),
            "api_mode": runtime.get("api_mode"),
            "command": runtime.get("command"),
            "args": list(runtime.get("args") or []),
            "credential_pool": runtime.get("credential_pool"),
        }
        model = config.runtime.model or model

    if config.runtime.api_key_env:
        api_key = os.environ.get(config.runtime.api_key_env, "").strip()
        if api_key:
            runtime_kwargs["api_key"] = api_key
    if config.runtime.base_url:
        runtime_kwargs["base_url"] = config.runtime.base_url
    if config.runtime.api_mode:
        runtime_kwargs["api_mode"] = config.runtime.api_mode
    if config.runtime.provider:
        runtime_kwargs["provider"] = config.runtime.provider

    enabled_toolsets: list[str]
    if config.runtime.use_main_toolsets:
        enabled_toolsets = sorted(
            _get_platform_tools(user_config, config.runtime.platform_tool_key)
        )
    else:
        enabled_toolsets = list(config.runtime.enabled_toolsets)

    runtime_kwargs["enabled_toolsets"] = enabled_toolsets
    runtime_kwargs["disabled_toolsets"] = list(config.runtime.disabled_toolsets)
    runtime_kwargs["reasoning_config"] = GatewayRunner._load_reasoning_config()
    runtime_kwargs["fallback_model"] = GatewayRunner._load_fallback_model()
    return model, runtime_kwargs


def _run_agent_sync(prompt: str, session_id: str, gateway_session_key: str) -> HermesExecutionResult:
    from hermes_state import SessionDB
    from run_agent import AIAgent

    config = get_config()
    model, runtime = _build_runtime_kwargs(config)
    session_db = SessionDB()

    agent = AIAgent(
        model=model,
        api_key=runtime.get("api_key"),
        base_url=runtime.get("base_url"),
        provider=runtime.get("provider"),
        api_mode=runtime.get("api_mode"),
        command=runtime.get("command"),
        args=runtime.get("args"),
        credential_pool=runtime.get("credential_pool"),
        enabled_toolsets=runtime.get("enabled_toolsets"),
        disabled_toolsets=runtime.get("disabled_toolsets"),
        max_iterations=config.runtime.max_iterations,
        quiet_mode=True,
        verbose_logging=False,
        platform=config.runtime.platform_tool_key,
        session_id=session_id,
        gateway_session_key=gateway_session_key,
        session_db=session_db,
        reasoning_config=runtime.get("reasoning_config"),
        fallback_model=runtime.get("fallback_model"),
        skip_memory=config.runtime.skip_memory,
        skip_context_files=config.runtime.skip_context_files,
    )

    try:
        result = agent.run_conversation(
            user_message=prompt,
            task_id=session_id,
        )
        text = (result or {}).get("final_response", "") or ""
        error = (result or {}).get("error")
        metadata = {
            "session_id": getattr(agent, "session_id", session_id) or session_id,
            "provider": runtime.get("provider") or "",
            "model": model or "",
        }
        return HermesExecutionResult(text=text, metadata=metadata, error=error)
    except Exception as exc:
        return HermesExecutionResult(
            text="",
            metadata={"session_id": session_id, "provider": runtime.get("provider") or "", "model": model or ""},
            error=str(exc),
        )
    finally:
        try:
            session_db.close()
        except Exception:
            pass


class HermesExecutor(AgentExecutor):
    async def execute(self, context, event_queue) -> None:
        user_text = context.get_user_input().strip()
        task_id = context.task_id or f"task-{uuid.uuid4().hex[:12]}"
        context_id = context.context_id or f"context-{uuid.uuid4().hex[:12]}"
        session_id = f"{get_config().runtime.session_id_prefix}:{context_id}"
        task = Task(
            id=task_id,
            context_id=context_id,
            status=TaskStatus(
                state=_task_state("TASK_STATE_WORKING"),
                timestamp=_utc_timestamp(),
            ),
        )
        await event_queue.enqueue_event(task)

        result = await asyncio.to_thread(
            _run_agent_sync,
            user_text,
            session_id,
            context_id,
        )

        if result.error and not result.text:
            final_state = _task_state("TASK_STATE_FAILED")
            final_text = f"Hermes A2A execution failed: {result.error}"
        else:
            final_state = _task_state("TASK_STATE_COMPLETED")
            final_text = result.text or "(No response generated)"

        await event_queue.enqueue_event(
            TaskStatusUpdateEvent(
                task_id=task_id,
                context_id=context_id,
                status=TaskStatus(
                    state=final_state,
                    message=_message_from_text(task_id, context_id, final_text),
                    timestamp=_utc_timestamp(),
                ),
            )
        )

    async def cancel(self, context, event_queue) -> None:
        await event_queue.enqueue_event(
            TaskStatusUpdateEvent(
                task_id=context.task_id or "task-missing",
                context_id=context.context_id or "context-missing",
                status=TaskStatus(
                    state=_task_state("TASK_STATE_CANCELED"),
                    timestamp=_utc_timestamp(),
                ),
            )
        )


def build_agent_card(host: str, port: int) -> AgentCard:
    config = get_config()
    if config.server.public_base_url:
        base_url = config.server.public_base_url.rstrip("/")
    else:
        base_url = f"http://{config.server.public_host or host}:{port}"
    rpc_endpoint = f"{base_url}/a2a/jsonrpc"
    return AgentCard(
        name="Hermes",
        description="Hermes A2A runtime",
        version="3.0.0",
        provider=AgentProvider(organization="Hermes", url=base_url),
        supported_interfaces=[
            AgentInterface(
                url=rpc_endpoint,
                protocol_binding="JSONRPC",
                protocol_version="1.0.0",
            ),
            AgentInterface(
                url=rpc_endpoint,
                protocol_binding="JSONRPC",
                protocol_version="0.3.0",
            ),
        ],
        capabilities=AgentCapabilities(
            streaming=True,
            push_notifications=False,
            extended_agent_card=False,
        ),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[
            AgentSkill(
                id="chat",
                name="chat",
                description="Hermes conversational execution",
                input_modes=["text/plain"],
                output_modes=["text/plain"],
            )
        ],
    )


class BearerAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method == "GET":
            return await call_next(request)

        token_env = get_config().server.token_env
        expected = os.environ.get(token_env, "").strip()
        if not expected:
            return await call_next(request)

        header = request.headers.get("authorization", "").strip()
        if header != f"Bearer {expected}":
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)


def build_app(host: str, port: int) -> Starlette:
    card = build_agent_card(host, port)
    handler = DefaultRequestHandlerV2(
        agent_executor=HermesExecutor(),
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    app = Starlette(debug=False)
    app.add_middleware(BearerAuthMiddleware)
    for route in create_agent_card_routes(card):
        app.router.routes.append(route)
    for route in create_jsonrpc_routes(
        handler,
        "/a2a/jsonrpc",
        enable_v0_3_compat=True,
    ):
        app.router.routes.append(route)
    return app


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.environ.get("HERMES_A2A_HOST", "0.0.0.0"))
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("HERMES_A2A_PORT", "18802")),
    )
    args = parser.parse_args()
    app = build_app(args.host, args.port)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
