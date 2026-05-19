"""Real protocol regression tests against a running Hermes A2A server."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any

import pytest


BASE_URL = os.getenv("HERMES_A2A_TEST_BASE_URL", "http://127.0.0.1:18802")
JSONRPC_URL = f"{BASE_URL}/a2a/jsonrpc"
HEALTH_URL = f"{BASE_URL}/health"
TOKEN = os.getenv("HERMES_A2A_TOKEN", "")


@pytest.fixture(scope="module")
def auth_headers() -> dict[str, str]:
    if not TOKEN:
        pytest.skip("HERMES_A2A_TOKEN not set; skipping real protocol integration tests")
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {TOKEN}",
    }


@pytest.fixture(scope="module", autouse=True)
def ensure_server_ready(auth_headers: dict[str, str]) -> None:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # pragma: no cover - skip path depends on runtime env
        pytest.skip(f"Hermes A2A server not reachable: {exc}")

    if data.get("status") != "ok":
        pytest.skip(f"Hermes A2A server unhealthy: {data}")


@pytest.fixture(scope="module")
def agent_card() -> dict[str, Any]:
    url = f"{BASE_URL}/.well-known/agent-card.json"
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _post_jsonrpc(payload: dict[str, Any], headers: dict[str, str], *, stream: bool = False):
    req = urllib.request.Request(
        JSONRPC_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            status = resp.status
            if stream:
                events = []
                while True:
                    line = resp.readline()
                    if not line:
                        break
                    line = line.decode("utf-8", "replace").strip()
                    if line.startswith("data: "):
                        events.append(json.loads(line[6:]))
                return status, events
            return status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(body)
        except Exception:
            parsed = {"raw": body}
        return exc.code, parsed


def _v1_headers(auth_headers: dict[str, str]) -> dict[str, str]:
    headers = dict(auth_headers)
    headers["A2A-Version"] = "1.0"
    return headers


def _normalize_text(value: str) -> str:
    return str(value).strip().rstrip("。.!?").lower()


@pytest.mark.integration
def test_agent_card_advertises_v1_protocol(agent_card: dict[str, Any]):
    assert agent_card["protocolVersion"] == "1.0.0"
    assert agent_card["supportsAuthenticatedExtendedCard"] is True
    assert agent_card["url"].endswith("/a2a/jsonrpc")
    assert any(
        iface.get("transport") == "JSONRPC"
        for iface in agent_card.get("additionalInterfaces", [])
    )


@pytest.mark.integration
def test_v1_send_message_and_get_task(auth_headers: dict[str, str]):
    send_payload = {
        "jsonrpc": "2.0",
        "id": "it-v1-send-1",
        "method": "SendMessage",
        "params": {
            "message": {
                "messageId": "it-v1-msg-send-1",
                "role": "ROLE_USER",
                "parts": [{"text": "请只回复：A2A v1 send ok"}],
            }
        },
    }

    status, response = _post_jsonrpc(send_payload, _v1_headers(auth_headers))

    assert status == 200
    result = response["result"]["task"]
    assert result["kind"] == "task"
    assert result["status"]["state"] == "completed"
    assert result["status"]["message"]["parts"][-1]["text"] == "A2A v1 send ok"

    task_id = result["id"]
    get_payload = {
        "jsonrpc": "2.0",
        "id": "it-v1-get-1",
        "method": "GetTask",
        "params": {"id": task_id},
    }
    get_status, get_response = _post_jsonrpc(get_payload, _v1_headers(auth_headers))

    assert get_status == 200
    task = get_response["result"]["task"]
    assert task["id"] == task_id
    assert task["status"]["state"] == "completed"


@pytest.mark.integration
def test_v1_list_tasks_returns_wrapped_tasks(auth_headers: dict[str, str]):
    send_payloads = [
        {
            "jsonrpc": "2.0",
            "id": "it-v1-list-send-1",
            "method": "SendMessage",
            "params": {
                "message": {
                    "messageId": "it-v1-list-msg-1",
                    "role": "ROLE_USER",
                    "parts": [{"text": "请只回复：list task one"}],
                }
            },
        },
        {
            "jsonrpc": "2.0",
            "id": "it-v1-list-send-2",
            "method": "SendMessage",
            "params": {
                "message": {
                    "messageId": "it-v1-list-msg-2",
                    "role": "ROLE_USER",
                    "parts": [{"text": "请只回复：list task two"}],
                }
            },
        },
    ]

    created: list[dict[str, Any]] = []
    for payload in send_payloads:
        status, response = _post_jsonrpc(payload, _v1_headers(auth_headers))
        assert status == 200
        created.append(response["result"]["task"])

    list_payload = {
        "jsonrpc": "2.0",
        "id": "it-v1-list-1",
        "method": "ListTasks",
        "params": {},
    }
    list_status, list_response = _post_jsonrpc(list_payload, _v1_headers(auth_headers))

    assert list_status == 200
    listed = list_response["result"]["tasks"]
    listed_ids = {task["id"] for task in listed}
    assert created[0]["id"] in listed_ids
    assert created[1]["id"] in listed_ids
    assert list_response["result"]["nextPageToken"] == ""

    filtered_payload = {
        "jsonrpc": "2.0",
        "id": "it-v1-list-ctx-1",
        "method": "ListTasks",
        "params": {"contextId": created[0]["contextId"]},
    }
    filtered_status, filtered_response = _post_jsonrpc(
        filtered_payload, _v1_headers(auth_headers)
    )

    assert filtered_status == 200
    filtered_tasks = filtered_response["result"]["tasks"]
    assert filtered_tasks
    assert all(task["contextId"] == created[0]["contextId"] for task in filtered_tasks)
    assert any(task["id"] == created[0]["id"] for task in filtered_tasks)


@pytest.mark.integration
def test_message_send_and_tasks_get(auth_headers: dict[str, str]):
    send_payload = {
        "jsonrpc": "2.0",
        "id": "it-send-1",
        "method": "message/send",
        "params": {
            "message": {
                "messageId": "it-msg-send-1",
                "role": "user",
                "parts": [{"type": "text", "text": "请只回复：A2A regression ok"}],
            }
        },
    }

    status, response = _post_jsonrpc(send_payload, auth_headers)

    assert status == 200
    result = response["result"]
    assert result["kind"] == "task"
    assert result["status"]["state"] == "completed"
    assert result["status"]["message"]["parts"][-1]["text"] == "A2A regression ok"
    assert result["history"][-1]["parts"][-1]["text"] == "A2A regression ok"

    task_id = result["id"]
    get_payload = {
        "jsonrpc": "2.0",
        "id": "it-get-1",
        "method": "tasks/get",
        "params": {"id": task_id},
    }
    get_status, get_response = _post_jsonrpc(get_payload, auth_headers)

    assert get_status == 200
    assert get_response["result"]["id"] == task_id
    assert get_response["result"]["status"]["state"] == "completed"


@pytest.mark.integration
def test_tasks_cancel_and_resubscribe_terminal_task_errors(auth_headers: dict[str, str]):
    send_payload = {
        "jsonrpc": "2.0",
        "id": "it-send-2",
        "method": "message/send",
        "params": {
            "message": {
                "messageId": "it-msg-send-2",
                "role": "user",
                "parts": [{"type": "text", "text": "请只回复：terminal task"}],
            }
        },
    }
    status, response = _post_jsonrpc(send_payload, auth_headers)
    assert status == 200

    task_id = response["result"]["id"]
    context_id = response["result"]["contextId"]

    cancel_payload = {
        "jsonrpc": "2.0",
        "id": "it-cancel-1",
        "method": "tasks/cancel",
        "params": {"id": task_id},
    }
    cancel_status, cancel_response = _post_jsonrpc(cancel_payload, auth_headers)
    assert cancel_status == 200
    assert cancel_response["error"]["code"] == -32002
    assert "cannot be canceled" in cancel_response["error"]["message"]

    resub_payload = {
        "jsonrpc": "2.0",
        "id": "it-resub-1",
        "method": "tasks/resubscribe",
        "params": {"id": task_id, "contextId": context_id},
    }
    resub_status, resub_events = _post_jsonrpc(resub_payload, auth_headers, stream=True)
    assert resub_status == 200
    assert resub_events[0]["error"]["code"] == -32602
    assert "terminal state" in resub_events[0]["error"]["message"]


@pytest.mark.integration
def test_message_stream_returns_working_artifacts_and_completed_task(auth_headers: dict[str, str]):
    stream_payload = {
        "jsonrpc": "2.0",
        "id": "it-stream-1",
        "method": "message/stream",
        "params": {
            "message": {
                "messageId": "it-msg-stream-1",
                "role": "user",
                "parts": [{"type": "text", "text": "请简单回复一句：stream regression ok"}],
            }
        },
    }

    status, events = _post_jsonrpc(stream_payload, auth_headers, stream=True)

    assert status == 200
    assert len(events) >= 2

    first = events[0]["result"]
    assert first["kind"] == "status-update"
    assert first["status"]["state"] == "working"

    artifact_events = [e["result"] for e in events if e.get("result", {}).get("kind") == "artifact-update"]
    assert artifact_events, f"expected artifact-update events, got: {events}"

    final_task = events[-1]["result"]
    assert final_task["kind"] == "task"
    assert final_task["status"]["state"] == "completed"
    assert final_task["status"]["message"]["parts"][-1]["text"] == "stream regression ok"
    assert final_task["history"][-1]["parts"][-1]["text"] == "stream regression ok"


@pytest.mark.integration
def test_v1_send_streaming_message_wraps_status_and_task(auth_headers: dict[str, str]):
    stream_payload = {
        "jsonrpc": "2.0",
        "id": "it-v1-stream-1",
        "method": "SendStreamingMessage",
        "params": {
            "message": {
                "messageId": "it-v1-msg-stream-1",
                "role": "ROLE_USER",
                "parts": [{"text": "请简单回复一句：stream v1 ok"}],
            }
        },
    }

    status, events = _post_jsonrpc(stream_payload, _v1_headers(auth_headers), stream=True)

    assert status == 200
    assert len(events) >= 2

    first = events[0]["result"]["statusUpdate"]
    assert first["kind"] == "status-update"
    assert first["status"]["state"] == "working"

    artifact_events = [
        e["result"]["artifactUpdate"]
        for e in events
        if isinstance(e.get("result"), dict) and "artifactUpdate" in e["result"]
    ]
    assert artifact_events

    final_task = events[-1]["result"]["task"]
    assert final_task["status"]["state"] == "completed"
    final_text = final_task["status"]["message"]["parts"][-1]["text"]
    assert isinstance(final_text, str)
    assert final_text.strip()


@pytest.mark.integration
def test_v1_subscribe_to_task_terminal_errors(auth_headers: dict[str, str]):
    send_payload = {
        "jsonrpc": "2.0",
        "id": "it-v1-send-2",
        "method": "SendMessage",
        "params": {
            "message": {
                "messageId": "it-v1-msg-send-2",
                "role": "ROLE_USER",
                "parts": [{"text": "请只回复：terminal v1 task"}],
            }
        },
    }

    status, response = _post_jsonrpc(send_payload, _v1_headers(auth_headers))
    assert status == 200

    task_id = response["result"]["task"]["id"]
    context_id = response["result"]["task"]["contextId"]
    resub_payload = {
        "jsonrpc": "2.0",
        "id": "it-v1-resub-1",
        "method": "SubscribeToTask",
        "params": {"id": task_id, "contextId": context_id},
    }

    resub_status, resub_events = _post_jsonrpc(
        resub_payload, _v1_headers(auth_headers), stream=True
    )

    assert resub_status == 200
    assert resub_events[0]["error"]["code"] == -32602
    assert "terminal state" in resub_events[0]["error"]["message"]


@pytest.mark.integration
def test_v1_cancel_task_terminal_errors(auth_headers: dict[str, str]):
    send_payload = {
        "jsonrpc": "2.0",
        "id": "it-v1-send-cancel-1",
        "method": "SendMessage",
        "params": {
            "message": {
                "messageId": "it-v1-msg-cancel-1",
                "role": "ROLE_USER",
                "parts": [{"text": "请只回复：cancel v1 task"}],
            }
        },
    }

    status, response = _post_jsonrpc(send_payload, _v1_headers(auth_headers))
    assert status == 200

    task_id = response["result"]["task"]["id"]
    cancel_payload = {
        "jsonrpc": "2.0",
        "id": "it-v1-cancel-1",
        "method": "CancelTask",
        "params": {"id": task_id},
    }

    cancel_status, cancel_response = _post_jsonrpc(
        cancel_payload, _v1_headers(auth_headers)
    )

    assert cancel_status == 200
    assert cancel_response["error"]["code"] in (-32002, -32602)
    assert "cannot be canceled" in cancel_response["error"]["message"].lower()


@pytest.mark.integration
def test_push_notification_config_reports_unsupported(auth_headers: dict[str, str]):
    seed_payload = {
        "jsonrpc": "2.0",
        "id": "it-send-push-1",
        "method": "message/send",
        "params": {
            "message": {
                "messageId": "it-msg-push-1",
                "role": "user",
                "parts": [{"type": "text", "text": "请只回复：push unsupported"}],
            }
        },
    }
    status, seed_response = _post_jsonrpc(seed_payload, auth_headers)
    assert status == 200
    task_id = seed_response["result"]["id"]

    payload = {
        "jsonrpc": "2.0",
        "id": "it-push-1",
        "method": "tasks/pushNotificationConfig/list",
        "params": {"id": task_id},
    }

    status, response = _post_jsonrpc(payload, auth_headers)

    assert status == 200
    assert response["error"]["code"] in (-32601, -32004, -32000)
    assert "not supported" in response["error"]["message"].lower()


@pytest.mark.integration
def test_v1_list_task_push_notification_configs_reports_unsupported(
    auth_headers: dict[str, str]
):
    seed_payload = {
        "jsonrpc": "2.0",
        "id": "it-v1-send-push-1",
        "method": "SendMessage",
        "params": {
            "message": {
                "messageId": "it-v1-msg-push-1",
                "role": "ROLE_USER",
                "parts": [{"text": "请只回复：push unsupported v1"}],
            }
        },
    }
    status, seed_response = _post_jsonrpc(seed_payload, _v1_headers(auth_headers))
    assert status == 200
    task_id = seed_response["result"]["task"]["id"]

    payload = {
        "jsonrpc": "2.0",
        "id": "it-v1-push-list-1",
        "method": "ListTaskPushNotificationConfigs",
        "params": {"id": task_id},
    }

    list_status, list_response = _post_jsonrpc(payload, _v1_headers(auth_headers))

    assert list_status == 200
    assert list_response["error"]["code"] in (-32601, -32004, -32000)
    assert "not supported" in list_response["error"]["message"].lower()


@pytest.mark.integration
def test_v1_get_extended_agent_card_returns_card(auth_headers: dict[str, str]):
    payload = {
        "jsonrpc": "2.0",
        "id": "it-v1-ext-card-1",
        "method": "GetExtendedAgentCard",
    }

    status, response = _post_jsonrpc(payload, _v1_headers(auth_headers))

    assert status == 200
    card = response["result"]
    assert card["protocolVersion"] == "1.0.0"
    assert card["supportsAuthenticatedExtendedCard"] is True
    assert card["url"].endswith("/a2a/jsonrpc")
