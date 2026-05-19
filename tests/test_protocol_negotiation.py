"""Tests for A2A protocol-version negotiation and fallback behavior."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.tools import a2a_tools
from a2a.core.protocol_compat import rewrite_jsonrpc_method_aliases


class _MockResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload
        self.text = str(payload)

    def json(self):
        return self._payload


class _RecordingClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, endpoint, json=None, headers=None):
        self.calls.append(
            {
                "endpoint": endpoint,
                "json": json,
                "headers": headers or {},
            }
        )
        return self.responses.pop(0)

    def stream(self, method, endpoint, json=None, headers=None):
        self.calls.append(
            {
                "endpoint": endpoint,
                "json": json,
                "headers": headers or {},
                "stream": True,
            }
        )
        return self.responses.pop(0)


class _MockStreamResponse:
    def __init__(self, status_code, lines):
        self.status_code = status_code
        self._lines = lines
        self.text = ""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def iter_lines(self):
        yield from self._lines


def test_v1_send_falls_back_to_legacy_method(monkeypatch):
    client = _RecordingClient(
        [
            _MockResponse(200, {"jsonrpc": "2.0", "id": "1", "error": {"code": -32601, "message": "Method not found"}}),
            _MockResponse(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": "1",
                    "result": {
                        "status": {
                            "state": "completed",
                            "message": {"parts": [{"text": "fallback ok"}]},
                        }
                    },
                },
            ),
        ]
    )
    monkeypatch.setattr(a2a_tools, "_get_http_client", lambda: client)

    result = a2a_tools._run_async(
        a2a_tools._a2a_call("http://127.0.0.1:18802", "ping", "", "ctx-1", "1.0.0")
    )

    assert result == "fallback ok"
    assert client.calls[0]["json"]["method"] == "SendMessage"
    assert client.calls[1]["json"]["method"] == "message/send"
    assert client.calls[0]["headers"]["A2A-Version"] == "1.0"


def test_v1_get_task_falls_back_to_legacy_method(monkeypatch):
    client = _RecordingClient(
        [
            _MockResponse(200, {"jsonrpc": "2.0", "id": "1", "error": {"code": -32601, "message": "Method not found"}}),
            _MockResponse(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": "1",
                    "result": {
                        "id": "task-1",
                        "status": {"state": "completed"},
                    },
                },
            ),
        ]
    )
    monkeypatch.setattr(a2a_tools, "_get_http_client", lambda: client)

    result = a2a_tools._run_async(
        a2a_tools._get_task_status("http://127.0.0.1:18802", "task-1", "", "1.0.0")
    )

    assert result["id"] == "task-1"
    assert client.calls[0]["json"]["method"] == "GetTask"
    assert client.calls[1]["json"]["method"] == "tasks/get"


def test_v1_send_falls_back_to_streaming_when_task_has_no_text(monkeypatch):
    client = _RecordingClient(
        [
            _MockResponse(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": "1",
                    "result": {
                        "task": {
                            "id": "task-1",
                            "contextId": "ctx-1",
                            "status": {"state": "TASK_STATE_COMPLETED"},
                        }
                    },
                },
            ),
            _MockStreamResponse(
                200,
                [
                    'data: {"jsonrpc":"2.0","id":"1","result":{"artifactUpdate":{"artifact":{"parts":[{"text":"stream fallback ok"}]}}}}',
                    "",
                ],
            ),
        ]
    )
    monkeypatch.setattr(a2a_tools, "_get_http_client", lambda: client)

    result = a2a_tools._run_async(
        a2a_tools._a2a_call("http://127.0.0.1:18802", "ping", "", "ctx-1", "1.0.0")
    )

    assert result == "stream fallback ok"
    assert client.calls[0]["json"]["method"] == "SendMessage"
    assert client.calls[1]["json"]["method"] == "SendStreamingMessage"


def test_v1_list_tasks_falls_back_to_legacy_method(monkeypatch):
    client = _RecordingClient(
        [
            _MockResponse(200, {"jsonrpc": "2.0", "id": "1", "error": {"code": -32601, "message": "Method not found"}}),
            _MockResponse(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": "1",
                    "result": [{"id": "task-1"}, {"id": "task-2"}],
                },
            ),
        ]
    )
    monkeypatch.setattr(a2a_tools, "_get_http_client", lambda: client)

    result = a2a_tools._run_async(
        a2a_tools._list_tasks("http://127.0.0.1:18802", "", "ctx-1", "1.0.0")
    )

    assert len(result) == 2
    assert client.calls[0]["json"]["method"] == "ListTasks"
    assert client.calls[1]["json"]["method"] == "tasks/list"


def test_server_method_alias_rewrite_for_send_message():
    body, original, rewritten = rewrite_jsonrpc_method_aliases(
        b'{"jsonrpc":"2.0","id":"1","method":"SendMessage","params":{"message":{}}}'
    )

    assert original == "SendMessage"
    assert rewritten == "message/send"
    assert b'"method":"message/send"' in body
