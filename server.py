#!/usr/bin/env python3
"""
A2A Server — exposes Hermes Agent as an A2A Server.

Part of the A2A Plugin (~/.hermes/plugins/a2a/).

This lets external A2A agents (for example, another A2A-compatible gateway)
call Hermes as an A2A agent, enabling true bidirectional communication.

Usage:
    python server.py [--port 18802] [--token TOKEN]

Or use plugin commands:
    hermes a2a server start
    hermes a2a server stop
    hermes a2a server status

The A2A Server URL will be: http://<host>:<port>/a2a/jsonrpc
Agent Card at: http://<host>:<port>/.well-known/agent-card.json

Authentication: Bearer token via Authorization header.
Token configured via --token flag or HERMES_A2A_TOKEN env var.
"""

import argparse
import asyncio
import contextlib
import json
import logging
import os
import queue
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

from pydantic import ValidationError
from hermes_state import SessionDB
from hermes_constants import get_hermes_home

from core.config import load_config as load_a2a_config
from core.runtime import resolve_runtime_settings, summarize_runtime_for_health
from core.audit_middleware import A2AAuditMiddleware
from core.server_card import build_agent_card_spec
from core.protocol_compat import (
    rewrite_jsonrpc_method_aliases,
    wrap_latest_jsonrpc_result,
    wrap_latest_stream_result,
)

# Import resilience modules
from resilience.health_check import (
    create_health_checker,
    create_health_checker_from_env,
    PeerHealthChecker,
)
from resilience.task_recovery import (
    create_recovery_manager,
    create_recovery_manager_from_env,
    TaskRecoveryManager,
)
from observability.audit_log import get_audit_logger, AuditLogger

# -------------------------------------------------------------------------
# Logging
# -------------------------------------------------------------------------
# Log level from environment (default: INFO)
log_level_str = os.environ.get("A2A_SERVER_LOG_LEVEL", "INFO").upper()
log_level = getattr(logging, log_level_str, logging.INFO)

