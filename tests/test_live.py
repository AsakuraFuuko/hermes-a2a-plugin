from __future__ import annotations

import contextlib
import http.server
import importlib.util
import json
import os
import socketserver
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx
import pytest


LIVE = os.environ.get("HERMES_A2A_LIVE_TESTS") == "1"
DEFAULT_ADDR = os.environ.get("HERMES_A2A_DEFAULT_ADDR", "http://127.0.0.1:18802").rstrip("/")
REMOTE_ADDR = os.environ.get("HERMES_A2A_REMOTE_ADDR", "http://127.0.0.1:18803").rstrip("/")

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
    def __init__(self) -> None:
        self._events: list[dict] = []
        self._server = _ReusableTCPServer(("127.0.0.1", 0), self._build_handler())
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/callback"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def _build_handler(self):
        events = self._events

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
                self.send_response(204)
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


async def _create_remote_task(plugin, agent_address: str, task_query: str) -> str:
    httpx_client, client = await plugin._build_outbound_client(agent_address, "")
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


def test_live_task_tools_and_push_notification_crud():
    plugin = _load_plugin()

    task_id = plugin._run_sync_or_async(
        lambda: _create_remote_task(plugin, REMOTE_ADDR, "Respond with only LIVE_ACK")
    )
    assert task_id, task_id

    status_payload = _json_result(
        plugin.get_task_status({"agent_address": REMOTE_ADDR, "task_id": task_id})
    )
    assert status_payload["success"] is True, status_payload
    assert status_payload["task"]["id"] == task_id, status_payload

    list_payload = _json_result(
        plugin.list_tasks({"agent_address": REMOTE_ADDR, "page_size": 20})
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
            }
        )
    )
    assert delete_payload["success"] is True, delete_payload
    assert delete_payload["deleted"] is True, delete_payload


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
            }
        )
    )
    assert payload["success"] is True, payload
    assert payload["agent_address"] == REMOTE_ADDR, payload
    assert "CALL_ACK" in payload["response"], payload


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
