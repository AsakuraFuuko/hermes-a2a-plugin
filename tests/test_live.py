from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import http.server
import importlib.util
import json
import os
import socketserver
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import httpx
import pytest
import uvicorn

from starlette.applications import Starlette


LIVE = os.environ.get("HERMES_A2A_LIVE_TESTS") == "1"
DEFAULT_ADDR = os.environ.get("HERMES_A2A_DEFAULT_ADDR", "http://127.0.0.1:18802").rstrip("/")
REMOTE_ADDR = os.environ.get("HERMES_A2A_REMOTE_ADDR", "http://127.0.0.1:18803").rstrip("/")
A2A_TOKEN = os.environ.get("HERMES_A2A_TOKEN", "").strip()

pytestmark = [
    pytest.mark.skipif(not LIVE, reason="live-only - set HERMES_A2A_LIVE_TESTS=1"),
]


def _load_plugin():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("hermes_a2a_plugin_live", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _json_result(text: str) -> dict:
    data = json.loads(text)
    assert isinstance(data, dict), data
    return data


class _ReusableTCPServer(socketserver.TCPServer):
    allow_reuse_address = True


class _PushCallbackServer:
    def __init__(self, status_code: int = 204) -> None:
        self._events: list[dict] = []
        self._status_code = status_code
        self._server = _ReusableTCPServer(("127.0.0.1", 0), self._build_handler())
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/callback"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def _build_handler(self):
        events = self._events
        status_code = self._status_code

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                events.append(
                    {
                        "path": self.path,
                        "headers": dict(self.headers),
                        "body": body.decode("utf-8", errors="replace"),
                    }
                )
                self.send_response(status_code)
                self.end_headers()

            def log_message(self, fmt, *args):
                return

        return _Handler

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)

    @property
    def events(self) -> list[dict]:
        return list(self._events)

    def wait_for_events(self, minimum: int, timeout: float = 5.0) -> list[dict]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if len(self._events) >= minimum:
                return list(self._events)
            time.sleep(0.1)
        return list(self._events)


class _TemporarySlowA2AServer:
    def __init__(self) -> None:
        self.url = "http://127.0.0.1:18912"
        self._thread: threading.Thread | None = None
        self._server = None
        self._cancelled = threading.Event()

    def _build_app(self):
        from a2a.server.agent_execution import AgentExecutor, RequestContext
        from a2a.server.events import EventQueue
        from a2a.server.request_handlers import DefaultRequestHandler
        from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
        from a2a.server.tasks.inmemory_task_store import InMemoryTaskStore
        from a2a.server.tasks.task_updater import TaskUpdater
        from a2a.types import AgentCard, Part, Task, TaskState, TaskStatus

        class _SlowExecutor(AgentExecutor):
            async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
                task_id = context.task_id or str(uuid.uuid4())
                context_id = context.context_id or str(uuid.uuid4())
                await event_queue.enqueue_event(
                    Task(
                        id=task_id,
                        context_id=context_id,
                        status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED),
                        history=[context.message] if context.message is not None else [],
                    )
                )
                updater = TaskUpdater(event_queue=event_queue, task_id=task_id, context_id=context_id)
                await updater.start_work(message=updater.new_agent_message([Part(text="Working...")]))
                try:
                    await asyncio.sleep(30)
                    await updater.add_artifact(
                        parts=[Part(text="SLOW_DONE")],
                        name="response",
                        last_chunk=True,
                    )
                    await updater.complete()
                except asyncio.CancelledError:
                    raise

            async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
                self_outer._cancelled.set()
                updater = TaskUpdater(
                    event_queue=event_queue,
                    task_id=context.task_id or "",
                    context_id=context.context_id or "",
                )
                await updater.cancel(message=updater.new_agent_message([Part(text="Canceled")]))

        self_outer = self
        card = AgentCard(
            name="Hermes Slow A2A",
            description="Temporary slow A2A server for cancel_task live regression.",
            version="1.0.0",
        )
        card.capabilities.streaming = True
        card.capabilities.push_notifications = False
        card.default_input_modes.append("text")
        card.default_output_modes.extend(["text", "task-status"])
        card.supported_interfaces.add(
            url=f"{self.url}/a2a/jsonrpc",
            protocol_binding="JSONRPC",
            protocol_version="1.0.0",
        )
        handler = DefaultRequestHandler(
            agent_executor=_SlowExecutor(),
            task_store=InMemoryTaskStore(),
            agent_card=card,
        )
        routes = []
        routes.extend(create_agent_card_routes(card, card_url="/.well-known/agent-card.json"))
        routes.extend(create_jsonrpc_routes(handler, rpc_url="/a2a/jsonrpc"))
        return Starlette(routes=routes)

    def __enter__(self):
        app = self._build_app()
        config = uvicorn.Config(app, host="127.0.0.1", port=18912, log_level="warning", lifespan="off")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                response = httpx.get(f"{self.url}/.well-known/agent-card.json", timeout=0.5, trust_env=False)
                if response.status_code == 200:
                    return self
            except Exception:
                pass
            time.sleep(0.1)
        raise AssertionError("temporary slow A2A server did not start in time")

    def __exit__(self, exc_type, exc, tb):
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5)

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()


