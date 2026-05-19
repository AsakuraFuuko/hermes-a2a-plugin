#!/usr/bin/env python3
"""A2A Tools — Interoperability with External A2A Agents.

Implements version-aware A2A JSON-RPC calls over httpx,
allowing Hermes to call external A2A agents.

Usage:
    call_a2a_agent(
        agent_address="http://127.0.0.1:18800",
        task_query="请帮我解释什么是 Python 装饰器",
        token="your-bearer-token",
    )

References:
    - A2A Python SDK: https://pypi.org/project/a2a-sdk/
    - A2A Protocol: https://github.com/google/A2A
"""

import json
import os
import asyncio
import time
import hashlib
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

import httpx

from ..core.agent_card import (
    detect_protocol_version,
    extract_primary_endpoint,
    normalize_agent_card,
)
from ..core.utils import get_logger

# Module logger
logger = get_logger("tools")

# ---------------------------------------------------------------------------
# Connection pool for A2A HTTP requests
# ---------------------------------------------------------------------------
_http_client: Optional[httpx.Client] = None
_agent_card_cache: dict[str, dict] = {}


def _get_http_client() -> httpx.Client:
    """Get or create the shared HTTP client with connection pooling."""
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.Client(
            timeout=180.0,  # 3 minutes for complex queries (analysis, etc.)
            limits=httpx.Limits(max_keepalive_connections=4, max_connections=8),
        )
    return _http_client


# Thread pool for running async A2A calls synchronously
_executor: Optional[ThreadPoolExecutor] = None


def _get_executor() -> ThreadPoolExecutor:
    """Get or create the thread pool executor."""
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="a2a-")
    return _executor


def _resolve_jsonrpc_endpoint(peer_url: str, card: dict | None = None) -> str:
    """Resolve the best JSON-RPC endpoint from a base URL or Agent Card."""
    if card:
        endpoint = extract_primary_endpoint(card)
        if endpoint:
            return endpoint

    base = (peer_url or "").strip()
    if not base:
        return ""
    if base.endswith("/a2a/jsonrpc"):
        return base
    return f"{base.rstrip('/')}/a2a/jsonrpc"


def _is_v1_protocol(protocol_version: str) -> bool:
    """Return whether a declared protocol version should use v1 builders."""
    version = (protocol_version or "").strip()
    return version.startswith("1.")


def _http_protocol_version(protocol_version: str) -> str:
    """Return the HTTP header form of the negotiated A2A version."""
    version = (protocol_version or "").strip()
    if not version:
        return ""
    parts = version.split(".")
    if len(parts) >= 2:
        return ".".join(parts[:2])
    return version


def _send_method_name(protocol_version: str) -> str:
    """Return the preferred JSON-RPC send method for a negotiated protocol version."""
    if _is_v1_protocol(protocol_version):
        return "SendMessage"
    return "message/send"


def _task_get_method_name(protocol_version: str) -> str:
    """Return the preferred JSON-RPC get-task method for a negotiated protocol version."""
    if _is_v1_protocol(protocol_version):
        return "GetTask"
    return "tasks/get"


def _tasks_list_method_name(protocol_version: str) -> str:
    """Return the preferred JSON-RPC list-tasks method for a negotiated protocol version."""
    if _is_v1_protocol(protocol_version):
        return "ListTasks"
    return "tasks/list"


def _cached_agent_card(peer_url: str) -> dict:
    """Fetch and cache a peer Agent Card for short-lived version negotiation."""
    cache_key = peer_url.rstrip("/")
    cached = _agent_card_cache.get(cache_key)
    now = time.time()
    if cached and now - cached.get("ts", 0) < 60:
        return cached.get("card", {})

    card = _discover_agent_card_sync(peer_url)
    _agent_card_cache[cache_key] = {"ts": now, "card": card}
    return card


def _build_send_payload(message: str, session_id: str | None, protocol_version: str) -> dict:
    """Build a protocol-appropriate send payload."""
    import uuid

    request_id = f"hermes-{uuid.uuid4().hex[:8]}"
    message_id = f"msg-{uuid.uuid4().hex[:8]}"

    if _is_v1_protocol(protocol_version):
        payload = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": _send_method_name(protocol_version),
            "params": {
                "message": {
                    "messageId": message_id,
                    "role": "ROLE_USER",
                    "parts": [{"text": message}],
                }
            },
        }
    else:
        payload = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": _send_method_name(protocol_version),
            "params": {
                "message": {
                    "messageId": message_id,
                    "role": "user",
                    "parts": [{"kind": "text", "text": message}],
                }
            },
        }

    if session_id:
        payload["params"]["message"]["contextId"] = session_id

    return payload


def _build_task_get_payload(task_id: str) -> dict:
    """Build a tasks/get JSON-RPC payload."""
    import uuid

    return {
        "jsonrpc": "2.0",
        "id": f"hermes-{uuid.uuid4().hex[:8]}",
        "method": "tasks/get",
        "params": {"id": task_id},
    }


def _build_task_get_payload_for_version(task_id: str, protocol_version: str) -> dict:
    """Build a version-aware task get JSON-RPC payload."""
    payload = _build_task_get_payload(task_id)
    payload["method"] = _task_get_method_name(protocol_version)
    return payload