logging.basicConfig(
    level=log_level,
    format="%(asctime)s [%(levelname)s] a2a-server: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("a2a-server")
logger.setLevel(log_level)


def _uses_proto_a2a_types() -> bool:
    """Return whether the installed A2A SDK exposes protobuf message classes."""
    descriptor = getattr(Part, "DESCRIPTOR", None)
    return descriptor is not None


def _enum_name(value: Any) -> str:
    if isinstance(value, str):
        return value
    name = getattr(value, "name", None)
    if isinstance(name, str):
        return name
    return str(value)


def _task_state_value(name: str) -> Any:
    """Resolve a task-state enum member across pydantic and protobuf SDKs."""
    candidate_names = [name]
    if not name.startswith("TASK_STATE_"):
        normalized = name.upper().replace("-", "_")
        candidate_names.append(f"TASK_STATE_{normalized}")
        candidate_names.append(normalized)

    for candidate in candidate_names:
        member = getattr(TaskState, candidate, None)
        if member is not None:
            return member
        items = getattr(TaskState, "items", None)
        if callable(items):
            for key, value in items():
                if key == candidate:
                    return value
        values_by_name = getattr(getattr(TaskState, "DESCRIPTOR", None), "values_by_name", None)
        if isinstance(values_by_name, dict) and candidate in values_by_name:
            return values_by_name[candidate].number
        enum_type = getattr(TaskState, "_enum_type", None)
        values_by_name = getattr(enum_type, "values_by_name", None)
        if isinstance(values_by_name, dict) and candidate in values_by_name:
            return values_by_name[candidate].number
    return getattr(TaskState, name, name)


def _message_role_value(role: str) -> Any:
    """Resolve a message role across pydantic and protobuf SDKs."""
    if not _uses_proto_a2a_types():
        return role
    normalized = str(role or "").strip().upper()
    enum_values = Message.DESCRIPTOR.fields_by_name["role"].enum_type.values_by_name
    if normalized in {"USER", "ROLE_USER"}:
        return enum_values["ROLE_USER"].number
    if normalized in {"AGENT", "ROLE_AGENT"}:
        return enum_values["ROLE_AGENT"].number
    return role


def _task_state_completed() -> Any:
    return _task_state_value("completed")


def _task_state_working() -> Any:
    return _task_state_value("working")


def _task_state_failed() -> Any:
    return _task_state_value("failed")


def _task_state_canceled() -> Any:
    return _task_state_value("canceled")


def _make_text_part(text: str):
    if _uses_proto_a2a_types():
        return Part(text=text)
    return Part(root=TextPart(kind="text", text=text))


def _text_parts(text: str) -> list:
    """Wrap text content for A2A message payloads."""
    if not text:
        return []
    return [_make_text_part(text)]


def _make_message(*, message_id: str, role: str, parts: list, **extra):
    if _uses_proto_a2a_types():
        kwargs = {
            "message_id": message_id,
            "role": _message_role_value(role),
            "parts": parts,
        }
        for key, value in extra.items():
            snake_key = (
                key.replace("Id", "_id")
                .replace("ID", "_id")
                .replace("context_id", "context_id")
                .replace("task_id", "task_id")
            )
            kwargs[snake_key] = value
        return Message(**kwargs)
    return Message(messageId=message_id, role=role, parts=parts, **extra)


def _make_task_status(*, state: Any, message=None):
    if _uses_proto_a2a_types():
        kwargs = {"state": state}
        if message is not None:
            kwargs["message"] = message
        return TaskStatus(**kwargs)
    return TaskStatus(state=state, message=message)


def _make_task(*, task_id: str, context_id: str, status, artifacts=None, history=None):
    artifacts = artifacts if artifacts is not None else []
    history = history if history is not None else []
    if _uses_proto_a2a_types():
        return Task(
            id=task_id,
            context_id=context_id,
            status=status,
            artifacts=artifacts,
            history=history,
        )
    return Task(
        id=task_id,
        contextId=context_id,
        status=status,
        artifacts=artifacts,
        history=history,
    )


def _make_task_status_update_event(*, task_id: str, context_id: str, status):
    if _uses_proto_a2a_types():
        return TaskStatusUpdateEvent(
            task_id=task_id,
            context_id=context_id,
            status=status,
        )
    return TaskStatusUpdateEvent(
        taskId=task_id,
        contextId=context_id,
        status=status,
        final=False,
    )


def _make_task_artifact_update_event(
    *,
    task_id: str,
    context_id: str,
    artifact_id: str,
    text: str,
):
    if _uses_proto_a2a_types():
        return TaskArtifactUpdateEvent(
            task_id=task_id,
            context_id=context_id,
            artifact=Artifact(
                artifact_id=artifact_id,
                parts=[_make_text_part(text)],
            ),
            append=False,
            last_chunk=False,
        )
    return TaskArtifactUpdateEvent(
        taskId=task_id,
        contextId=context_id,
        artifact={
            "artifactId": artifact_id,
            "parts": [{"type": "text", "text": text}],
        },
        final=False,
    )


# -------------------------------------------------------------------------
# Simple metrics (in-memory counters)
# -------------------------------------------------------------------------
class Metrics:
    """In-memory metrics for A2A server."""

    def __init__(self):
        self.total_requests = 0
        self.successful_requests = 0
        self.failed_requests = 0
        self.total_tokens_streamed = 0
        self.current_active_requests = 0
        self.start_time = time.time()
        self._lock = threading.Lock()

    def inc_request(self, success: bool):
        with self._lock:
            self.total_requests += 1
            self.current_active_requests = max(0, self.current_active_requests - 1)
            if success:
                self.successful_requests += 1
            else:
                self.failed_requests += 1

    def add_tokens(self, count: int):
        with self._lock:
            self.total_tokens_streamed += count

    def start_request(self):
        with self._lock:
            self.current_active_requests += 1

    def get_stats(self) -> dict:
        with self._lock:
            uptime = time.time() - self.start_time
            return {
                "total_requests": self.total_requests,
                "successful_requests": self.successful_requests,
                "failed_requests": self.failed_requests,
                "total_tokens_streamed": self.total_tokens_streamed,
                "current_active_requests": self.current_active_requests,
                "uptime_seconds": round(uptime, 2),
                "requests_per_minute": round(
                    self.total_requests / max(uptime, 60) * 60, 2
                ),
            }

    def get_prometheus_metrics(self) -> str:
        """Export metrics in Prometheus format."""
        with self._lock:
            uptime = time.time() - self.start_time
            return f"""# HELP a2a_requests_total Total number of requests
# TYPE a2a_requests_total counter
a2a_requests_total{{status="success"}} {self.successful_requests}
a2a_requests_total{{status="failed"}} {self.failed_requests}

# HELP a2a_requests_active Current number of active requests
# TYPE a2a_requests_active gauge
a2a_requests_active {self.current_active_requests}

# HELP a2a_tokens_streamed Total number of tokens streamed
# TYPE a2a_tokens_streamed counter
a2a_tokens_streamed {self.total_tokens_streamed}

# HELP a2a_uptime_seconds Server uptime in seconds
# TYPE a2a_uptime_seconds gauge
a2a_uptime_seconds {round(uptime, 2)}

# HELP a2a_requests_per_minute Average requests per minute
# TYPE a2a_requests_per_minute gauge
a2a_requests_per_minute {round(self.total_requests / max(uptime, 60) * 60, 2)}
"""


_metrics = Metrics()


# -------------------------------------------------------------------------
# Rate Limiter
# -------------------------------------------------------------------------
class RateLimiter:
    """Simple in-memory rate limiter."""

    def __init__(self, requests_per_minute: int = 60):
        self._rpm = requests_per_minute
        self._requests: dict[str, list[float]] = {}
        self._lock = threading.Lock()
        self._window = 60.0  # 1 minute window

    def is_allowed(self, client_id: str) -> bool:
        """Check if request is allowed for given client."""
        now = time.time()
        with self._lock:
            # Clean old requests
            if client_id in self._requests:
                self._requests[client_id] = [
                    t for t in self._requests[client_id] if now - t < self._window
                ]
            else:
                self._requests[client_id] = []

            # Check limit
            if len(self._requests[client_id]) >= self._rpm:
                return False

            self._requests[client_id].append(now)
            return True

    def get_remaining(self, client_id: str) -> int:
        """Get remaining requests for client."""
        now = time.time()
        with self._lock:
            if client_id not in self._requests:
                return self._rpm
            recent = [t for t in self._requests[client_id] if now - t < self._window]
            return max(0, self._rpm - len(recent))


# Rate limiter instance (enabled via env var)
_rate_limit_enabled = (
    os.environ.get("A2A_SERVER_RATE_LIMIT_ENABLED", "false").lower() == "true"
)
_rate_limit_rpm = int(os.environ.get("A2A_SERVER_RATE_LIMIT_RPM", "60"))
_rate_limiter = RateLimiter(_rate_limit_rpm) if _rate_limit_enabled else None

if _rate_limiter:
    logger.info("Rate limiting enabled: %d requests/minute", _rate_limit_rpm)


# -------------------------------------------------------------------------
# Circuit Breaker
# -------------------------------------------------------------------------
class CircuitBreaker:
    """Circuit breaker for protecting against cascading failures."""

    CLOSED = "closed"  # Normal operation
    OPEN = "open"  # Failing fast
    HALF_OPEN = "half_open"  # Testing recovery

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        half_open_max_calls: int = 3,
    ):
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout
        self._half_open_max_calls = half_open_max_calls

        self._state = self.CLOSED
        self._failure_count = 0
        self._last_failure_time = 0.0
        self._half_open_calls = 0
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        with self._lock:
            if self._state == self.OPEN:
                # Check if recovery timeout has passed
                if time.time() - self._last_failure_time >= self._recovery_timeout:
                    self._state = self.HALF_OPEN
                    self._half_open_calls = 0
                    logger.info("Circuit breaker: OPEN → HALF_OPEN (testing recovery)")
            return self._state

    def can_execute(self) -> bool:
        """Check if request can be executed."""
        state = self.state  # This may transition OPEN → HALF_OPEN

        with self._lock:
            if state == self.CLOSED:
                return True
            elif state == self.OPEN:
                return False
            else:  # HALF_OPEN
                if self._half_open_calls < self._half_open_max_calls:
                    self._half_open_calls += 1
                    return True
                return False

    def record_success(self):
        """Record successful execution."""
        with self._lock:
            if self._state == self.HALF_OPEN:
                self._state = self.CLOSED
                self._failure_count = 0
                self._half_open_calls = 0
                logger.info("Circuit breaker: HALF_OPEN → CLOSED (recovered)")
            elif self._state == self.CLOSED:
                # Reset failure count on success
                self._failure_count = 0

    def record_failure(self):
        """Record failed execution."""
        with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.time()

            if self._state == self.HALF_OPEN:
                self._state = self.OPEN
                logger.warning("Circuit breaker: HALF_OPEN → OPEN (recovery failed)")
            elif self._state == self.CLOSED:
                if self._failure_count >= self._failure_threshold:
                    self._state = self.OPEN
                    logger.warning(
                        "Circuit breaker: CLOSED → OPEN (failures=%d, threshold=%d)",
                        self._failure_count,
                        self._failure_threshold,
                    )

    def get_stats(self) -> dict:
        """Get circuit breaker statistics."""
        with self._lock:
            return {
                "state": self._state,
                "failure_count": self._failure_count,
                "failure_threshold": self._failure_threshold,
                "last_failure_time": self._last_failure_time,
            }