async def _create_remote_task(plugin, agent_address: str, task_query: str) -> str:
    httpx_client, client = await plugin._build_outbound_client(agent_address, A2A_TOKEN)
    try:
        if plugin._PROTOBUF_SDK:
            from a2a.types.a2a_pb2 import SendMessageRequest

            message = plugin.Message(
                role=plugin.Role.ROLE_USER,
                message_id=str(uuid.uuid4()),
                parts=[plugin.Part(text=task_query)],
            )
            request = SendMessageRequest(
                message=message,
                configuration=plugin.SendMessageConfiguration(return_immediately=True),
            )
        else:
            request = plugin.Message(
                role=plugin.Role.user,
                messageId=str(uuid.uuid4()),
                parts=[plugin.Part(text=task_query)],
            )

        async for event in client.send_message(request):
            task = plugin._extract_task_from_event(event)
            task_id = plugin._task_identifier(task)
            if task_id:
                return task_id
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            with contextlib.suppress(Exception):
                await close()
        await httpx_client.aclose()

    raise AssertionError(f"remote agent {agent_address} did not return a task id")


def test_live_cards_advertise_push_notifications():
    plugin = _load_plugin()
    for agent_address in (DEFAULT_ADDR, REMOTE_ADDR):
        payload = _json_result(plugin.discover_agent_card({"agent_address": agent_address}))
        assert payload["success"] is True, payload
        card = payload["agent_card"]
        assert card["capabilities"]["pushNotifications"] is True, payload
        assert card["capabilities"]["extendedAgentCard"] is True, payload
        assert "bearerAuth" in card.get("securitySchemes", {}), payload
        assert not card.get("securityRequirements"), payload


def test_live_agent_card_is_anonymous_but_protected_endpoints_require_bearer():
    response = httpx.get(
        f"{REMOTE_ADDR}/.well-known/agent-card.json",
        timeout=10,
        trust_env=False,
    )
    response.raise_for_status()
    public_card = response.json()
    assert public_card["capabilities"]["pushNotifications"] is True
    assert public_card["capabilities"]["extendedAgentCard"] is True
    assert "bearerAuth" in public_card["securitySchemes"]
    assert not public_card.get("securityRequirements")

    rpc_response = httpx.post(
        f"{REMOTE_ADDR}/a2a/jsonrpc",
        json={"jsonrpc": "2.0", "id": "1", "method": "GetTask", "params": {"id": "missing"}},
        timeout=10,
        trust_env=False,
    )
    assert rpc_response.status_code == 401, rpc_response.text

    extended_response = httpx.get(
        f"{REMOTE_ADDR}/extendedAgentCard",
        timeout=10,
        trust_env=False,
    )
    assert extended_response.status_code == 401, extended_response.text

    authed_extended = httpx.get(
        f"{REMOTE_ADDR}/extendedAgentCard",
        headers={
            "Authorization": f"Bearer {A2A_TOKEN}",
            "A2A-Version": "1.0",
        },
        timeout=10,
        trust_env=False,
    )
    authed_extended.raise_for_status()
    extended_card = authed_extended.json()
    assert extended_card["capabilities"]["extendedAgentCard"] is True
    assert "bearerAuth" in extended_card["securitySchemes"]
    assert extended_card["securityRequirements"] == [{"schemes": {"bearerAuth": {"list": [""]}}}]