def _build_tasks_list_payload(context_id: str | None = None) -> dict:
    """Build a tasks/list JSON-RPC payload."""
    import uuid

    payload = {
        "jsonrpc": "2.0",
        "id": f"hermes-{uuid.uuid4().hex[:8]}",
        "method": "tasks/list",
        "params": {},
    }
    if context_id:
        payload["params"]["contextId"] = context_id
    return payload


def _build_tasks_list_payload_for_version(
    context_id: str | None, protocol_version: str
) -> dict:
    """Build a version-aware tasks list JSON-RPC payload."""
    payload = _build_tasks_list_payload(context_id)
    payload["method"] = _tasks_list_method_name(protocol_version)
    return payload


def _request_headers(token: str, protocol_version: str) -> dict[str, str]:
    """Build HTTP headers for an A2A JSON-RPC request."""
    headers = {
        "Content-Type": "application/json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    http_version = _http_protocol_version(protocol_version)
    if http_version:
        headers["A2A-Version"] = http_version
    return headers


def _build_stream_payload(message: str, session_id: str | None, protocol_version: str) -> dict:
    """Build a protocol-appropriate streaming payload."""
    payload = _build_send_payload(message, session_id, protocol_version)
    payload["method"] = "SendStreamingMessage" if _is_v1_protocol(protocol_version) else "message/stream"
    return payload


def _run_async(coro):
    """Run an async coroutine using asyncio.run."""
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Error classes
# ---------------------------------------------------------------------------


class A2AError(Exception):
    """Base exception for A2A errors."""

    pass


class A2ANetworkError(A2AError):
    """Network-level errors (connection refused, timeout, etc.)."""

    pass


class A2AAuthError(A2AError):
    """Authentication errors (401, 403)."""

    pass


class A2AAgentError(A2AError):
    """Remote agent errors (5xx, parsing errors)."""

    pass


# ---------------------------------------------------------------------------
# A2A Call Implementation
# ---------------------------------------------------------------------------


async def _a2a_call(
    peer_url: str,
    message: str,
    token: str,
    session_id: str = None,
    protocol_version: str = "",
) -> str:
    """Call an external A2A agent via JSON-RPC.

    Args:
        peer_url: A2A server URL (e.g. "http://127.0.0.1:18800")
        message: User message to send
        token: Bearer token for authentication
        session_id: Optional session ID to maintain context

    Returns:
        Response text from the remote agent

    Raises:
        A2ANetworkError: Connection/refused, timeout, DNS failure
        A2AAuthError: 401/403 authentication failed
        A2AAgentError: Remote agent error (5xx, invalid response)
    """
    endpoint = _resolve_jsonrpc_endpoint(peer_url)
    payload = _build_send_payload(message, session_id, protocol_version)
    if session_id:
        logger.debug("A2A call with contextId: %s", session_id)

    headers = _request_headers(token, protocol_version)
    payloads = [payload]
    if _is_v1_protocol(protocol_version):
        legacy_payload = dict(payload)
        legacy_payload["method"] = "message/send"
        payloads.append(legacy_payload)

    # Retry with exponential backoff (max 3 attempts)
    max_attempts = 3
    base_delay = 0.5

    for attempt in range(1, max_attempts + 1):
        try:
            client = _get_http_client()
            response = None
            last_method = payloads[0]["method"]
            for index, candidate_payload in enumerate(payloads):
                last_method = str(candidate_payload.get("method") or "")
                response = client.post(endpoint, json=candidate_payload, headers=headers)
                if response.status_code != 200:
                    break
                try:
                    candidate_result = response.json()
                except json.JSONDecodeError:
                    raise

                if (
                    index < len(payloads) - 1
                    and isinstance(candidate_result, dict)
                    and isinstance(candidate_result.get("error"), dict)
                    and candidate_result["error"].get("code") == -32601
                ):
                    logger.info(
                        "A2A peer rejected method %s for %s, falling back to legacy method",
                        last_method,
                        peer_url,
                    )
                    continue
                result = candidate_result
                break
            else:
                result = {}

            if response is None:
                raise A2ANetworkError("No response returned from remote agent")

            if response.status_code == 401 or response.status_code == 403:
                raise A2AAuthError(f"Authentication failed: {response.status_code}")

            if response.status_code >= 500:
                raise A2AAgentError(
                    f"Remote agent error: {response.status_code} - {response.text[:200]}"
                )

            if response.status_code != 200:
                raise A2ANetworkError(f"Unexpected status: {response.status_code}")

            if isinstance(result, dict) and isinstance(result.get("error"), dict):
                err = result["error"]
                raise A2AAgentError(
                    f"{err.get('message') or 'Remote error'} (code={err.get('code')}, method={last_method})"
                )

            extracted = _extract_response_text(result)
            if extracted:
                return extracted

            if _is_v1_protocol(protocol_version):
                streamed = _a2a_streaming_fallback(
                    client=client,
                    endpoint=endpoint,
                    headers=headers,
                    message=message,
                    session_id=session_id,
                    protocol_version=protocol_version,
                )
                if streamed:
                    return streamed

            logger.warning("Empty response from A2A agent: %s", result)
            state, task_id = _response_state_and_task_id(result)
            raise A2AAgentError(
                "Remote agent returned no text content "
                f"(state={state}, task_id={task_id})."
            )

        except httpx.ConnectError as e:
            if attempt == max_attempts:
                raise A2ANetworkError(f"Connection failed: {e}")
            logger.warning(
                "A2A connection failed (attempt %d/%d): %s", attempt, max_attempts, e
            )
            time.sleep(base_delay * (2 ** (attempt - 1)))

        except httpx.TimeoutException as e:
            if attempt == max_attempts:
                raise A2ANetworkError(f"Timeout: {e}")
            logger.warning("A2A timeout (attempt %d/%d): %s", attempt, max_attempts, e)
            time.sleep(base_delay * (2 ** (attempt - 1)))

        except httpx.HTTPStatusError as e:
            if e.response.status_code in (401, 403):
                raise A2AAuthError(f"Auth failed: {e.response.status_code}")
            if e.response.status_code >= 500:
                raise A2AAgentError(f"Remote error: {e.response.status_code}")
            raise A2ANetworkError(f"HTTP error: {e.response.status_code}")

        except json.JSONDecodeError as e:
            raise A2AAgentError(f"Invalid JSON response: {e}")

    raise A2ANetworkError("All retry attempts failed")


def _extract_text_from_stream_event(payload: dict) -> str:
    """Extract text from a latest- or legacy-shaped streaming event payload."""
    if not isinstance(payload, dict):
        return ""

    result = payload.get("result", payload)
    if not isinstance(result, dict):
        return ""

    for key in ("message", "artifactUpdate", "statusUpdate", "task", "artifact", "status"):
        candidate = result.get(key)
        if isinstance(candidate, dict):
            if key == "artifactUpdate":
                artifact = candidate.get("artifact")
                if isinstance(artifact, dict):
                    text = _extract_response_text({"result": artifact})
                    if text:
                        return text
            text = _extract_response_text({"result": candidate})
            if text:
                return text

    return _extract_response_text({"result": result})


def _a2a_streaming_fallback(
    *,
    client: httpx.Client,
    endpoint: str,
    headers: dict[str, str],
    message: str,
    session_id: str | None,
    protocol_version: str,
) -> str:
    """Fallback to streaming for v1 peers that only surface text in stream events."""
    payload = _build_stream_payload(message, session_id, protocol_version)

    accumulated = ""
    with client.stream("POST", endpoint, json=payload, headers=headers) as resp:
        if resp.status_code in (401, 403):
            raise A2AAuthError(f"Authentication failed: {resp.status_code}")
        if resp.status_code >= 500:
            raise A2AAgentError(
                f"Remote agent error: {resp.status_code} - {resp.text[:200]}"
            )
        if resp.status_code != 200:
            raise A2ANetworkError(f"Unexpected status: {resp.status_code}")

        for line in resp.iter_lines():
            if not line:
                continue
            if isinstance(line, bytes):
                line = line.decode("utf-8", "replace")
            line = str(line).strip()
            if not line.startswith("data: "):
                continue
            try:
                payload = json.loads(line[6:])
            except json.JSONDecodeError:
                continue
            text = _extract_text_from_stream_event(payload)
            if text:
                accumulated = text

    return accumulated


def _call_a2a_agent_sync(
    peer_url: str,
    message: str,
    token: str,
    session_id: str = None,
    protocol_version: str = "",
) -> str:
    """Synchronous wrapper for _a2a_call."""
    try:
        return _run_async(_a2a_call(peer_url, message, token, session_id, protocol_version))
    except A2AError:
        raise
    except Exception as e:
        raise A2ANetworkError(f"Unexpected error: {e}")


def _negotiate_protocol_version(agent_address: str) -> str:
    """Best-effort protocol detection using the peer Agent Card."""
    try:
        card = _cached_agent_card(agent_address)
        protocol_version = detect_protocol_version(card)
        logger.info(
            "A2A peer negotiation → %s protocol=%s endpoint=%s",
            agent_address,
            protocol_version or "unknown",
            _resolve_jsonrpc_endpoint(agent_address, card),
        )
        return protocol_version
    except Exception as e:
        logger.debug("A2A negotiation skipped for %s: %s", agent_address, e)
        return ""


def _collect_text_from_parts(parts: list) -> list[str]:
    """Extract text content from mixed A2A part shapes."""
    texts: list[str] = []
    for part in parts or []:
        if isinstance(part, dict):
            text = part.get("text")
            if text is None:
                root = part.get("root")
                if isinstance(root, dict):
                    text = root.get("text")
            if text is None:
                text = part.get("content", "")
            if text:
                texts.append(str(text))
        elif hasattr(part, "text"):
            text = getattr(part, "text", "")
            if text:
                texts.append(str(text))
        elif hasattr(part, "root"):
            root = getattr(part, "root", None)
            text = getattr(root, "text", "") if root is not None else ""
            if text:
                texts.append(str(text))
    return texts


def _unwrap_result_payload(result: dict) -> dict:
    """Unwrap version-specific result envelopes into a task-or-message-like object."""
    if not isinstance(result, dict):
        return {}

    result_data = result.get("result", {})
    if not isinstance(result_data, dict):
        return {}

    for key in ("task", "message"):
        candidate = result_data.get(key)
        if isinstance(candidate, dict):
            return candidate

    return result_data


def _extract_response_text(result: dict) -> str:
    """Extract response text from an A2A JSON-RPC response across protocol shapes."""
    result_data = _unwrap_result_payload(result)
    status_data = result_data.get("status", {}) if isinstance(result_data, dict) else {}
    message_data = status_data.get("message", {}) if isinstance(status_data, dict) else {}

    texts = _collect_text_from_parts(message_data.get("parts", []))
    if texts:
        return "\n".join(texts)

    if isinstance(result_data, dict):
        texts = _collect_text_from_parts(result_data.get("parts", []))
        if texts:
            return "\n".join(texts)

    history = result_data.get("history", []) if isinstance(result_data, dict) else []
    for msg in history:
        if isinstance(msg, dict):
            texts.extend(_collect_text_from_parts(msg.get("parts", [])))
            message_obj = msg.get("message")
            if isinstance(message_obj, dict):
                texts.extend(_collect_text_from_parts(message_obj.get("parts", [])))
    if texts:
        return "\n".join(texts)

    artifacts = result_data.get("artifacts", []) if isinstance(result_data, dict) else []
    for artifact in artifacts:
        if isinstance(artifact, dict):
            texts.extend(_collect_text_from_parts(artifact.get("parts", [])))
    if texts:
        return "\n".join(texts)

    if isinstance(result_data, dict):
        if "text" in result_data and result_data["text"]:
            return str(result_data["text"])
        if "content" in result_data and result_data["content"]:
            return str(result_data["content"])

    return ""


def _response_state_and_task_id(result: dict) -> tuple[str, str | None]:
    """Extract task state and task identifier from mixed protocol responses."""
    result_data = _unwrap_result_payload(result)
    if not isinstance(result_data, dict):
        return "unknown", result.get("id") if isinstance(result, dict) else None

    status_data = result_data.get("status", {})
    state = "unknown"
    if isinstance(status_data, dict):
        state = status_data.get("state") or state
    state = result_data.get("state") or state
    task_id = result_data.get("id")
    if task_id is None and isinstance(result, dict):
        task_id = result.get("id")
    return str(state or "unknown"), task_id


def _default_context_id(peer_key: str, parent_session_id: str) -> str:
    """Create a stable A2A contextId for one parent Hermes session + peer."""
    source = f"{parent_session_id.strip()}|{peer_key.strip()}"
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]
    return f"hermes-a2a-{digest}"