# Circuit breaker instance (enabled via env var)
_cb_enabled = (
    os.environ.get("A2A_SERVER_CIRCUIT_BREAKER_ENABLED", "false").lower() == "true"
)
_cb_failure_threshold = int(
    os.environ.get("A2A_SERVER_CIRCUIT_BREAKER_FAILURE_THRESHOLD", "5")
)
_cb_recovery_timeout = float(
    os.environ.get("A2A_SERVER_CIRCUIT_BREAKER_RECOVERY_TIMEOUT", "60")
)
_circuit_breaker = (
    CircuitBreaker(
        failure_threshold=_cb_failure_threshold,
        recovery_timeout=_cb_recovery_timeout,
    )
    if _cb_enabled
    else None
)

if _circuit_breaker:
    logger.info(
        "Circuit breaker enabled: threshold=%d, recovery=%ds",
        _cb_failure_threshold,
        _cb_recovery_timeout,
    )


# -------------------------------------------------------------------------
# Concurrent Request Limiter
# -------------------------------------------------------------------------
class ConcurrentLimiter:
    """Limit concurrent requests to prevent overload."""

    def __init__(self, max_concurrent: int = 10):
        self._max_concurrent = max_concurrent
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._current_count = 0
        self._lock = threading.Lock()

    async def acquire(self):
        """Acquire permission to execute."""
        await self._semaphore.acquire()
        with self._lock:
            self._current_count += 1

    def release(self):
        """Release after execution."""
        with self._lock:
            self._current_count = max(0, self._current_count - 1)
        self._semaphore.release()

    def get_stats(self) -> dict:
        """Get limiter statistics."""
        with self._lock:
            return {
                "max_concurrent": self._max_concurrent,
                "current_count": self._current_count,
            }


# Concurrent limiter instance (enabled via env var)
_concurrent_enabled = (
    os.environ.get("A2A_SERVER_CONCURRENT_LIMIT_ENABLED", "true").lower() == "true"
)
_concurrent_max = int(os.environ.get("A2A_SERVER_CONCURRENT_LIMIT_MAX", "10"))
_concurrent_limiter = (
    ConcurrentLimiter(_concurrent_max) if _concurrent_enabled else None
)

if _concurrent_limiter:
    logger.info("Concurrent request limit enabled: max=%d", _concurrent_max)


# -------------------------------------------------------------------------
# Bootstrap Hermes environment
# -------------------------------------------------------------------------
def _bootstrap_hermes_env() -> None:
    """Load .env and ensure Hermes modules are importable."""
    hermes_home = get_hermes_home()
    env_file = hermes_home / ".env"
    if env_file.exists():
        try:
            from hermes_cli.env_loader import load_hermes_dotenv

            load_hermes_dotenv(hermes_home=str(hermes_home))
            logger.info("Loaded env from %s", env_file)
        except Exception as e:
            logger.warning("Could not load .env: %s", e)

    # Add Hermes agent project root to sys.path (for run_agent, hermes_cli imports)
    hermes_project = Path(__file__).resolve().parent.parent / "hermes-agent"
    if hermes_project.exists():
        hermes_project_str = str(hermes_project)
        if hermes_project_str not in sys.path:
            sys.path.insert(0, hermes_project_str)
        logger.debug("Added Hermes project to sys.path: %s", hermes_project_str)

    # Also add a2a plugin directory
    plugin_root = str(Path(__file__).resolve().parent)
    if plugin_root not in sys.path:
        sys.path.insert(0, plugin_root)


def _prefer_installed_a2a_sdk() -> None:
    """Avoid resolving the local plugin package as the upstream A2A SDK.

    This server script lives at ``plugins/a2a/server.py``. When launched as a
    script from a profile-linked plugin checkout, Python can resolve imports
    like ``from a2a.server...`` against this local plugin package instead of the
    installed ``a2a`` SDK, which makes ``a2a.server`` point at this file and
    breaks SDK submodule imports.
    """

    plugin_dir = Path(__file__).resolve().parent
    plugin_root = str(plugin_dir)
    plugin_init = (plugin_dir / "__init__.py").resolve()
    try:
        # Remove any sys.path entry whose ``a2a`` package resolves to this plugin.
        for entry in list(sys.path):
            try:
                candidate = (Path(entry).resolve() / "a2a" / "__init__.py")
            except Exception:
                continue
            try:
                if candidate.exists() and candidate.resolve() == plugin_init:
                    sys.path.remove(entry)
            except Exception:
                continue

        while plugin_root in sys.path:
            sys.path.remove(plugin_root)
        sys.path.append(plugin_root)

        existing = sys.modules.get("a2a")
        existing_file = getattr(existing, "__file__", "") if existing else ""
        if existing_file:
            try:
                if Path(existing_file).resolve().is_relative_to(plugin_dir):
                    sys.modules.pop("a2a", None)
            except AttributeError:
                if str(Path(existing_file).resolve()).startswith(f"{plugin_root}/"):
                    sys.modules.pop("a2a", None)
    except Exception as e:
        logger.debug("Could not reorder plugin path for SDK imports: %s", e)


_bootstrap_hermes_env()
_prefer_installed_a2a_sdk()

# -------------------------------------------------------------------------
# Session database (shared across all A2A requests)
# -------------------------------------------------------------------------
_session_db: Optional[SessionDB] = None


def _get_session_db() -> SessionDB:
    """Get or create the shared SessionDB instance."""
    global _session_db
    if _session_db is None:
        db_path = get_hermes_home() / "state.db"
        _session_db = SessionDB(db_path=db_path)
    return _session_db


# -------------------------------------------------------------------------
# A2A Server implementation
# -------------------------------------------------------------------------
from a2a.server.agent_execution import AgentExecutor
from a2a.server.agent_execution.context import RequestContext
from a2a.server.events.event_queue import EventQueue
from a2a.types import (
    AgentCard,
    Artifact,
    Message,
    Part,
    Task,
    TaskArtifactUpdateEvent,
    TaskState,
    TaskStatus,
    TaskStatusUpdateEvent,
)

try:
    from a2a.types import TextPart
except ImportError:  # a2a-sdk >= 1.0 exposes flattened protobuf Part fields
    TextPart = None


