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