def _local_transcript_session_id(context_id: str) -> str:
    """Return the local Hermes session id used for an outbound A2A mirror."""
    return f"a2a-outbound:{context_id}"


def _mirror_a2a_transcript(
    *,
    context_id: str,
    parent_session_id: str,
    peer_key: str,
    user_message: str,
    agent_response: str,
) -> dict:
    """Mirror an outbound A2A exchange into Hermes SessionDB.

    The remote A2A agent owns the canonical execution. This local child
    session gives the parent Hermes conversation a searchable transcript
    reference without making A2A success depend on SQLite availability.
    """
    if not context_id or not parent_session_id:
        return {
            "persisted": False,
            "session_id": None,
            "message_count": 0,
            "visible_in_default_session_list": False,
            "note": "No local mirror was written because parent_session_id or context_id was missing.",
        }

    local_session_id = _local_transcript_session_id(context_id)
    try:
        from hermes_state import SessionDB

        db = SessionDB()
        db.ensure_session(
            local_session_id,
            source="a2a-outbound",
            parent_session_id=parent_session_id,
        )
        db.append_message(
            local_session_id,
            role="user",
            content=user_message,
            tool_name=f"a2a:{peer_key}",
        )
        db.append_message(
            local_session_id,
            role="assistant",
            content=agent_response,
            tool_name=f"a2a:{peer_key}",
        )
        session = db.get_session(local_session_id) or {}
        return {
            "persisted": True,
            "session_id": local_session_id,
            "message_count": session.get("message_count"),
            "parent_session_id": parent_session_id,
            "source": "a2a-outbound",
            "visible_in_default_session_list": False,
            "lookup_hint": (
                "This is a child session, so default `hermes sessions list` hides it. "
                "Use SessionDB/get_session, session_search, or include_children=True to inspect it."
            ),
            "latest_exchange": {
                "user": user_message,
                "assistant": agent_response,
            },
        }
    except Exception as e:
        logger.warning("Failed to mirror A2A transcript locally: %s", e)
        return {
            "persisted": False,
            "session_id": local_session_id,
            "message_count": None,
            "visible_in_default_session_list": False,
            "error": str(e),
        }