def test_live_get_extended_agent_card_tool():
    plugin = _load_plugin()

    payload = _json_result(
        plugin.get_extended_agent_card(
            {
                "agent_address": REMOTE_ADDR,
                "token": A2A_TOKEN,
            }
        )
    )
    assert payload["success"] is True, payload
    card = payload["extended_agent_card"]
    assert card["capabilities"]["extended_agent_card"] is True or card["capabilities"]["extendedAgentCard"] is True
    assert "bearerAuth" in card["security_schemes"] or "bearerAuth" in card["securitySchemes"]


def test_live_get_extended_agent_card_signature_verification_paths():
    plugin = _load_plugin()

    base_payload = _json_result(
        plugin.get_extended_agent_card(
            {
                "agent_address": REMOTE_ADDR,
                "token": A2A_TOKEN,
            }
        )
    )
    assert base_payload["success"] is True, base_payload
    card = base_payload["extended_agent_card"]
    card["signatures"] = [
        {
            "protected": "live-protected",
            "signature": base64.urlsafe_b64encode(
                hmac.new(b"live-secret", b"live-protected", hashlib.sha256).digest()
            ).decode("ascii").rstrip("="),
            "header": {"alg": "HS256"},
        }
    ]

    original_card_to_dict = plugin._card_to_dict
    plugin._card_to_dict = lambda _card: card
    try:
        ok_payload = _json_result(
            plugin.get_extended_agent_card(
                {
                    "agent_address": REMOTE_ADDR,
                    "token": A2A_TOKEN,
                    "verify_signature": True,
                    "signature_secret": "live-secret",
                }
            )
        )
        assert ok_payload["success"] is True, ok_payload
        assert ok_payload["signature_verified"] is True, ok_payload

        bad_payload = _json_result(
            plugin.get_extended_agent_card(
                {
                    "agent_address": REMOTE_ADDR,
                    "token": A2A_TOKEN,
                    "verify_signature": True,
                    "signature_secret": "wrong-secret",
                }
            )
        )
        assert bad_payload["success"] is False, bad_payload
    finally:
        plugin._card_to_dict = original_card_to_dict


def test_live_task_tools_and_push_notification_crud():
    plugin = _load_plugin()

    task_id = plugin._run_sync_or_async(
        lambda: _create_remote_task(plugin, REMOTE_ADDR, "Respond with only LIVE_ACK")
    )
    assert task_id, task_id

    status_payload = _json_result(
        plugin.get_task_status({"agent_address": REMOTE_ADDR, "task_id": task_id, "token": A2A_TOKEN})
    )
    assert status_payload["success"] is True, status_payload
    assert status_payload["task"]["id"] == task_id, status_payload

    list_payload = _json_result(
        plugin.list_tasks({"agent_address": REMOTE_ADDR, "page_size": 20, "token": A2A_TOKEN})
    )
    assert list_payload["success"] is True, list_payload
    assert any(task.get("id") == task_id for task in list_payload["tasks"]["tasks"]), list_payload

    config_id = f"cfg-live-{uuid.uuid4().hex[:8]}"
    create_payload = _json_result(
        plugin.create_task_push_notification_config(
            {
                "agent_address": REMOTE_ADDR,
                "task_id": task_id,
                "id": config_id,
                "url": "http://127.0.0.1:9999",
                "push_token": "live-token",
                "token": A2A_TOKEN,
                "authentication": {
                    "scheme": "bearer",
                    "credentials": "live-secret",
                },
            }
        )
    )
    assert create_payload["success"] is True, create_payload
    assert create_payload["config"]["id"] == config_id, create_payload

    get_payload = _json_result(
        plugin.get_task_push_notification_config(
            {
                "agent_address": REMOTE_ADDR,
                "task_id": task_id,
                "id": config_id,
                "token": A2A_TOKEN,
            }
        )
    )
    assert get_payload["success"] is True, get_payload
    assert get_payload["config"]["id"] == config_id, get_payload

    list_cfg_payload = _json_result(
        plugin.list_task_push_notification_configs(
            {
                "agent_address": REMOTE_ADDR,
                "task_id": task_id,
                "token": A2A_TOKEN,
            }
        )
    )
    assert list_cfg_payload["success"] is True, list_cfg_payload
    assert any(cfg.get("id") == config_id for cfg in list_cfg_payload["configs"]["configs"]), list_cfg_payload

    delete_payload = _json_result(
        plugin.delete_task_push_notification_config(
            {
                "agent_address": REMOTE_ADDR,
                "task_id": task_id,
                "id": config_id,
                "token": A2A_TOKEN,
            }
        )
    )
    assert delete_payload["success"] is True, delete_payload
    assert delete_payload["deleted"] is True, delete_payload


