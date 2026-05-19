"""Outbound A2A tools for the rewritten plugin."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import httpx
from google.protobuf.json_format import MessageToDict

from ..core.utils import agent_card_url, get_logger, normalize_base_url
from ..sdk_loader import import_sdk
from ..storage.peers import get_peer_by_name, get_peer_token

logger = get_logger("tools.outbound")

client_module = import_sdk("client")
create_client = client_module.create_client
ClientConfig = client_module.ClientConfig
ClientCallContext = client_module.ClientCallContext
a2a_pb2 = import_sdk("types.a2a_pb2")
GetTaskRequest = a2a_pb2.GetTaskRequest
ListTasksRequest = a2a_pb2.ListTasksRequest
CancelTaskRequest = a2a_pb2.CancelTaskRequest
Message = a2a_pb2.Message
Part = a2a_pb2.Part
Role = a2a_pb2.Role
SendMessageConfiguration = a2a_pb2.SendMessageConfiguration
SendMessageRequest = a2a_pb2.SendMessageRequest


CALL_A2A_AGENT_SCHEMA = {
    "name": "call_a2a_agent",
    "description": "Call a remote A2A agent.",
    "parameters": {
        "type": "object",
        "properties": {
            "peer_name": {"type": "string", "default": ""},
            "agent_address": {"type": "string", "default": ""},
            "task_query": {"type": "string"},
            "token": {"type": "string", "default": ""},
            "context_id": {"type": "string", "default": ""},
            "task_id": {"type": "string", "default": ""},
        },
        "required": ["task_query"],
    },
}

DISCOVER_AGENT_CARD_SCHEMA = {
    "name": "discover_agent_card",
    "description": "Fetch a remote A2A agent card.",
    "parameters": {
        "type": "object",
        "properties": {
            "peer_name": {"type": "string", "default": ""},
            "agent_address": {"type": "string", "default": ""},
            "token": {"type": "string", "default": ""},
        },
    },
}

GET_TASK_STATUS_SCHEMA = {
    "name": "get_task_status",
    "description": "Fetch a remote A2A task status.",
    "parameters": {
        "type": "object",
        "properties": {
            "peer_name": {"type": "string", "default": ""},
            "agent_address": {"type": "string", "default": ""},
            "task_id": {"type": "string"},
            "token": {"type": "string", "default": ""},
        },
        "required": ["task_id"],
    },
}

CANCEL_TASK_SCHEMA = {
    "name": "cancel_task",
    "description": "Cancel a remote A2A task.",
    "parameters": {
        "type": "object",
        "properties": {
            "peer_name": {"type": "string", "default": ""},
            "agent_address": {"type": "string", "default": ""},
            "task_id": {"type": "string"},
            "token": {"type": "string", "default": ""},
        },
        "required": ["task_id"],
    },
}

LIST_TASKS_SCHEMA = {
    "name": "list_tasks",
    "description": "List remote A2A tasks.",
    "parameters": {
        "type": "object",
        "properties": {
            "peer_name": {"type": "string", "default": ""},
            "agent_address": {"type": "string", "default": ""},
            "token": {"type": "string", "default": ""},
        },
    },
}


def _resolve_target(args: dict) -> tuple[str, str, str | None]:
    peer_name = str(args.get("peer_name", "")).strip()
    agent_address = str(args.get("agent_address", "")).strip()
    token = str(args.get("token", "")).strip()
    if peer_name:
        peer = get_peer_by_name(peer_name)
        if not peer:
            raise ValueError(f"Peer '{peer_name}' not found")
        agent_address = peer["url"]
        token = token or get_peer_token(peer)
    if not agent_address:
        raise ValueError("agent_address is required (or provide peer_name)")
    return peer_name, normalize_base_url(agent_address), token or None


def _http_kwargs(token: str | None, timeout: float) -> dict[str, Any]:
    headers: dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return {
        "headers": headers,
        "timeout": timeout,
    }


def _proto_to_dict(message) -> dict[str, Any]:
    return MessageToDict(message, preserving_proto_field_name=False)


def _collect_text(data: Any) -> str:
    if isinstance(data, dict):
        if isinstance(data.get("text"), str) and data.get("text"):
            return data["text"]
        parts = data.get("parts")
        if isinstance(parts, list):
            chunks = [_collect_text(item) for item in parts]
            return "\n".join(part for part in chunks if part).strip()
        for key in ("message", "task", "status"):
            if key in data:
                text = _collect_text(data[key])
                if text:
                    return text
    if isinstance(data, list):
        chunks = [_collect_text(item) for item in data]
        return "\n".join(part for part in chunks if part).strip()
    return ""


async def _discover_card(base_url: str, token: str | None) -> dict[str, Any]:
    async with httpx.AsyncClient() as client:
        response = await client.get(
            agent_card_url(base_url),
            **_http_kwargs(token, timeout=30.0),
        )
        response.raise_for_status()
        return response.json()


async def _call_remote(
    base_url: str,
    token: str | None,
    task_query: str,
    context_id: str,
    task_id: str,
) -> dict[str, Any]:
    client_config = ClientConfig(
        streaming=False,
        polling=False,
        httpx_client=httpx.AsyncClient(**_http_kwargs(token, timeout=120.0)),
    )
    client = await create_client(
        base_url,
        client_config=client_config,
        resolver_http_kwargs=_http_kwargs(token, timeout=30.0),
    )
    try:
        request = SendMessageRequest(
            message=Message(
                message_id=f"hermes-msg-{uuid.uuid4().hex[:8]}",
                context_id=context_id,
                task_id=task_id,
                role=int(getattr(Role, "ROLE_USER")),
                parts=[Part(text=task_query)],
            ),
            configuration=SendMessageConfiguration(return_immediately=False),
        )
        events = []
        async for item in client.send_message(request, context=ClientCallContext(timeout=120.0)):
            events.append(_proto_to_dict(item))
        text = _collect_text(events)
        return {"events": events, "text": text}
    finally:
        await client.close()
        http_client = client_config.httpx_client
        if http_client is not None:
            await http_client.aclose()


async def _get_remote_task(base_url: str, token: str | None, task_id: str) -> dict[str, Any]:
    client_config = ClientConfig(
        streaming=False,
        polling=False,
        httpx_client=httpx.AsyncClient(**_http_kwargs(token, timeout=60.0)),
    )
    client = await create_client(
        base_url,
        client_config=client_config,
        resolver_http_kwargs=_http_kwargs(token, timeout=30.0),
    )
    try:
        task = await client.get_task(
            GetTaskRequest(id=task_id),
            context=ClientCallContext(timeout=60.0),
        )
        data = _proto_to_dict(task)
        return {"task": data, "text": _collect_text(data)}
    finally:
        await client.close()
        http_client = client_config.httpx_client
        if http_client is not None:
            await http_client.aclose()


async def _list_remote_tasks(base_url: str, token: str | None) -> dict[str, Any]:
    client_config = ClientConfig(
        streaming=False,
        polling=False,
        httpx_client=httpx.AsyncClient(**_http_kwargs(token, timeout=60.0)),
    )
    client = await create_client(
        base_url,
        client_config=client_config,
        resolver_http_kwargs=_http_kwargs(token, timeout=30.0),
    )
    try:
        tasks = await client.list_tasks(
            ListTasksRequest(),
            context=ClientCallContext(timeout=60.0),
        )
        data = _proto_to_dict(tasks)
        return {"tasks": data}
    finally:
        await client.close()
        http_client = client_config.httpx_client
        if http_client is not None:
            await http_client.aclose()


async def _cancel_remote_task(base_url: str, token: str | None, task_id: str) -> dict[str, Any]:
    client_config = ClientConfig(
        streaming=False,
        polling=False,
        httpx_client=httpx.AsyncClient(**_http_kwargs(token, timeout=60.0)),
    )
    client = await create_client(
        base_url,
        client_config=client_config,
        resolver_http_kwargs=_http_kwargs(token, timeout=30.0),
    )
    try:
        task = await client.cancel_task(
            CancelTaskRequest(id=task_id),
            context=ClientCallContext(timeout=60.0),
        )
        data = _proto_to_dict(task)
        return {"task": data, "text": _collect_text(data)}
    finally:
        await client.close()
        http_client = client_config.httpx_client
        if http_client is not None:
            await http_client.aclose()


def call_a2a_agent_handler(args: dict, **kwargs) -> str:
    try:
        peer_name, agent_address, token = _resolve_target(args)
        query = str(args.get("task_query", "")).strip()
        if not query:
            return json.dumps({"success": False, "error": "task_query is required"})
        context_id = str(args.get("context_id", "")).strip() or f"ctx-{uuid.uuid4().hex[:12]}"
        task_id = str(args.get("task_id", "")).strip() or f"task-{uuid.uuid4().hex[:12]}"
        result = asyncio.run(
            _call_remote(agent_address, token, query, context_id, task_id)
        )
        return json.dumps(
            {
                "success": True,
                "peer_name": peer_name or None,
                "agent_address": agent_address,
                "context_id": context_id,
                "task_id": task_id,
                "text": result.get("text", ""),
                "result": result,
            },
            ensure_ascii=False,
        )
    except Exception as exc:
        logger.exception("call_a2a_agent failed")
        return json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False)


def discover_agent_card_handler(args: dict, **kwargs) -> str:
    try:
        peer_name, agent_address, token = _resolve_target(args)
        card = asyncio.run(_discover_card(agent_address, token))
        return json.dumps(
            {
                "success": True,
                "peer_name": peer_name or None,
                "agent_address": agent_address,
                "card": card,
            },
            ensure_ascii=False,
        )
    except Exception as exc:
        logger.exception("discover_agent_card failed")
        return json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False)


def get_task_status_handler(args: dict, **kwargs) -> str:
    try:
        peer_name, agent_address, token = _resolve_target(args)
        task_id = str(args.get("task_id", "")).strip()
        if not task_id:
            return json.dumps({"success": False, "error": "task_id is required"})
        result = asyncio.run(_get_remote_task(agent_address, token, task_id))
        return json.dumps(
            {
                "success": True,
                "peer_name": peer_name or None,
                "agent_address": agent_address,
                "task_id": task_id,
                "text": result.get("text", ""),
                "result": result,
            },
            ensure_ascii=False,
        )
    except Exception as exc:
        logger.exception("get_task_status failed")
        return json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False)


def cancel_task_handler(args: dict, **kwargs) -> str:
    try:
        peer_name, agent_address, token = _resolve_target(args)
        task_id = str(args.get("task_id", "")).strip()
        if not task_id:
            return json.dumps({"success": False, "error": "task_id is required"})
        result = asyncio.run(_cancel_remote_task(agent_address, token, task_id))
        return json.dumps(
            {
                "success": True,
                "peer_name": peer_name or None,
                "agent_address": agent_address,
                "task_id": task_id,
                "text": result.get("text", ""),
                "result": result,
            },
            ensure_ascii=False,
        )
    except Exception as exc:
        logger.exception("cancel_task failed")
        return json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False)


def list_tasks_handler(args: dict, **kwargs) -> str:
    try:
        peer_name, agent_address, token = _resolve_target(args)
        result = asyncio.run(_list_remote_tasks(agent_address, token))
        return json.dumps(
            {
                "success": True,
                "peer_name": peer_name or None,
                "agent_address": agent_address,
                "result": result,
            },
            ensure_ascii=False,
        )
    except Exception as exc:
        logger.exception("list_tasks failed")
        return json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False)