# ---------------------------------------------------------------------------
# Tool Schema
# ---------------------------------------------------------------------------

call_a2a_agent_schema = {
    "name": "call_a2a_agent",
    "description": (
        "Call an external A2A-compatible agent for assistance. "
        "Use this when you need another agent's specialty, want to delegate a task, "
        "or need cross-agent collaboration. Returns the remote agent's response text. "
        "Can use peer_name to look up URL and token from configuration. "
        "Use session_id to maintain conversation context across multiple calls."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "peer_name": {
                "type": "string",
                "description": "Peer name from configuration (e.g. 'hermes', 'example-agent'). If provided, agent_address and token are optional.",
                "default": "",
            },
            "agent_address": {
                "type": "string",
                "description": "A2A server URL (e.g. 'http://127.0.0.1:18800'). Required if peer_name not provided.",
            },
            "task_query": {
                "type": "string",
                "description": "The task or question to send to the remote agent",
            },
            "token": {
                "type": "string",
                "description": "Bearer token for authentication (optional if agent doesn't require auth or peer config has token_env)",
                "default": "",
            },
            "session_id": {
                "type": "string",
                "description": "Session ID to maintain conversation context. If provided, the remote agent will remember previous messages in this session. If None, a new session is created.",
                "default": None,
            },
        },
        "required": ["task_query"],
    },
}