# -------------------------------------------------------------------------
# Message content extraction (robust, handles multiple A2A formats)
# -------------------------------------------------------------------------
def _extract_message_content(message) -> str:
    """
    Extract text from an A2A Message object, handling multiple formats.

    Supports:
      - message.parts[].root.text  (canonical A2A: Part.root = TextPart)
      - message.content (dict-like variant: {type: "text", text: "..."})
      - message.root.text  (nested root object)
      - Plain str fallback
    """
    if not message:
        return ""

    # Case 1: message is a plain string
    if isinstance(message, str):
        return message

    # Case 2: message has .parts (canonical A2A: List[Part])
    parts = getattr(message, "parts", None)
    if parts:
        texts = []
        for p in parts:
            # Part.root can be TextPart, FilePart, DataPart
            root = getattr(p, "root", None)
            if root is None:
                continue
            # TextPart with .text field
            if isinstance(root, TextPart):
                text = getattr(root, "text", "")
                if text:
                    texts.append(text)
            # Generic access via attrs (handles exotic Part types)
            elif hasattr(root, "text"):
                text = getattr(root, "text", "")
                if text:
                    texts.append(text)
            elif hasattr(root, "data") and isinstance(
                getattr(root, "data", None), dict
            ):
                # DataPart → stringify
                import json

                try:
                    texts.append(json.dumps(root.data))
                except Exception:
                    pass
        if texts:
            return "\n".join(texts)
        return ""

    # Case 3: message has .content (dict-like variant)
    content = getattr(message, "content", None)
    if content is not None:
        # content can be a dict {"type": "text", "text": "..."}
        if isinstance(content, dict):
            text = content.get("text") or content.get("content") or ""
            if text:
                return text
            # Could be {"type": "image", "source": ...}
            return ""
        if isinstance(content, str):
            return content

    # Case 4: message has .root (nested root object)
    root = getattr(message, "root", None)
    if root:
        if isinstance(root, str):
            return root
        text = getattr(root, "text", "")
        if text:
            return text

    # Case 5: message is a dict (e.g. raw JSON decoded)
    if isinstance(message, dict):
        # Try common keys
        for key in ("text", "content", "message"):
            val = message.get(key)
            if isinstance(val, str) and val:
                return val
            if isinstance(val, dict):
                text = val.get("text") or val.get("content") or ""
                if text:
                    return text
        return ""

    return ""


# -------------------------------------------------------------------------
# Hermes Agent factory — mirrors official PR #4952 pattern
# -------------------------------------------------------------------------
def _make_agent(
    session_id: str,
    stream_delta_callback: Optional[callable] = None,
    tool_gen_callback: Optional[callable] = None,
    session_db: SessionDB = None,
) -> Any:
    """
    Create an AIAgent instance configured for A2A platform.

    Mirrors the official PR #4952 _make_agent() pattern:
    - Uses platform="a2a" to signal A2A context
    - Enables hermes-acp toolset for ACP adapter tools
    - quiet_mode=True to suppress CLI noise
    - Resolves provider credentials from config/env
    """
    from run_agent import AIAgent
    from hermes_cli.config import load_config
    from hermes_cli.runtime_provider import resolve_runtime_provider

    main_config = load_config()
    model_cfg = main_config.get("model", {})
    a2a_config = load_a2a_config()
    runtime_cfg = getattr(a2a_config, "runtime", None)

    runtime_settings = resolve_runtime_settings(
        main_model_cfg=model_cfg,
        plugin_runtime_cfg=runtime_cfg,
        resolver=resolve_runtime_provider,
        model_override=os.environ.get("HERMES_A2A_MODEL", ""),
    )

    kwargs = {
        "platform": "a2a",
        "enabled_toolsets": ["hermes-acp"],
        "quiet_mode": True,
        "session_id": session_id,
        "model": runtime_settings["model"],
        "provider": runtime_settings["provider"],
        "api_key": runtime_settings["api_key"],
        "base_url": runtime_settings["base_url"],
        "api_mode": runtime_settings["api_mode"],
        "credential_pool": runtime_settings.get("credential_pool"),
        "session_db": session_db,
    }

    if stream_delta_callback:
        kwargs["stream_delta_callback"] = stream_delta_callback
    if tool_gen_callback:
        kwargs["tool_gen_callback"] = tool_gen_callback

    return AIAgent(**kwargs)


# -------------------------------------------------------------------------
# Synchronous agent runner (runs in thread pool)
# -------------------------------------------------------------------------
def _run_sync(
    session_id: str,
    user_message: str,
    conversation_history: list,
    stream_delta_callback: Optional[callable] = None,
    tool_gen_callback: Optional[callable] = None,
    session_db: SessionDB = None,
) -> tuple[str, list[dict], int]:
    """
    Run AIAgent.run_conversation() synchronously in a thread.

    Returns (final_response_text, messages_history, api_call_count).
    Mirrors official PR #4952 _run_sync() pattern.

    Note: Session history is now loaded by execute() and passed in via
    conversation_history to avoid duplicate DB queries.
    """
    agent = _make_agent(
        session_id=session_id,
        stream_delta_callback=stream_delta_callback,
        tool_gen_callback=tool_gen_callback,
        session_db=session_db,
    )

    result = agent.run_conversation(
        user_message=user_message,
        conversation_history=conversation_history,
    )

    final_response = result.get("final_response", "")
    messages = result.get("messages", [])
    api_calls = result.get("api_calls", 0)

    return final_response, messages, api_calls


