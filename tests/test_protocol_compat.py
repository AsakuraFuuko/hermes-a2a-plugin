"""Tests for server-side protocol compatibility helpers."""

from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.core.protocol_compat import (
    annotate_audit_metadata,
    rewrite_jsonrpc_method_aliases,
    wrap_latest_jsonrpc_result,
    wrap_latest_stream_result,
)


def test_rewrite_jsonrpc_method_aliases_keeps_legacy_method():
    raw, original, rewritten = rewrite_jsonrpc_method_aliases(
        b'{"jsonrpc":"2.0","id":"1","method":"message/send","params":{}}'
    )

    assert raw == b'{"jsonrpc":"2.0","id":"1","method":"message/send","params":{}}'
    assert original == "message/send"
    assert rewritten == "message/send"


def test_rewrite_jsonrpc_method_aliases_rewrites_pascal_case():
    raw, original, rewritten = rewrite_jsonrpc_method_aliases(
        b'{"jsonrpc":"2.0","id":"1","method":"GetTask","params":{"id":"task-1"}}'
    )

    assert original == "GetTask"
    assert rewritten == "tasks/get"
    assert b'"method":"tasks/get"' in raw


def test_rewrite_jsonrpc_method_aliases_produces_parseable_json():
    raw, _, _ = rewrite_jsonrpc_method_aliases(
        b'{"jsonrpc":"2.0","id":"1","method":"SendMessage","params":{"message":{}}}'
    )

    payload = json.loads(raw.decode("utf-8"))
    assert payload["method"] == "message/send"


def test_annotate_audit_metadata_marks_alias_mapping():
    metadata = annotate_audit_metadata({"method": "SendMessage"})

    assert metadata["protocol_method_alias"] == "message/send"


def test_wrap_latest_jsonrpc_result_wraps_send_message_task():
    payload = {
        "jsonrpc": "2.0",
        "id": "1",
        "result": {
            "id": "task-1",
            "kind": "task",
            "status": {"state": "completed"},
        },
    }

    wrapped = wrap_latest_jsonrpc_result(payload, "SendMessage")

    assert wrapped["result"]["task"]["id"] == "task-1"


def test_wrap_latest_jsonrpc_result_wraps_list_tasks():
    payload = {
        "jsonrpc": "2.0",
        "id": "1",
        "result": [
            {"id": "task-1"},
            {"id": "task-2"},
        ],
    }

    wrapped = wrap_latest_jsonrpc_result(payload, "ListTasks")

    assert wrapped["result"]["tasks"][0]["id"] == "task-1"
    assert wrapped["result"]["nextPageToken"] == ""


def test_wrap_latest_stream_result_wraps_status_update():
    payload = {
        "jsonrpc": "2.0",
        "id": "1",
        "result": {
            "kind": "status-update",
            "status": {"state": "working"},
        },
    }

    wrapped = wrap_latest_stream_result(payload, "SendStreamingMessage")

    assert wrapped["result"]["statusUpdate"]["kind"] == "status-update"


def test_wrap_latest_stream_result_wraps_final_task():
    payload = {
        "jsonrpc": "2.0",
        "id": "1",
        "result": {
            "kind": "task",
            "id": "task-1",
            "status": {"state": "completed"},
        },
    }

    wrapped = wrap_latest_stream_result(payload, "SubscribeToTask")

    assert wrapped["result"]["task"]["id"] == "task-1"


def test_rewrite_jsonrpc_method_aliases_normalizes_v1_role_enum():
    raw, original, rewritten = rewrite_jsonrpc_method_aliases(
        b'{"jsonrpc":"2.0","id":"1","method":"SendMessage","params":{"message":{"role":"ROLE_USER","parts":[{"text":"hi"}]}}}'
    )

    payload = json.loads(raw.decode("utf-8"))
    assert original == "SendMessage"
    assert rewritten == "message/send"
    assert payload["params"]["message"]["role"] == "user"