# ---------------------------------------------------------------------------
# Tool Handler
# ---------------------------------------------------------------------------


def call_a2a_agent_handler(args: dict, **kwargs) -> str:
    """Handler for call_a2a_agent tool.

    Args:
        args: Dict with keys: peer_name, agent_address, task_query, token, session_id

    Returns:
        JSON string with response or error
    """
    from ..storage.peers import get_peer_by_name, get_peer_token
    from ..resilience import get_circuit_breaker_manager

    peer_name = args.get("peer_name", "").strip()
    agent_address = args.get("agent_address", "").strip()
    task_query = args.get("task_query", "").strip()
    token = args.get("token", "")
    session_id = args.get("session_id")
    parent_session_id = str(kwargs.get("session_id") or "").strip()

    # Resolve peer configuration if peer_name provided
    if peer_name:
        try:
            peer = get_peer_by_name(peer_name)
            if not peer:
                return json.dumps(
                    {
                        "error": f"Peer '{peer_name}' not found in configuration",
                        "success": False,
                    }
                )
            agent_address = peer.get("url", "")
            if not token:
                token = get_peer_token(peer)
            logger.info("A2A call → peer '%s' (%s)", peer_name, agent_address)
        except Exception as e:
            logger.exception("Failed to resolve peer config")
            return json.dumps(
                {
                    "error": f"Failed to resolve peer config: {e}",
                    "success": False,
                }
            )

    # Validate inputs
    if not agent_address:
        return json.dumps({"error": "agent_address is required (or provide peer_name)"})
    if not task_query:
        return json.dumps({"error": "task_query is required"})

    # Get default token from env if not provided
    if not token:
        token = os.environ.get("A2A_DEFAULT_TOKEN", "")

    auto_session_id = False
    if not session_id and parent_session_id:
        session_id = _default_context_id(peer_name or agent_address, parent_session_id)
        auto_session_id = True

    # Check circuit breaker before making the call
    cb_manager = get_circuit_breaker_manager()
    if cb_manager and not cb_manager.is_available(peer_name or agent_address):
        logger.warning(
            "A2A call blocked by circuit breaker: %s", peer_name or agent_address
        )
        return json.dumps(
            {
                "error": f"Circuit breaker open for peer '{peer_name or agent_address}'",
                "success": False,
                "circuit_breaker": True,
            }
        )

    logger.info("A2A call → %s: %.80s", agent_address, task_query[:80])

    protocol_version = _negotiate_protocol_version(agent_address)

    try:
        response = _call_a2a_agent_sync(
            agent_address,
            task_query,
            token,
            session_id,
            protocol_version,
        )
        local_transcript = _mirror_a2a_transcript(
            context_id=session_id,
            parent_session_id=parent_session_id,
            peer_key=peer_name or agent_address,
            user_message=task_query,
            agent_response=response,
        )

        # Record success
        if cb_manager:
            cb_manager.record_success(peer_name or agent_address)

        return json.dumps(
            {
                "success": True,
                "agent_address": agent_address,
                "peer_name": peer_name or None,
                "session_id": session_id,  # Return session_id for next call
                "context_id": session_id,
                "auto_session_id": auto_session_id,
                "parent_session_id": parent_session_id or None,
                "transcript_ref": (
                    f"a2a:{peer_name or agent_address}:{session_id}"
                    if session_id else None
                ),
                "local_transcript_session_id": local_transcript.get("session_id"),
                "local_transcript": local_transcript,
                "response": response,
            }
        )
    except A2AAuthError as e:
        logger.warning("A2A auth failed: %s", e)
        if cb_manager:
            cb_manager.record_failure(peer_name or agent_address)
        return json.dumps({"error": f"Authentication failed: {e}", "success": False})
    except A2AAgentError as e:
        logger.warning("A2A agent error: %s", e)
        if cb_manager:
            cb_manager.record_failure(peer_name or agent_address)
        return json.dumps({"error": f"Remote agent error: {e}", "success": False})
    except A2ANetworkError as e:
        logger.warning("A2A network error: %s", e)
        if cb_manager:
            cb_manager.record_failure(peer_name or agent_address)
        return json.dumps({"error": f"Network error: {e}", "success": False})
    except Exception as e:
        logger.exception("A2A unexpected error")
        if cb_manager:
            cb_manager.record_failure(peer_name or agent_address)
        return json.dumps({"error": f"Unexpected error: {e}", "success": False})


