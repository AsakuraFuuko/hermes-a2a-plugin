"""Protocol compatibility helpers for A2A version migration."""

from __future__ import annotations

import json
from typing import Any


LATEST_TO_LEGACY_JSONRPC_METHODS: dict[str, str] = {
    "SendMessage": "message/send",
    "SendStreamingMessage": "message/stream",
    "GetTask": "tasks/get",
    "ListTasks": "tasks/list",
    "CancelTask": "tasks/cancel",
    "SubscribeToTask": "tasks/resubscribe",
    "CreateTaskPushNotificationConfig": "tasks/pushNotificationConfig/set",
    "GetTaskPushNotificationConfig": "tasks/pushNotificationConfig/get",
    "ListTaskPushNotificationConfigs": "tasks/pushNotificationConfig/list",
    "DeleteTaskPushNotificationConfig": "tasks/pushNotificationConfig/delete",
    "GetExtendedAgentCard": "agent/getAuthenticatedExtendedCard",
}

LEGACY_TO_LATEST_JSONRPC_METHODS: dict[str, str] = {
    legacy: latest for latest, legacy in LATEST_TO_LEGACY_JSONRPC_METHODS.items()
}


def rewrite_jsonrpc_method_aliases(raw_body: bytes) -> tuple[bytes, str | None, str | None]:
    """Rewrite latest-spec JSON-RPC method names to legacy local SDK names."""
    if not raw_body:
        return raw_body, None, None

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception:
        return raw_body, None, None

    if not isinstance(payload, dict):
        return raw_body, None, None

    original_method = payload.get("method")
    if not isinstance(original_method, str):
        return raw_body, None, None

    rewritten_method = LATEST_TO_LEGACY_JSONRPC_METHODS.get(original_method)
    if not rewritten_method or rewritten_method == original_method:
        return raw_body, original_method, original_method

    payload["method"] = rewritten_method
    return (
        json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        original_method,
        rewritten_method,
    )


def annotate_audit_metadata(payload: dict[str, Any]) -> dict[str, Any]:
    """Return audit metadata for protocol compatibility observations."""
    metadata: dict[str, Any] = {}
    method = payload.get("method")
    if isinstance(method, str):
        rewritten_method = LATEST_TO_LEGACY_JSONRPC_METHODS.get(method)
        if rewritten_method and rewritten_method != method:
            metadata["protocol_method_alias"] = rewritten_method
    return metadata


def _looks_like_task(value: Any) -> bool:
    return isinstance(value, dict) and (
        value.get("kind") == "task"
        or ("id" in value and "status" in value)
        or "contextId" in value
    )


def _looks_like_message(value: Any) -> bool:
    return isinstance(value, dict) and (
        value.get("kind") == "message"
        or ("role" in value and "parts" in value)
    )


def wrap_latest_jsonrpc_result(payload: dict[str, Any], original_method: str) -> dict[str, Any]:
    """Wrap a legacy JSON-RPC success response into latest-spec shapes when needed."""
    if not isinstance(payload, dict) or "error" in payload or "result" not in payload:
        return payload

    result = payload.get("result")
    if not isinstance(result, (dict, list)):
        return payload

    latest_method = original_method
    if latest_method == "SendMessage":
        if isinstance(result, dict) and ("task" in result or "message" in result):
            return payload
        if _looks_like_task(result):
            payload = dict(payload)
            payload["result"] = {"task": result}
            return payload
        if _looks_like_message(result):
            payload = dict(payload)
            payload["result"] = {"message": result}
            return payload
        return payload

    if latest_method in {"GetTask", "CancelTask"}:
        if isinstance(result, dict) and "task" in result:
            return payload
        if _looks_like_task(result):
            payload = dict(payload)
            payload["result"] = {"task": result}
        return payload

    if latest_method == "ListTasks":
        if isinstance(result, dict) and "tasks" in result:
            if "nextPageToken" not in result:
                payload = dict(payload)
                payload["result"] = {**result, "nextPageToken": ""}
            return payload
        if isinstance(result, list):
            payload = dict(payload)
            payload["result"] = {
                "tasks": result,
                "nextPageToken": "",
            }
            return payload
        return payload

    return payload


def wrap_latest_stream_result(payload: dict[str, Any], original_method: str) -> dict[str, Any]:
    """Wrap a legacy stream event into the latest-spec StreamResponse envelope."""
    if not isinstance(payload, dict) or "error" in payload or "result" not in payload:
        return payload

    if original_method not in {"SendStreamingMessage", "SubscribeToTask"}:
        return payload

    result = payload.get("result")
    if not isinstance(result, dict):
        return payload

    if any(key in result for key in ("task", "message", "statusUpdate", "artifactUpdate")):
        return payload

    kind = result.get("kind")
    payload = dict(payload)
    if kind == "task" or _looks_like_task(result):
        payload["result"] = {"task": result}
        return payload
    if kind == "message" or _looks_like_message(result):
        payload["result"] = {"message": result}
        return payload
    if kind == "status-update":
        payload["result"] = {"statusUpdate": result}
        return payload
    if kind == "artifact-update":
        payload["result"] = {"artifactUpdate": result}
        return payload
    return payload