# -------------------------------------------------------------------------
# Hermes A2A Agent Executor
# -------------------------------------------------------------------------
class HermesA2AAgentExecutor(AgentExecutor):
    """
    A2A AgentExecutor that bridges A2A protocol → Hermes AIAgent.

    Key improvements over ACP-session approach:
    - Direct AIAgent.run_conversation() — no ACP session layer
    - Streaming support via queue.Queue + TaskArtifactUpdateEvent
    - Robust message extraction (multiple A2A format variants)
    - 120s timeout (configurable via HERMES_A2A_TIMEOUT)
    """

    def __init__(self, timeout: int = 120):
        self._executor = ThreadPoolExecutor(
            max_workers=8, thread_name_prefix="a2a-hermes"
        )
        self._timeout = timeout
        logger.info("HermesA2AAgentExecutor initialised (timeout=%ds)", timeout)

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        """Handle an incoming A2A message — forward to Hermes AIAgent, stream response."""
        incoming_task_id = context.task_id or uuid.uuid4().hex[:12]
        session_id = context.context_id or incoming_task_id
        task_context_id = context.context_id or uuid.uuid4().hex[:12]

        # Check circuit breaker
        if _circuit_breaker and not _circuit_breaker.can_execute():
            logger.warning("Circuit breaker OPEN — rejecting request")
            _metrics.inc_request(success=False)
            failure_msg = _make_message(
                message_id=uuid.uuid4().hex[:12],
                role="agent",
                parts=_text_parts("Service temporarily unavailable (circuit breaker open)"),
            )
            task = _make_task(
                task_id=context.task_id or uuid.uuid4().hex[:12],
                context_id=context.context_id or uuid.uuid4().hex[:12],
                status=_make_task_status(state=_task_state_failed()),
                artifacts=[],
                history=[failure_msg],
            )
            await event_queue.enqueue_event(task)
            return

        # Acquire concurrent limit
        if _concurrent_limiter:
            await _concurrent_limiter.acquire()

        try:
            # Track request start
            _metrics.start_request()
            start_time = time.time()

            # Robust message extraction
            user_text = _extract_message_content(context.message)

            if not user_text:
                if _circuit_breaker:
                    _circuit_breaker.record_success()
                task = _make_task(
                    task_id=context.task_id or uuid.uuid4().hex[:12],
                    context_id=context.context_id or uuid.uuid4().hex[:12],
                    status=_make_task_status(state=_task_state_completed()),
                )
                await event_queue.enqueue_event(task)
                return

            # Use task_id as the A2A task ID (SDK validates this matches).
            # Use context_id as the stable session key for multi-turn continuity
            # Some peers reuse contextId across rounds but generate a new taskId per request.
            logger.info(
                "A2A → Hermes (task=%s, session=%s): %.80s",
                incoming_task_id,
                session_id,
                user_text[:80],
            )

            # Send working status
            await event_queue.enqueue_event(
                _make_task_status_update_event(
                    task_id=incoming_task_id,
                    context_id=task_context_id,
                    status=_make_task_status(state=_task_state_working()),
                )
            )

            # Streaming: use queue.Queue + thread pool (official PR pattern)
            delta_queue: queue.Queue = queue.Queue()
            accumulated = ""

            # Batch streaming: accumulate tokens before sending to reduce event frequency
            batch_chars = ""
            batch_start_time = time.time()
            BATCH_INTERVAL = 0.5  # Send at least every 0.5 seconds
            BATCH_MIN_CHARS = 50  # Or when we have 50+ characters

            def on_delta(token: str) -> None:
                """Called by AIAgent on each streaming token."""
                if token:
                    delta_queue.put(token)

            # Run agent in thread pool
            loop = asyncio.get_running_loop()

            # Load session history for multi-turn context (done once here, passed to _run_sync)
            sdb = _get_session_db()
            session_history = []
            try:
                session_history = sdb.get_messages_as_conversation(session_id)
            except Exception as e:
                logger.debug("No prior session history for %s: %s", session_id, e)

            agent_future = loop.run_in_executor(
                self._executor,
                lambda _sid=session_id, _txt=user_text, _hist=session_history, _db=sdb: (
                    _run_sync(
                        session_id=_sid,
                        user_message=_txt,
                        conversation_history=_hist,
                        stream_delta_callback=on_delta,
                        session_db=_db,
                    )
                ),
            )

            # Poll streaming tokens while agent runs — batch sends for efficiency
            while not agent_future.done():
                try:
                    token = await loop.run_in_executor(
                        None, lambda: delta_queue.get(timeout=0.05)
                    )
                    accumulated += token
                    batch_chars += token

                    # Check if we should send a batch
                    elapsed = time.time() - batch_start_time
                    should_send = (
                        len(batch_chars) >= BATCH_MIN_CHARS or elapsed >= BATCH_INTERVAL
                    )

                    if should_send and batch_chars:
                        await event_queue.enqueue_event(
                            _make_task_artifact_update_event(
                                task_id=incoming_task_id,
                                context_id=task_context_id,
                                artifact_id="response",
                                text=accumulated,
                            )
                        )
                        batch_chars = ""
                        batch_start_time = time.time()

                except queue.Empty:
                    pass  # No token yet, keep polling

            # Send any remaining batch
            if batch_chars:
                await event_queue.enqueue_event(
                    _make_task_artifact_update_event(
                        task_id=incoming_task_id,
                        context_id=task_context_id,
                        artifact_id="response",
                        text=accumulated,
                    )
                )

            # Agent finished — get final result
            try:
                final_response, messages, api_calls = await loop.run_in_executor(
                    None, lambda: agent_future.result()
                )
            except Exception:
                logger.exception("Error in A2A execute for session %s", session_id)
                raise

            # Use accumulated text if streaming produced output, otherwise use final response
            final_text = accumulated if accumulated else final_response
            # Handle None case (e.g., when API call fails)
            if final_text is None:
                final_text = ""
            final_text = str(final_text).strip()

            if not final_text:
                raise RuntimeError("Hermes produced no final response text")

            # Record metrics
            _metrics.inc_request(success=True)
            if final_text:  # Only count tokens if there's actual content
                _metrics.add_tokens(len(final_text))

            # Record circuit breaker success
            if _circuit_breaker:
                _circuit_breaker.record_success()

            # Send completed status
            msg = _make_message(
                message_id=uuid.uuid4().hex[:12],
                role="agent",
                parts=_text_parts(final_text),
            )
            task = _make_task(
                task_id=incoming_task_id,
                context_id=task_context_id,
                status=_make_task_status(state=_task_state_completed(), message=msg),
                artifacts=[],
                history=[msg],
            )
            await event_queue.enqueue_event(task)

            # Log completion with timing
            elapsed = time.time() - start_time
            logger.info(
                "A2A → Hermes completed (task=%s, session=%s, api_calls=%d, chars=%d, time=%.2fs) [metrics: %d req, %d ok, %d fail]",
                incoming_task_id,
                session_id,
                api_calls,
                len(final_text),
                elapsed,
                _metrics.total_requests,
                _metrics.successful_requests,
                _metrics.failed_requests,
            )

        except Exception as e:
            logger.exception("Error in A2A execute for session %s", session_id)

            # Record metrics
            _metrics.inc_request(success=False)

            # Record circuit breaker failure
            if _circuit_breaker:
                _circuit_breaker.record_failure()

            msg = _make_message(
                message_id=uuid.uuid4().hex[:12],
                role="agent",
                parts=_text_parts(f"Internal error: {e}"),
            )
            task = _make_task(
                task_id=incoming_task_id,
                context_id=task_context_id,
                status=_make_task_status(state=_task_state_failed(), message=msg),
                artifacts=[],
                history=[msg],
            )
            await event_queue.enqueue_event(task)

        finally:
            # Release concurrent limit
            if _concurrent_limiter:
                _concurrent_limiter.release()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        """Cancel an in-progress Hermes session."""
        task = _make_task(
            task_id=context.task_id or uuid.uuid4().hex[:12],
            context_id=context.context_id or uuid.uuid4().hex[:12],
            status=_make_task_status(state=_task_state_canceled()),
        )
        await event_queue.enqueue_event(task)
        logger.info("Cancelled A2A task %s", context.task_id)