# ---------------------------------------------------------------------------
# Agent Card Discovery (Phase 2+)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Get Task Status (Phase 2)
# ---------------------------------------------------------------------------

async def _get_task_status(
    peer_url: str, task_id: str, token: str, protocol_version: str = ""
) -> dict:
    """Get the status of a specific task.

    Args:
        peer_url: A2A server URL (e.g. "http://127.0.0.1:18800")
        task_id: Task ID to query
        token: Bearer token for authentication

    Returns:
        Task status dict

    Raises:
        A2ANetworkError: Connection failed
        A2AAuthError: Authentication failed
        A2AAgentError: Task not found or agent error
    """
    endpoint = _resolve_jsonrpc_endpoint(peer_url)

    payload = _build_task_get_payload_for_version(task_id, protocol_version)
    headers = _request_headers(token, protocol_version)

    try:
        client = _get_http_client()
        response = client.post(endpoint, json=payload, headers=headers)

        if response.status_code == 401 or response.status_code == 403:
            raise A2AAuthError(f"Authentication failed: {response.status_code}")

        if response.status_code >= 500:
            raise A2AAgentError(f"Remote agent error: {response.status_code}")

        if response.status_code != 200:
            raise A2ANetworkError(f"Unexpected status: {response.status_code}")

        result = response.json()
        if (
            _is_v1_protocol(protocol_version)
            and isinstance(result, dict)
            and isinstance(result.get("error"), dict)
            and result["error"].get("code") == -32601
        ):
            fallback = _build_task_get_payload(task_id)
            response = client.post(endpoint, json=fallback, headers=headers)
            if response.status_code != 200:
                raise A2ANetworkError(f"Unexpected status: {response.status_code}")
            result = response.json()

        if isinstance(result, dict) and isinstance(result.get("error"), dict):
            err = result["error"]
            raise A2AAgentError(f"{err.get('message') or 'Remote error'} (code={err.get('code')})")

        # Extract task from response
        if "result" in result:
            task_result = result.get("result", {})
            if isinstance(task_result, dict) and isinstance(task_result.get("task"), dict):
                return task_result["task"]
            return task_result
        else:
            raise A2AAgentError(f"Invalid response: {result}")

    except httpx.ConnectError as e:
        raise A2ANetworkError(f"Connection failed: {e}")
    except httpx.TimeoutException as e:
        raise A2ANetworkError(f"Timeout: {e}")


def _get_task_status_sync(
    peer_url: str, task_id: str, token: str, protocol_version: str = ""
) -> dict:
    """Synchronous wrapper for _get_task_status."""
    try:
        return _run_async(_get_task_status(peer_url, task_id, token, protocol_version))
    except A2AError:
        raise
    except Exception as e:
        raise A2ANetworkError(f"Unexpected error: {e}")


get_task_status_schema = {
    "name": "get_task_status",
    "description": (
        "Get the status of a specific task from an A2A agent. "
        "Use this to check the progress or result of a previously initiated task. "
        "Requires a task_id from a previous call_a2a_agent response."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "peer_name": {
                "type": "string",
                "description": "Peer name from configuration (e.g. 'example-agent'). If provided, agent_address and token are optional.",
                "default": "",
            },
            "agent_address": {
                "type": "string",
                "description": "A2A server URL (e.g. 'http://127.0.0.1:18800'). Required if peer_name not provided.",
            },
            "task_id": {
                "type": "string",
                "description": "Task ID to query (from previous call_a2a_agent response)",
            },
            "token": {
                "type": "string",
                "description": "Bearer token for authentication (optional)",
                "default": "",
            },
        },
        "required": ["task_id"],
    },
}