def test_live_send_a2a_message_returns_task_identifiers():
    plugin = _load_plugin()

    payload = _json_result(
        plugin.send_a2a_message(
            {
                "agent_address": REMOTE_ADDR,
                "task_query": "Respond with only SEND_ACK",
                "token": A2A_TOKEN,
            }
        )
    )
    assert payload["success"] is True, payload
    assert payload["task_id"], payload
    assert payload["context_id"], payload
    assert payload["message_id"], payload

    status_payload = _json_result(
        plugin.get_task_status(
            {
                "agent_address": REMOTE_ADDR,
                "task_id": payload["task_id"],
                "token": A2A_TOKEN,
            }
        )
    )
    assert status_payload["success"] is True, status_payload
    assert status_payload["task"]["id"] == payload["task_id"], status_payload


def test_live_send_a2a_message_supports_file_paths():
    plugin = _load_plugin()

    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "prompt.txt"
        path.write_text("Respond with only FILE_ACK", encoding="utf-8")
        payload = _json_result(
            plugin.send_a2a_message(
                {
                    "agent_address": REMOTE_ADDR,
                    "file_paths": [str(path)],
                    "token": A2A_TOKEN,
                }
            )
        )
    assert payload["success"] is True, payload
    assert payload["task_id"], payload


def test_live_context_reuse_preserves_multi_turn_history():
    plugin = _load_plugin()

    first_payload = _json_result(
        plugin.send_a2a_message(
            {
                "agent_address": REMOTE_ADDR,
                "task_query": "第一轮：记住暗号 kiwi-42。只回复 ACK-KIWI",
                "token": A2A_TOKEN,
            }
        )
    )
    assert first_payload["success"] is True, first_payload
    assert first_payload["context_id"], first_payload

    second_payload = _json_result(
        plugin.call_a2a_agent(
            {
                "agent_address": REMOTE_ADDR,
                "context_id": first_payload["context_id"],
                "task_query": "第二轮：我上一轮让你记住的暗号是什么？只回复暗号本身。",
                "token": A2A_TOKEN,
            }
        )
    )
    assert second_payload["success"] is True, second_payload
    assert "kiwi-42" in second_payload["response"].lower(), second_payload


def test_live_subscribe_to_task_streams_events():
    plugin = _load_plugin()

    task_id = plugin._run_sync_or_async(
        lambda: _create_remote_task(plugin, REMOTE_ADDR, "Respond with only SUBSCRIBE_ACK")
    )
    assert task_id, task_id

    subscribe_payload = _json_result(
        plugin.subscribe_to_task(
            {
                "agent_address": REMOTE_ADDR,
                "task_id": task_id,
                "timeout": 5,
                "token": A2A_TOKEN,
            }
        )
    )
    assert subscribe_payload["success"] is True, subscribe_payload
    assert subscribe_payload["task_id"] == task_id, subscribe_payload
    assert "Working..." in subscribe_payload["events"], subscribe_payload
    assert "SUBSCRIBE_ACK" in subscribe_payload["events"], subscribe_payload


def test_live_call_a2a_agent_returns_final_text():
    plugin = _load_plugin()

    payload = _json_result(
        plugin.call_a2a_agent(
            {
                "agent_address": REMOTE_ADDR,
                "task_query": "Respond with only CALL_ACK",
                "token": A2A_TOKEN,
            }
        )
    )
    assert payload["success"] is True, payload
    assert payload["agent_address"] == REMOTE_ADDR, payload
    assert "CALL_ACK" in payload["response"], payload