# -------------------------------------------------------------------------
# Agent Card builder
# -------------------------------------------------------------------------
def _build_agent_card(port: int, host: str) -> AgentCard:
    """Build the Hermes A2A Agent Card."""
    card_spec = build_agent_card_spec(port, host)
    if hasattr(AgentCard, "model_validate"):
        return AgentCard.model_validate(card_spec)

    capabilities = card_spec.get("capabilities", {}) or {}
    provider_spec = card_spec.get("provider", {}) or {}
    interfaces_spec = card_spec.get("supported_interfaces") or []
    skills_spec = card_spec.get("skills") or []

    return AgentCard(
        name=card_spec.get("name", ""),
        description=card_spec.get("description", ""),
        version=card_spec.get("version", ""),
        capabilities=getattr(__import__("a2a.types", fromlist=["AgentCapabilities"]), "AgentCapabilities")(
            streaming=bool(capabilities.get("streaming")),
            push_notifications=bool(
                capabilities.get("push_notifications", capabilities.get("pushNotifications"))
            ),
            extended_agent_card=bool(
                capabilities.get("extended_agent_card", card_spec.get("supportsAuthenticatedExtendedCard"))
            ),
        ),
        default_input_modes=list(card_spec.get("defaultInputModes") or []),
        default_output_modes=list(card_spec.get("defaultOutputModes") or []),
        supported_interfaces=[
            getattr(__import__("a2a.types", fromlist=["AgentInterface"]), "AgentInterface")(
                url=iface.get("url", ""),
                protocol_binding=iface.get("protocol_binding", "JSONRPC"),
                protocol_version=iface.get("protocol_version", ""),
            )
            for iface in interfaces_spec
        ],
        provider=getattr(__import__("a2a.types", fromlist=["AgentProvider"]), "AgentProvider")(
            organization=provider_spec.get("organization", ""),
            url=provider_spec.get("url", ""),
        ),
        skills=[
            getattr(__import__("a2a.types", fromlist=["AgentSkill"]), "AgentSkill")(
                id=skill.get("id", ""),
                name=skill.get("name", ""),
                description=skill.get("description", ""),
                tags=list(skill.get("tags") or []),
            )
            for skill in skills_spec
        ],
    )