def get_task_status_handler(args: dict, **kwargs) -> str:
    """Handler for get_task_status tool.

    Args:
        args: Dict with keys: peer_name, agent_address, task_id, token

    Returns:
        JSON string with task status or error
    """
    from ..storage.peers import get_peer_by_name, get_peer_token

    peer_name = args.get("peer_name", "").strip()
    agent_address = args.get("agent_address", "").strip()
    task_id = args.get("task_id", "").strip()
    token = args.get("token", "")

    # Resolve peer configuration if peer_name provided
    if peer_name:
        try:
            peer = get_peer_by_name(peer_name)
            if not peer:
                return json.dumps({
                    "error": f"Peer '{peer_name}' not found in configuration",
                    "success": False,
                })
            agent_address = peer.get("url", "")
            if not token:
                token = get_peer_token(peer)
            logger.info("Get task status → peer '%s' (%s)", peer_name, task_id)
        except Exception as e:
            logger.exception("Failed to resolve peer config")
            return json.dumps({
                "error": f"Failed to resolve peer config: {e}",
                "success": False,
            })

    # Validate inputs
    if not agent_address:
        return json.dumps({"error": "agent_address is required (or provide peer_name)"})
    if not task_id:
        return json.dumps({"error": "task_id is required"})

    # Get default token from env if not provided
    if not token:
        token = os.environ.get("A2A_DEFAULT_TOKEN", "")

    logger.info("Get task status → %s: %s", agent_address, task_id)

    protocol_version = _negotiate_protocol_version(agent_address)

    try:
        task_status = _get_task_status_sync(
            agent_address, task_id, token, protocol_version
        )
        return json.dumps({
            "success": True,
            "agent_address": agent_address,
            "task_id": task_id,
            "status": task_status,
        })
    except A2AAuthError as e:
        logger.warning("A2A auth failed: %s", e)
        return json.dumps({"error": f"Authentication failed: {e}", "success": False})
    except A2AAgentError as e:
        logger.warning("A2A agent error: %s", e)
        return json.dumps({"error": f"Remote agent error: {e}", "success": False})
    except A2ANetworkError as e:
        logger.warning("A2A network error: %s", e)
        return json.dumps({"error": f"Network error: {e}", "success": False})
    except Exception as e:
        logger.exception("A2A unexpected error")
        return json.dumps({"error": f"Unexpected error: {e}", "success": False})


# ---------------------------------------------------------------------------
# Agent Card Discovery (continued)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# List Tasks (Phase 2)
# ---------------------------------------------------------------------------

async def _list_tasks(
    peer_url: str, token: str, context_id: str = None, protocol_version: str = ""
) -> dict:
    """List all tasks (optionally filtered by contextId).

    Args:
        peer_url: A2A server URL
        token: Bearer token
        context_id: Optional context ID to filter tasks

    Returns:
        List of task summaries

    Raises:
        A2ANetworkError: Connection failed
        A2AAuthError: Authentication failed
        A2AAgentError: Agent error
    """
    endpoint = _resolve_jsonrpc_endpoint(peer_url)

    payload = _build_tasks_list_payload_for_version(context_id, protocol_version)
    headers = _request_headers(token, protocol_version)

    try:
        client = _get_http_client()
        response = client.post(endpoint, json=payload, headers=headers)

        if response.status_code == 401 or response.status_code == 403:
            raise A2AAuthError(f"Authentication failed: {response.status_code}")

        if response.status_code >= 500:
            raise A2AAgentError(f"Remote agent error: {response.status_code}")

        if response.status_code != 200:
            raise A2ANetworkError(f"Unexpected status: {response.status_code}")

        result = response.json()
        if (
            _is_v1_protocol(protocol_version)
            and isinstance(result, dict)
            and isinstance(result.get("error"), dict)
            and result["error"].get("code") == -32601
        ):
            fallback = _build_tasks_list_payload(context_id)
            response = client.post(endpoint, json=fallback, headers=headers)
            if response.status_code != 200:
                raise A2ANetworkError(f"Unexpected status: {response.status_code}")
            result = response.json()

        if isinstance(result, dict) and isinstance(result.get("error"), dict):
            err = result["error"]
            code = err.get("code")
            message = str(err.get("message") or "Remote error")
            if code == -32601:
                raise A2AAgentError(
                    "Remote agent does not support tasks/list over JSON-RPC"
                )
            raise A2AAgentError(f"{message} (code={code})")

        # Extract tasks from response
        if "result" in result:
            list_result = result.get("result", {})
            if isinstance(list_result, dict):
                for key in ("tasks", "items"):
                    if key in list_result:
                        return list_result[key]
            return list_result
        else:
            raise A2AAgentError(f"Invalid response: {result}")

    except httpx.ConnectError as e:
        raise A2ANetworkError(f"Connection failed: {e}")
    except httpx.TimeoutException as e:
        raise A2ANetworkError(f"Timeout: {e}")


def _list_tasks_sync(
    peer_url: str, token: str, context_id: str = None, protocol_version: str = ""
) -> dict:
    """Synchronous wrapper for _list_tasks."""
    try:
        return _run_async(_list_tasks(peer_url, token, context_id, protocol_version))
    except A2AError:
        raise
    except Exception as e:
        raise A2ANetworkError(f"Unexpected error: {e}")


list_tasks_schema = {
    "name": "list_tasks",
    "description": (
        "List all tasks from an A2A agent (optionally filtered by contextId). "
        "Use this to see all active or completed tasks. "
        "Useful for monitoring long-running tasks or finding a specific task ID."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "peer_name": {
                "type": "string",
                "description": "Peer name from configuration",
                "default": "",
            },
            "agent_address": {
                "type": "string",
                "description": "A2A server URL",
            },
            "token": {
                "type": "string",
                "description": "Bearer token for authentication",
                "default": "",
            },
            "context_id": {
                "type": "string",
                "description": "Filter tasks by context ID (optional)",
                "default": "",
            },
        },
        "required": [],
    },
}