def test_live_call_a2a_agent_stream_returns_events():
    plugin = _load_plugin()

    payload = _json_result(
        plugin.call_a2a_agent_stream(
            {
                "agent_address": REMOTE_ADDR,
                "task_query": "Respond with only STREAM_ACK",
                "token": A2A_TOKEN,
            }
        )
    )
    assert payload["success"] is True, payload
    assert payload["task_id"], payload
    assert payload["events"], payload
    assert any("Working..." in (event.get("text") or "") for event in payload["events"]), payload
    assert "STREAM_ACK" in payload["final_response"], payload
    assert payload["artifacts"], payload


def test_live_call_a2a_agent_supports_structured_parts():
    plugin = _load_plugin()

    payload = _json_result(
        plugin.call_a2a_agent(
            {
                "agent_address": REMOTE_ADDR,
                "parts": [
                    {"text": "Respond with only STRUCT_ACK"},
                    {"data": {"source": "live"}},
                ],
                "token": A2A_TOKEN,
            }
        )
    )
    assert payload["success"] is True, payload
    assert "STRUCT_ACK" in payload["response"], payload


def test_live_push_notification_callback_receives_artifact_update():
    plugin = _load_plugin()

    with _PushCallbackServer() as callback:
        task_id = plugin._run_sync_or_async(
            lambda: _create_remote_task(plugin, REMOTE_ADDR, "Respond with only PUSH_CALLBACK_ACK")
        )
        assert task_id, task_id

        config_id = f"cfg-push-live-{uuid.uuid4().hex[:8]}"
        create_payload = _json_result(
            plugin.create_task_push_notification_config(
                {
                    "agent_address": REMOTE_ADDR,
                    "task_id": task_id,
                    "id": config_id,
                    "url": callback.url,
                    "push_token": "push-secret",
                    "token": A2A_TOKEN,
                }
            )
        )
        assert create_payload["success"] is True, create_payload

        subscribe_payload = _json_result(
            plugin.subscribe_to_task(
                {
                    "agent_address": REMOTE_ADDR,
                    "task_id": task_id,
                    "timeout": 5,
                    "token": A2A_TOKEN,
                }
            )
        )
        assert subscribe_payload["success"] is True, subscribe_payload

        events = callback.wait_for_events(minimum=1, timeout=5)
        assert events, events
        assert any(
            event["headers"].get("X-A2A-Notification-Token") == "push-secret"
            for event in events
        ), events
        decoded = [json.loads(event["body"]) for event in events]
        assert any("artifactUpdate" in event for event in decoded), decoded
        assert any(
            "PUSH_CALLBACK_ACK" in json.dumps(event, ensure_ascii=False) for event in decoded
        ), decoded


def test_live_push_notification_callback_5xx_does_not_break_task():
    plugin = _load_plugin()

    with _PushCallbackServer(status_code=503) as callback:
        task_id = plugin._run_sync_or_async(
            lambda: _create_remote_task(plugin, REMOTE_ADDR, "Respond with only PUSH_5XX_ACK")
        )
        assert task_id, task_id

        config_id = f"cfg-push-5xx-{uuid.uuid4().hex[:8]}"
        create_payload = _json_result(
            plugin.create_task_push_notification_config(
                {
                    "agent_address": REMOTE_ADDR,
                    "task_id": task_id,
                    "id": config_id,
                    "url": callback.url,
                    "push_token": "push-5xx-secret",
                    "token": A2A_TOKEN,
                }
            )
        )
        assert create_payload["success"] is True, create_payload

        subscribe_payload = _json_result(
            plugin.subscribe_to_task(
                {
                    "agent_address": REMOTE_ADDR,
                    "task_id": task_id,
                    "timeout": 5,
                    "token": A2A_TOKEN,
                }
            )
        )
        assert subscribe_payload["events"], subscribe_payload
        if subscribe_payload["success"] is True:
            assert "PUSH_5XX_ACK" in subscribe_payload["events"], subscribe_payload
        else:
            assert "timed out" in str(subscribe_payload.get("error", "")).lower(), subscribe_payload

        status_payload = _json_result(
            plugin.get_task_status(
                {
                    "agent_address": REMOTE_ADDR,
                    "task_id": task_id,
                    "token": A2A_TOKEN,
                }
            )
        )
        assert status_payload["success"] is True, status_payload
        assert status_payload["task"]["id"] == task_id, status_payload
        assert (
            status_payload["task"]["status"]["state"] == "TASK_STATE_COMPLETED"
        ), status_payload
        assert "PUSH_5XX_ACK" in json.dumps(status_payload, ensure_ascii=False), status_payload

        events = callback.wait_for_events(minimum=1, timeout=5)
        assert events, events
        assert any(
            event["headers"].get("X-A2A-Notification-Token") == "push-5xx-secret"
            for event in events
        ), events
        decoded = [json.loads(event["body"]) for event in events]
        assert any("artifactUpdate" in event for event in decoded), decoded
        assert any(
            "PUSH_5XX_ACK" in json.dumps(event, ensure_ascii=False) for event in decoded
        ), decoded


