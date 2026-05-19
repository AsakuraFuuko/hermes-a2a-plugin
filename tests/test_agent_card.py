"""Tests for A2A Agent Card normalization helpers."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.core.agent_card import (
    detect_protocol_version,
    extract_primary_endpoint,
    normalize_agent_card,
)
from a2a.tools.a2a_tools import _resolve_jsonrpc_endpoint
from a2a.tools.a2a_tools import _build_send_payload
from a2a.tools.a2a_tools import _build_task_get_payload_for_version
from a2a.tools.a2a_tools import _build_tasks_list_payload_for_version
from a2a.tools.a2a_tools import _extract_response_text
from a2a.tools.a2a_tools import _request_headers


def test_normalize_agent_card_v03_shape():
    card = {
        "protocolVersion": "0.3.0",
        "name": "Hermes",
        "description": "legacy",
        "url": "http://127.0.0.1:18802/a2a/jsonrpc",
        "version": "1.0",
        "skills": [{"id": "chat", "name": "chat"}],
        "capabilities": {"streaming": True, "pushNotifications": False},
    }

    normalized = normalize_agent_card(card)

    assert detect_protocol_version(card) == "0.3.0"
    assert extract_primary_endpoint(card) == "http://127.0.0.1:18802/a2a/jsonrpc"
    assert normalized["protocol_version"] == "0.3.0"
    assert normalized["url"] == "http://127.0.0.1:18802/a2a/jsonrpc"
    assert normalized["streaming"] is True
    assert normalized["push_notifications"] is False
    assert normalized["interfaces"][0]["transport"] == "JSONRPC"


def test_normalize_agent_card_v10_supported_interfaces_shape():
    card = {
        "name": "Hermes",
        "description": "v1 card",
        "version": "2.0",
        "skills": [{"id": "chat", "name": "chat"}],
        "capabilities": {
            "streaming": True,
            "pushNotifications": True,
            "extendedAgentCard": False,
        },
        "supportedInterfaces": [
            {
                "url": "http://127.0.0.1:18802/a2a/jsonrpc",
                "transport": "JSONRPC",
                "protocolVersion": "1.0.0",
            },
            {
                "url": "http://127.0.0.1:18802/a2a/sse",
                "transport": "SSE",
                "protocolVersion": "1.0.0",
            },
        ],
    }

    normalized = normalize_agent_card(card)

    assert detect_protocol_version(card) == "1.0.0"
    assert extract_primary_endpoint(card) == "http://127.0.0.1:18802/a2a/jsonrpc"
    assert normalized["protocol_version"] == "1.0.0"
    assert normalized["url"] == "http://127.0.0.1:18802/a2a/jsonrpc"
    assert normalized["push_notifications"] is True
    assert len(normalized["interfaces"]) == 2
    assert normalized["interfaces"][1]["transport"] == "SSE"


def test_detect_protocol_version_prefers_supported_interfaces_over_compat_top_level():
    card = {
        "protocolVersion": "0.3.0",
        "url": "http://127.0.0.1:18802/a2a/jsonrpc",
        "supportedInterfaces": [
            {
                "url": "http://127.0.0.1:18802/a2a/jsonrpc",
                "transport": "JSONRPC",
                "protocolVersion": "1.0.0",
            },
            {
                "url": "http://127.0.0.1:18802/a2a/jsonrpc",
                "transport": "JSONRPC",
                "protocolVersion": "0.3.0",
            },
        ],
    }

    assert detect_protocol_version(card) == "1.0.0"


def test_resolve_jsonrpc_endpoint_prefers_card_url():
    card = {
        "supportedInterfaces": [
            {
                "url": "http://127.0.0.1:18802/rpc",
                "transport": "JSONRPC",
                "protocolVersion": "1.0.0",
            }
        ]
    }

    assert _resolve_jsonrpc_endpoint("http://127.0.0.1:18802", card) == "http://127.0.0.1:18802/rpc"


def test_resolve_jsonrpc_endpoint_falls_back_to_legacy_suffix():
    assert _resolve_jsonrpc_endpoint("http://127.0.0.1:18802") == "http://127.0.0.1:18802/a2a/jsonrpc"
    assert _resolve_jsonrpc_endpoint("http://127.0.0.1:18802/a2a/jsonrpc") == "http://127.0.0.1:18802/a2a/jsonrpc"


def test_build_send_payload_v03_shape():
    payload = _build_send_payload("ping", "ctx-1", "0.3.0")

    assert payload["method"] == "message/send"
    assert payload["params"]["message"]["role"] == "user"
    assert payload["params"]["message"]["parts"][0]["kind"] == "text"
    assert payload["params"]["message"]["parts"][0]["text"] == "ping"
    assert payload["params"]["message"]["contextId"] == "ctx-1"


def test_build_send_payload_v10_shape():
    payload = _build_send_payload("ping", "ctx-1", "1.0.0")

    assert payload["method"] == "SendMessage"
    assert payload["params"]["message"]["role"] == "ROLE_USER"
    assert payload["params"]["message"]["parts"][0]["text"] == "ping"
    assert "kind" not in payload["params"]["message"]["parts"][0]
    assert payload["params"]["message"]["contextId"] == "ctx-1"


def test_build_task_get_payload_v10_shape():
    payload = _build_task_get_payload_for_version("task-1", "1.0.0")

    assert payload["method"] == "GetTask"
    assert payload["params"]["id"] == "task-1"


def test_build_tasks_list_payload_v10_shape():
    payload = _build_tasks_list_payload_for_version("ctx-1", "1.0.0")

    assert payload["method"] == "ListTasks"
    assert payload["params"]["contextId"] == "ctx-1"


def test_request_headers_include_a2a_version_for_v1():
    headers = _request_headers("secret", "1.0.0")

    assert headers["Authorization"] == "Bearer secret"
    assert headers["A2A-Version"] == "1.0"


def test_request_headers_omit_a2a_version_when_unknown():
    headers = _request_headers("", "")

    assert "Authorization" not in headers
    assert "A2A-Version" not in headers


def test_extract_response_text_v03_shape():
    response = {
        "jsonrpc": "2.0",
        "id": "req-1",
        "result": {
            "status": {
                "state": "completed",
                "message": {
                    "parts": [
                        {"kind": "text", "text": "pong from v03"},
                    ]
                },
            }
        },
    }

    assert _extract_response_text(response) == "pong from v03"


def test_extract_response_text_v10_like_shape():
    response = {
        "jsonrpc": "2.0",
        "id": "req-1",
        "result": {
            "status": {
                "state": "completed",
                "message": {
                    "parts": [
                        {"text": "pong from v10"},
                    ]
                },
            }
        },
    }

    assert _extract_response_text(response) == "pong from v10"


def test_extract_response_text_v10_wrapped_task_shape():
    response = {
        "jsonrpc": "2.0",
        "id": "req-1",
        "result": {
            "task": {
                "id": "task-1",
                "status": {
                    "state": "completed",
                    "message": {
                        "parts": [
                            {"text": "pong from wrapped task"},
                        ]
                    },
                },
            }
        },
    }

    assert _extract_response_text(response) == "pong from wrapped task"


def test_extract_response_text_v10_wrapped_message_shape():
    response = {
        "jsonrpc": "2.0",
        "id": "req-1",
        "result": {
            "message": {
                "parts": [
                    {"text": "pong from wrapped message"},
                ]
            }
        },
    }

    assert _extract_response_text(response) == "pong from wrapped message"