def list_tasks_handler(args: dict, **kwargs) -> str:
    """Handler for list_tasks tool."""
    from ..storage.peers import get_peer_by_name, get_peer_token

    peer_name = args.get("peer_name", "").strip()
    agent_address = args.get("agent_address", "").strip()
    token = args.get("token", "")
    context_id = args.get("context_id", "").strip()

    # Resolve peer configuration
    if peer_name:
        try:
            peer = get_peer_by_name(peer_name)
            if not peer:
                return json.dumps({
                    "error": f"Peer '{peer_name}' not found",
                    "success": False,
                })
            agent_address = peer.get("url", "")
            if not token:
                token = get_peer_token(peer)
        except Exception as e:
            return json.dumps({
                "error": f"Failed to resolve peer: {e}",
                "success": False,
            })

    if not agent_address:
        return json.dumps({"error": "agent_address or peer_name is required"})

    if not token:
        token = os.environ.get("A2A_DEFAULT_TOKEN", "")

    logger.info("List tasks → %s (context: %s)", agent_address, context_id or "all")

    try:
        tasks = _list_tasks_sync(agent_address, token, context_id if context_id else None)
        return json.dumps({
            "success": True,
            "agent_address": agent_address,
            "tasks": tasks,
        })
    except A2AAuthError as e:
        return json.dumps({"error": f"Auth failed: {e}", "success": False})
    except A2AAgentError as e:
        return json.dumps({"error": f"Agent error: {e}", "success": False})
    except A2ANetworkError as e:
        return json.dumps({"error": f"Network error: {e}", "success": False})


async def _discover_agent_card(peer_url: str) -> dict:
    """Fetch and parse Agent Card from an A2A peer.

    Args:
        peer_url: A2A server URL (e.g. "http://127.0.0.1:18800")

    Returns:
        Parsed Agent Card JSON

    Raises:
        A2ANetworkError: Connection failed or card not found
    """
    card_url = f"{peer_url.rstrip('/')}/.well-known/agent-card.json"

    try:
        client = _get_http_client()
        response = client.get(card_url, timeout=10.0)

        if response.status_code != 200:
            raise A2ANetworkError(f"Agent Card not found: {response.status_code}")

        return response.json()

    except httpx.ConnectError as e:
        raise A2ANetworkError(f"Connection failed: {e}")
    except httpx.TimeoutException as e:
        raise A2ANetworkError(f"Timeout fetching Agent Card: {e}")
    except json.JSONDecodeError as e:
        raise A2AAgentError(f"Invalid Agent Card JSON: {e}")


def _discover_agent_card_sync(peer_url: str) -> dict:
    """Synchronous wrapper for _discover_agent_card."""
    try:
        return _run_async(_discover_agent_card(peer_url))
    except A2AError:
        raise
    except Exception as e:
        raise A2ANetworkError(f"Unexpected error: {e}")


discover_agent_card_schema = {
    "name": "discover_agent_card",
    "description": (
        "Discover an A2A agent's capabilities by fetching its Agent Card. "
        "Use this before calling a new A2A peer to understand what it can do. "
        "Returns the agent's name, description, capabilities, and skills."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "peer_name": {
                "type": "string",
                "description": "Peer name from configuration (e.g. 'example-agent'). If provided, agent_address is optional.",
                "default": "",
            },
            "agent_address": {
                "type": "string",
                "description": "A2A server URL (e.g. 'http://127.0.0.1:18800')",
            },
        },
        "required": [],
    },
}


def discover_agent_card_handler(args: dict, **kwargs) -> str:
    """Handler for discover_agent_card tool.

    Args:
        args: Dict with keys: peer_name, agent_address

    Returns:
        JSON string with Agent Card data or error
    """
    from ..storage.peers import get_peer_by_name

    peer_name = args.get("peer_name", "").strip()
    agent_address = args.get("agent_address", "").strip()

    if peer_name:
        try:
            peer = get_peer_by_name(peer_name)
            if not peer:
                return json.dumps(
                    {
                        "error": f"Peer '{peer_name}' not found in configuration",
                        "success": False,
                    }
                )
            agent_address = peer.get("url", "")
        except Exception as e:
            logger.exception("Failed to resolve peer config for discovery")
            return json.dumps(
                {
                    "error": f"Failed to resolve peer config: {e}",
                    "success": False,
                }
            )

    if not agent_address:
        return json.dumps({"error": "agent_address is required (or provide peer_name)"})

    logger.info("A2A discovery → %s", agent_address)

    try:
        card = _discover_agent_card_sync(agent_address)
        normalized = normalize_agent_card(card)
        return json.dumps(
            {
                "success": True,
                "agent_address": agent_address,
                "peer_name": peer_name or None,
                "card": card,
                "normalized": normalized,
            }
        )
    except A2AAuthError as e:
        logger.warning("A2A discovery auth failed: %s", e)
        return json.dumps({"error": f"Authentication failed: {e}", "success": False})
    except A2AAgentError as e:
        logger.warning("A2A discovery agent error: %s", e)
        return json.dumps({"error": f"Remote agent error: {e}", "success": False})
    except A2ANetworkError as e:
        logger.warning("A2A discovery network error: %s", e)
        return json.dumps({"error": f"Network error: {e}", "success": False})
    except Exception as e:
        logger.exception("A2A discovery unexpected error")
        return json.dumps({"error": f"Unexpected error: {e}", "success": False})