def test_live_push_notification_callback_unreachable_does_not_break_task():
    plugin = _load_plugin()

    task_id = plugin._run_sync_or_async(
        lambda: _create_remote_task(plugin, REMOTE_ADDR, "Respond with only PUSH_UNREACHABLE_ACK")
    )
    assert task_id, task_id

    config_id = f"cfg-push-unreachable-{uuid.uuid4().hex[:8]}"
    create_payload = _json_result(
        plugin.create_task_push_notification_config(
            {
                "agent_address": REMOTE_ADDR,
                "task_id": task_id,
                "id": config_id,
                "url": "http://127.0.0.1:9/callback",
                "push_token": "push-unreachable-secret",
                "token": A2A_TOKEN,
            }
        )
    )
    assert create_payload["success"] is True, create_payload

    subscribe_payload = _json_result(
        plugin.subscribe_to_task(
            {
                "agent_address": REMOTE_ADDR,
                "task_id": task_id,
                "timeout": 5,
                "token": A2A_TOKEN,
            }
        )
    )
    assert subscribe_payload["events"], subscribe_payload
    if subscribe_payload["success"] is True:
        assert "PUSH_UNREACHABLE_ACK" in subscribe_payload["events"], subscribe_payload
    else:
        assert "timed out" in str(subscribe_payload.get("error", "")).lower(), subscribe_payload

    status_payload = _json_result(
        plugin.get_task_status(
            {
                "agent_address": REMOTE_ADDR,
                "task_id": task_id,
                "token": A2A_TOKEN,
            }
        )
    )
    assert status_payload["success"] is True, status_payload
    assert status_payload["task"]["id"] == task_id, status_payload
    assert (
        status_payload["task"]["status"]["state"] == "TASK_STATE_COMPLETED"
    ), status_payload
    assert "PUSH_UNREACHABLE_ACK" in json.dumps(status_payload, ensure_ascii=False), status_payload


def test_live_cancel_task_on_temporary_slow_server():
    plugin = _load_plugin()

    with _TemporarySlowA2AServer() as slow_server:
        task_id = plugin._run_sync_or_async(
            lambda: _create_remote_task(plugin, slow_server.url, "Respond slowly")
        )
        assert task_id, task_id

        cancel_payload = _json_result(
            plugin.cancel_task(
                {
                    "agent_address": slow_server.url,
                    "task_id": task_id,
                }
            )
        )
        assert cancel_payload["success"] is True, cancel_payload
        assert cancel_payload["task"]["id"] == task_id, cancel_payload
        assert "canceled" in json.dumps(cancel_payload, ensure_ascii=False).lower(), cancel_payload
        assert slow_server.cancelled is True


def test_live_agent_cards_are_reachable_over_http():
    for agent_address in (DEFAULT_ADDR, REMOTE_ADDR):
        response = httpx.get(
            f"{agent_address}/.well-known/agent-card.json",
            timeout=10,
            trust_env=False,
        )
        response.raise_for_status()
        payload = response.json()
        assert payload["capabilities"]["pushNotifications"] is True, payload