# -------------------------------------------------------------------------
# Main entry point
# -------------------------------------------------------------------------
async def main(port: int, host: str, token: Optional[str]):
    """Start the Hermes A2A Server."""
    import uvicorn
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse
    from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
    from sse_starlette.sse import EventSourceResponse
    from starlette.middleware.base import BaseHTTPMiddleware
    import asyncio
    from a2a.server.tasks.inmemory_task_store import InMemoryTaskStore

    has_legacy_jsonrpc_app = False
    try:
        from a2a.server.request_handlers.default_request_handler_v2 import (
            DefaultRequestHandlerV2 as DefaultRequestHandler,
        )
        from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
        from a2a.server.routes.agent_card_routes import create_agent_card_routes
        from starlette.applications import Starlette
        has_legacy_jsonrpc_app = False
    except ImportError:
        from a2a.server.request_handlers.default_request_handler import (
            DefaultRequestHandler,
        )
        from a2a.server.apps.jsonrpc.fastapi_app import A2AFastAPIApplication
        from a2a.types import (
            A2AError,
            A2ARequest,
            InternalError,
            InvalidParamsError,
            InvalidRequestError,
            JSONParseError,
            JSONRPCRequest,
            MethodNotFoundError,
        )
        has_legacy_jsonrpc_app = True

    a2a_config = load_a2a_config()
    audit_logger: Optional[AuditLogger] = get_audit_logger(
        config=a2a_config.observability.audit_log,
        force_recreate=True,
    )

    # Initialize Peer Health Checker
    health_checker: Optional[PeerHealthChecker] = create_health_checker(
        a2a_config.resilience.health_check
    )

    # Register configured peers for health checking
    if health_checker:
        if a2a_config.peers:
            for peer in a2a_config.peers:
                health_checker.register_peer(peer.name, peer.url)
                logger.info("Registered peer for health check: %s → %s", peer.name, peer.url)
        else:
            peer_url = os.environ.get("A2A_PEER_URL", "http://127.0.0.1:18800")
            health_checker.register_peer("example-agent", peer_url)
            logger.info("Registered peer for health check: example-agent → %s", peer_url)

    # Initialize Task Recovery Manager
    recovery_manager: Optional[TaskRecoveryManager] = create_recovery_manager(
        a2a_config.resilience.task_recovery
    )

    # Bearer token security
    bearer_scheme = HTTPBearer(auto_error=False)

    # Request timing middleware
    import time as time_module

    class TimingMiddleware(BaseHTTPMiddleware):
        """Log request duration for all /a2a/* routes."""

        async def dispatch(self, request: Request, call_next):
            if request.url.path.startswith("/a2a"):
                start = time_module.perf_counter()
                response = await call_next(request)
                duration_ms = (time_module.perf_counter() - start) * 1000
                logger.info(
                    "A2A request: %s %s -> %d (%.1fms)",
                    request.method,
                    request.url.path,
                    response.status_code,
                    duration_ms,
                )
                return response
            return await call_next(request)

    class BearerAuthMiddleware(BaseHTTPMiddleware):
        """Middleware that enforces Bearer token auth on A2A routes (excludes /health and /agent-card)."""

        async def dispatch(self, request: Request, call_next):
            from fastapi.responses import JSONResponse

            # Skip auth for health check and agent card
            if request.url.path in ("/health", "/.well-known/agent-card.json"):
                return await call_next(request)
            if token and request.url.path.startswith("/a2a"):
                creds: HTTPAuthorizationCredentials | None = await bearer_scheme(
                    request
                )
                if not creds or creds.credentials != token:
                    return JSONResponse(
                        status_code=401,
                        content={"detail": "Invalid or missing Bearer token"},
                    )
            return await call_next(request)

    class JsonRpcMethodCompatMiddleware(BaseHTTPMiddleware):
        """Wrap latest-spec sync and stream responses after handler execution."""

        async def dispatch(self, request: Request, call_next):
            if request.method != "POST" or request.url.path != "/a2a/jsonrpc":
                return await call_next(request)

            response = await call_next(request)

            original_method = getattr(request.state, "original_a2a_method", None)
            rewritten_method = getattr(request.state, "rewritten_a2a_method", None)

            if (
                not original_method
                or original_method == rewritten_method
                or getattr(response, "status_code", 0) != 200
            ):
                return response

            content_type = str(response.headers.get("content-type", "")).lower()
            is_json = "application/json" in content_type
            is_sse = "text/event-stream" in content_type
            if not is_json and not is_sse:
                return response

            body = b""
            async for chunk in response.body_iterator:
                body += chunk

            try:
                if is_json:
                    payload = json.loads(body.decode("utf-8"))
                    wrapped = wrap_latest_jsonrpc_result(payload, original_method)
                    body = json.dumps(wrapped, separators=(",", ":")).encode("utf-8")
                elif is_sse:
                    rewritten_lines: list[str] = []
                    for line in body.decode("utf-8").splitlines():
                        if line.startswith("data: "):
                            try:
                                payload = json.loads(line[6:])
                                wrapped = wrap_latest_stream_result(payload, original_method)
                                line = "data: " + json.dumps(wrapped, separators=(",", ":"))
                            except Exception:
                                pass
                        rewritten_lines.append(line)
                    body = ("\n".join(rewritten_lines) + "\n\n").encode("utf-8")
            except Exception as e:
                logger.debug("A2A response compat wrapping skipped: %s", e)

            from starlette.responses import Response

            headers = dict(response.headers)
            headers["content-length"] = str(len(body))
            return Response(
                content=body,
                status_code=response.status_code,
                headers=headers,
                media_type=response.media_type,
            )

    timeout = int(os.environ.get("HERMES_A2A_TIMEOUT", "120"))
    agent_card = _build_agent_card(port, host)
    executor = HermesA2AAgentExecutor(timeout=timeout)
    task_store = InMemoryTaskStore()

    if has_legacy_jsonrpc_app:
        http_handler = DefaultRequestHandler(
            agent_executor=executor,
            task_store=task_store,
        )
        a2a_app = A2AFastAPIApplication(
            agent_card=agent_card,
            http_handler=http_handler,
        )
        fastapi_app: FastAPI = a2a_app.build(rpc_url="/a2a/jsonrpc")
    else:
        http_handler = DefaultRequestHandler(
            agent_executor=executor,
            task_store=task_store,
            agent_card=agent_card,
            extended_agent_card=agent_card,
        )
        fastapi_app = FastAPI()
        for route in create_jsonrpc_routes(
            http_handler,
            "/a2a/jsonrpc",
            enable_v0_3_compat=True,
        ):
            fastapi_app.router.routes.append(route)
        for route in create_agent_card_routes(agent_card):
            fastapi_app.router.routes.append(route)
        a2a_app = None

    if has_legacy_jsonrpc_app:
        async def _handle_list_tasks_request(
            body: dict[str, Any], request_id: str | int | None
        ) -> JSONResponse:
            params = body.get("params", {})
            if params is None:
                params = {}
            if not isinstance(params, dict):
                return a2a_app._generate_error_response(
                    request_id,
                    A2AError(
                        root=InvalidParamsError(message="params must be an object")
                    ),
                )

            context_id = params.get("contextId")
            if context_id is not None and not isinstance(context_id, str):
                return a2a_app._generate_error_response(
                    request_id,
                    A2AError(
                        root=InvalidParamsError(message="contextId must be a string")
                    ),
                )

            tasks: list[dict[str, Any]] = []
            async with task_store.lock:
                stored_tasks = list(task_store.tasks.values())

            for task in stored_tasks:
                payload = task.model_dump(mode="json", exclude_none=True)
                if context_id and payload.get("contextId") != context_id:
                    continue
                tasks.append(payload)

            tasks.sort(key=lambda item: str(item.get("id") or ""))
            return JSONResponse(
                content={
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "tasks": tasks,
                        "nextPageToken": "",
                    },
                }
            )

        async def jsonrpc_compat_endpoint(request: Request):
            request_id = None
            try:
                raw_body = await request.body()
                rewritten_body, original_method, rewritten_method = rewrite_jsonrpc_method_aliases(
                    raw_body
                )
                request.state.original_a2a_method = original_method
                request.state.rewritten_a2a_method = rewritten_method
                if original_method and rewritten_method and original_method != rewritten_method:
                    logger.info("A2A method alias %s -> %s", original_method, rewritten_method)

                try:
                    body = json.loads(rewritten_body.decode("utf-8"))
                except Exception as e:
                    return a2a_app._generate_error_response(
                        None, A2AError(root=JSONParseError(message=str(e)))
                    )

                if isinstance(body, dict):
                    request_id = body.get("id")
                    if request_id is not None and not isinstance(request_id, str | int):
                        request_id = None

                if not a2a_app._allowed_content_length(request):
                    return a2a_app._generate_error_response(
                        request_id,
                        A2AError(root=InvalidRequestError(message="Payload too large")),
                    )

                if body.get("method") == "tasks/list":
                    return await _handle_list_tasks_request(body, request_id)

                try:
                    base_request = JSONRPCRequest.model_validate(body)
                except ValidationError as e:
                    return a2a_app._generate_error_response(
                        request_id,
                        A2AError(root=InvalidRequestError(data=json.loads(e.json()))),
                    )

                method = base_request.method
                model_class = a2a_app.METHOD_TO_MODEL.get(method)
                if not model_class:
                    return a2a_app._generate_error_response(
                        request_id, A2AError(root=MethodNotFoundError())
                    )

                try:
                    specific_request = model_class.model_validate(body)
                except ValidationError as e:
                    return a2a_app._generate_error_response(
                        request_id,
                        A2AError(root=InvalidParamsError(data=json.loads(e.json()))),
                    )

                call_context = a2a_app._context_builder.build(request)
                call_context.state["method"] = method
                a2a_request = A2ARequest(root=specific_request)
                request_obj = a2a_request.root

                if method in {"message/stream", "tasks/resubscribe"}:
                    request_obj = a2a_request.root
                    if method == "message/stream":
                        stream = a2a_app.handler.on_message_send_stream(request_obj, call_context)
                    else:
                        stream = a2a_app.handler.on_resubscribe_to_task(request_obj, call_context)

                    async def event_generator():
                        async for item in stream:
                            payload = item.root.model_dump(mode="json", exclude_none=True)
                            if original_method and original_method != rewritten_method:
                                payload = wrap_latest_stream_result(payload, original_method)
                            yield {"data": json.dumps(payload, separators=(",", ":"))}

                    headers = {}
                    if exts := call_context.activated_extensions:
                        headers["x-a2a-extensions"] = ", ".join(sorted(exts))
                    return EventSourceResponse(event_generator(), headers=headers)

                return await a2a_app._process_non_streaming_request(
                    specific_request.id, a2a_request, call_context
                )
            except Exception as e:
                logger.exception("Unhandled compat endpoint exception")
                return a2a_app._generate_error_response(
                    request_id, A2AError(root=InternalError(message=str(e)))
                )

        for route in list(fastapi_app.router.routes):
            if getattr(route, "path", None) == "/a2a/jsonrpc" and "POST" in getattr(route, "methods", set()):
                fastapi_app.router.routes.remove(route)
        fastapi_app.post("/a2a/jsonrpc")(jsonrpc_compat_endpoint)

    fastapi_app.title = "Hermes A2A Server"
    fastapi_app.description = "Hermes Agent as an A2A Server"
    fastapi_app.add_middleware(JsonRpcMethodCompatMiddleware)
    fastapi_app.add_middleware(TimingMiddleware)
    fastapi_app.add_middleware(BearerAuthMiddleware)
    if audit_logger:
        fastapi_app.add_middleware(A2AAuditMiddleware, audit_logger=audit_logger)

    # Health check endpoint with enhanced metrics
    @fastapi_app.get("/health")
    async def health():
        """Health check endpoint with detailed metrics."""
        stats = _metrics.get_stats()

        runtime_info = None
        try:
            from hermes_cli.config import load_config
            from hermes_cli.runtime_provider import resolve_runtime_provider

            main_config = load_config()
            runtime_settings = resolve_runtime_settings(
                main_model_cfg=main_config.get("model", {}),
                plugin_runtime_cfg=getattr(a2a_config, "runtime", None),
                resolver=resolve_runtime_provider,
                model_override=os.environ.get("HERMES_A2A_MODEL", ""),
            )
            runtime_info = summarize_runtime_for_health(runtime_settings)
        except Exception as e:
            runtime_info = {
                "error": str(e),
                "config_source": "runtime-resolution-failed",
                "credential_available": False,
            }

        response = {
            "status": "ok",
            "version": "2.3.0",
            "uptime_seconds": stats["uptime_seconds"],
            "requests_per_minute": stats["requests_per_minute"],
            "runtime": runtime_info,
            "metrics": {
                "total_requests": stats["total_requests"],
                "successful_requests": stats["successful_requests"],
                "failed_requests": stats["failed_requests"],
                "active_requests": stats["current_active_requests"],
                "tokens_streamed": stats["total_tokens_streamed"],
            },
        }

        # Add circuit breaker status if enabled
        if _circuit_breaker:
            response["circuit_breaker"] = _circuit_breaker.get_stats()

        # Add concurrent limiter status if enabled
        if _concurrent_limiter:
            response["concurrent_limiter"] = _concurrent_limiter.get_stats()

        # Add rate limiter status if enabled
        if _rate_limiter:
            response["rate_limiter"] = {
                "enabled": True,
                "requests_per_minute": _rate_limit_rpm,
            }

        # Add peer health check status if enabled
        if health_checker:
            response["peer_health"] = health_checker.get_summary()

        if audit_logger:
            response["audit_log"] = audit_logger.get_stats()

        # Add task recovery status if enabled
        if recovery_manager:
            response["task_recovery"] = recovery_manager.get_stats()

        return response

    # Prometheus metrics endpoint
    @fastapi_app.get("/metrics")
    async def metrics():
        """Export metrics in Prometheus format."""
        from fastapi.responses import Response

        return Response(
            content=_metrics.get_prometheus_metrics(),
            media_type="text/plain",
        )

    # Task recovery endpoint
    @fastapi_app.get("/recovery")
    async def recovery_status():
        """Get task recovery status and incomplete tasks."""
        if not recovery_manager:
            return {"enabled": False}

        stats = recovery_manager.get_stats()
        incomplete = recovery_manager.get_incomplete_tasks()

        return {
            "enabled": True,
            "stats": stats,
            "incomplete_tasks": [cp.to_dict() for cp in incomplete],
        }

    # Rate limiting middleware
    if _rate_limiter:

        @fastapi_app.middleware("http")
        async def rate_limit_middleware(request: Request, call_next):
            from fastapi.responses import JSONResponse

            # Skip rate limiting for health/metrics endpoints
            if request.url.path in (
                "/health",
                "/metrics",
                "/.well-known/agent-card.json",
            ):
                return await call_next(request)

            # Get client ID (IP address)
            client_id = request.client.host if request.client else "unknown"

            # Check rate limit
            if not _rate_limiter.is_allowed(client_id):
                remaining = _rate_limiter.get_remaining(client_id)
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": "Rate limit exceeded",
                        "remaining": remaining,
                        "retry_after": 60,
                    },
                    headers={"X-RateLimit-Remaining": str(remaining)},
                )

            response = await call_next(request)
            remaining = _rate_limiter.get_remaining(client_id)
            response.headers["X-RateLimit-Remaining"] = str(remaining)
            return response

    @fastapi_app.on_event("shutdown")
    async def shutdown_event():
        """Graceful shutdown: clean up HTTP client connections, health checker, and recovery manager."""
        logger.info("Shutting down Hermes A2A Server...")

        # Stop health checker
        if health_checker:
            logger.info("Stopping peer health checker...")
            health_checker.stop()

        # Stop recovery manager (saves all checkpoints)
        if recovery_manager:
            logger.info("Stopping task recovery manager...")
            recovery_manager.stop()

        try:
            from tools.a2a_tools import _get_http_client

            client = _get_http_client()
            if not client.is_closed:
                client.close()
                logger.info("HTTP client closed")
        except Exception as e:
            logger.warning("Error closing HTTP client: %s", e)

    logger.info("Starting Hermes A2A Server on %s:%d", host, port)
    logger.info("A2A JSON-RPC endpoint: http://%s:%d/a2a/jsonrpc", host, port)
    logger.info("Agent Card: http://%s:%d/.well-known/agent-card.json", host, port)
    if token:
        logger.info("A2A Bearer authentication ENABLED")
    logger.info("Request timeout: %ds", timeout)

    # Start peer health checker
    if health_checker:
        health_checker.start()
        logger.info(
            "Peer health checker started (checking %d peer(s))",
            len(health_checker.get_all_statuses()),
        )

    # Start task recovery manager
    if recovery_manager:
        recovery_manager.start()
        logger.info("Task recovery manager started")

        # Auto-recover incomplete tasks
        if recovery_manager.config.auto_recovery:
            logger.info("Auto-recovery enabled, checking for incomplete tasks...")

            # Run recovery in background (non-blocking)
            async def recover_background():
                async def recovery_callback(checkpoint):
                    """Recovery callback - just log for now, can be extended to auto-retry"""
                    logger.info(
                        "Recovered task %s: %s (age=%.1fm, api_calls=%d)",
                        checkpoint.task_id,
                        checkpoint.user_message[:50],
                        checkpoint.age_seconds / 60,
                        checkpoint.api_calls,
                    )
                    return {"recovered": True, "message": checkpoint.user_message}

                results = await recovery_manager.recover_tasks(recovery_callback)
                logger.info("Task recovery complete: %d tasks processed", len(results))

            # Schedule background recovery
            asyncio.create_task(recover_background())

    config = uvicorn.Config(
        fastapi_app,
        host=host,
        port=port,
        log_level="info",
    )
    server = uvicorn.Server(config)
    server.trap_exit = True
    await server.serve()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Hermes A2A Server")
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port to listen on (default: from HERMES_A2A_PORT env or 18802)",
    )
    parser.add_argument(
        "--host",
        type=str,
        default=None,
        help="Host to bind (default: from HERMES_A2A_HOST env or 0.0.0.0)",
    )
    parser.add_argument(
        "--token",
        type=str,
        default=None,
        help="Bearer token for inbound A2A auth (default: HERMES_A2A_TOKEN env var)",
    )
    args = parser.parse_args()

    port = args.port or int(os.environ.get("HERMES_A2A_PORT", "18802"))
    host = args.host or os.environ.get("HERMES_A2A_HOST", "0.0.0.0")
    token = args.token or os.environ.get("HERMES_A2A_TOKEN")

    try:
        asyncio.run(main(port, host, token))
    except KeyboardInterrupt:
        logger.info("Shutting down Hermes A2A Server")
