from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import unquote, urlparse

import httpx
from google.protobuf import json_format
from google.protobuf.struct_pb2 import Struct, Value
from google.protobuf.timestamp_pb2 import Timestamp
from starlette.applications import Starlette
from starlette.authentication import AuthCredentials
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import BaseRoute, Mount, Route

from a2a.auth.user import User
from a2a.client import A2ACardResolver, ClientConfig, ClientFactory
from a2a.server.agent_execution.agent_executor import AgentExecutor
from a2a.server.agent_execution.context import RequestContext
from a2a.server.context import ServerCallContext
from a2a.server.events.event_queue import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import BasePushNotificationSender, InMemoryPushNotificationConfigStore
from a2a.server.tasks.inmemory_task_store import InMemoryTaskStore
from a2a.server.tasks.task_updater import TaskUpdater

try:
    from a2a.server.apps import A2AStarletteApplication

    _HAS_SERVER_APPS = True
except ImportError:
    A2AStarletteApplication = None  # type: ignore[assignment]
    _HAS_SERVER_APPS = False

try:
    from a2a.server.routes import (
        create_agent_card_routes,
        create_jsonrpc_routes,
        create_rest_routes,
    )

    _HAS_SERVER_ROUTES = True
except ImportError:
    create_agent_card_routes = None  # type: ignore[assignment]
    create_jsonrpc_routes = None  # type: ignore[assignment]
    create_rest_routes = None  # type: ignore[assignment]
    _HAS_SERVER_ROUTES = False

from a2a.types import (
    Artifact,
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    HTTPAuthSecurityScheme,
    AuthenticationInfo,
    CancelTaskRequest,
    DeleteTaskPushNotificationConfigRequest,
    GetTaskPushNotificationConfigRequest,
    GetTaskRequest,
    Message,
    ListTasksRequest,
    ListTaskPushNotificationConfigsRequest,
    Part,
    Role,
    SecurityRequirement,
    SecurityScheme,
    SubscribeToTaskRequest,
    Task,
    TaskPushNotificationConfig,
    TaskState,
    TaskStatus,
)

try:
    from a2a.types.a2a_pb2 import SendMessageConfiguration
except ImportError:
    SendMessageConfiguration = None  # type: ignore[assignment]

try:
    from sqlalchemy.ext.asyncio import create_async_engine
except ImportError:
    create_async_engine = None  # type: ignore[assignment]

try:
    from a2a.server.tasks.database_push_notification_config_store import (
        DatabasePushNotificationConfigStore,
    )
    from a2a.server.tasks.database_task_store import DatabaseTaskStore
except ImportError:
    DatabasePushNotificationConfigStore = None  # type: ignore[assignment]
    DatabaseTaskStore = None  # type: ignore[assignment]
from gateway.config import PlatformConfig
from gateway.platforms.base import BasePlatformAdapter, SendResult
from hermes_constants import get_hermes_home

_PROTOBUF_SDK = not hasattr(Message, "model_fields")
_TRANSPORT_JSONRPC = "JSONRPC"

logger = logging.getLogger(__name__)

_STATE: dict[str, Any] = {}
_STATE_LOCK = threading.Lock()




def _ensure_a2a_platform_registered() -> None:
    try:
        from gateway.platform_registry import PlatformEntry, platform_registry

        if platform_registry.is_registered("a2a"):
            return
        platform_registry.register(
            PlatformEntry(
                name="a2a",
                label="A2A",
                adapter_factory=lambda cfg: _HermesA2AAdapter(cfg),
                check_fn=lambda: not (_require_bearer_auth() and _fail_start_without_token() and not _get_token()),
                validate_config=lambda cfg: not (_require_bearer_auth() and _fail_start_without_token() and not _get_token()),
                setup_fn=lambda: None,
                required_env=["HERMES_A2A_TOKEN"],
                install_hint="Install the official a2a-sdk[http-server] dependency.",
                max_message_length=32768,
                allow_update_command=False,
                platform_hint="You are using the Hermes A2A platform.",
            )
        )
    except Exception:
        logger.debug("Failed to pre-register A2A platform", exc_info=True)


def _plugin_root() -> Path:
    return Path(__file__).resolve().parent


def _normalize_agent_address(value: str) -> str:
    return str(value or "").strip().rstrip("/")


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        import yaml
    except Exception:
        return {}
    if not path.exists():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _load_config() -> dict[str, Any]:
    return _load_yaml(get_hermes_home() / "plugins" / "hermes_a2a" / "config.yaml")


def _get_env_value(name: str) -> str:
    value = str(os.getenv(name, "")).strip()
    if value:
        return value

    env_path = get_hermes_home() / ".env"
    if not env_path.exists():
        return ""

    try:
        for raw_line in env_path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, raw_value = line.partition("=")
            if key.strip() != name:
                continue
            return raw_value.strip().strip("\"'")
    except Exception:
        return ""

    return ""


def _get_cfg(section: str, key: str, default: Any = None) -> Any:
    cfg = _load_config()
    section_data = cfg.get(section)
    if not isinstance(section_data, dict):
        return default
    return section_data.get(key, default)


def _server_bind() -> tuple[str, int]:
    cfg = _load_config()
    server = cfg.get("server")
    if not isinstance(server, dict):
        server = {}
    host = str(server.get("host") or "0.0.0.0")
    try:
        port = int(server.get("port") or 18803)
    except (TypeError, ValueError):
        port = 18803
    return host, port


def _public_base_url() -> str:
    cfg = _load_config()
    server = cfg.get("server")
    if not isinstance(server, dict):
        server = {}
    base = str(server.get("public_base_url") or "").strip()
    if base:
        return base.rstrip("/")
    host = str(server.get("public_host") or "127.0.0.1").strip() or "127.0.0.1"
    try:
        port = int(server.get("port") or 18803)
    except (TypeError, ValueError):
        port = 18803
    return f"http://{host}:{port}"


def _get_token() -> str:
    cfg = _load_config()
    server = cfg.get("server")
    token_env = "HERMES_A2A_TOKEN"
    if isinstance(server, dict):
        token_env = str(server.get("token_env") or token_env).strip() or token_env
    return _get_env_value(token_env)


def _require_bearer_auth() -> bool:
    server = _load_config().get("server")
    if not isinstance(server, dict):
        return True
    raw = server.get("require_bearer_auth", True)
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in {"0", "false", "no", "off"}


def _allow_anonymous_agent_card() -> bool:
    server = _load_config().get("server")
    if not isinstance(server, dict):
        return True
    raw = server.get("allow_anonymous_agent_card", True)
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in {"0", "false", "no", "off"}


def _fail_start_without_token() -> bool:
    server = _load_config().get("server")
    if not isinstance(server, dict):
        return True
    raw = server.get("fail_start_without_token", True)
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in {"0", "false", "no", "off"}


def _toolset_capabilities() -> list[str]:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return []
    enabled = runtime.get("enabled_toolsets") or []
    if isinstance(enabled, list):
        return [str(item) for item in enabled if str(item).strip()]
    return []


def _inbound_llm_timeout_seconds() -> float | None:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return None
    raw = runtime.get("llm_timeout_seconds")
    if raw in (None, ""):
        return None
    try:
        timeout = float(raw)
    except (TypeError, ValueError):
        return None
    return timeout if timeout > 0 else None


def _inbound_session_id_prefix() -> str:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return "a2a-inbound"
    prefix = str(runtime.get("session_id_prefix") or "").strip()
    return prefix or "a2a-inbound"


def _inbound_use_main_toolsets() -> bool:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return True
    raw = runtime.get("use_main_toolsets", True)
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in {"0", "false", "no", "off"}


def _inbound_platform_tool_key() -> str:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return "api_server"
    value = str(runtime.get("platform_tool_key") or "").strip()
    return value or "api_server"


def _inbound_enabled_toolsets() -> list[str]:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return []
    enabled = runtime.get("enabled_toolsets") or []
    if not isinstance(enabled, list):
        return []
    return [str(item).strip() for item in enabled if str(item).strip()]


def _inbound_disabled_toolsets() -> list[str]:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return []
    disabled = runtime.get("disabled_toolsets") or []
    if not isinstance(disabled, list):
        return []
    return [str(item).strip() for item in disabled if str(item).strip()]


def _inbound_skip_memory() -> bool:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return False
    raw = runtime.get("skip_memory", False)
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _inbound_skip_context_files() -> bool:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return False
    raw = runtime.get("skip_context_files", False)
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _inbound_max_iterations() -> int:
    runtime = _load_config().get("runtime")
    if isinstance(runtime, dict):
        raw = runtime.get("max_iterations")
        try:
            value = int(raw)
            if value > 0:
                return value
        except (TypeError, ValueError):
            pass
    return 24


def _outbound_client_timeout_seconds() -> float:
    runtime = _load_config().get("runtime")
    if isinstance(runtime, dict):
        raw = runtime.get("client_timeout_seconds")
        if raw not in (None, ""):
            try:
                timeout = float(raw)
                if timeout > 0:
                    return timeout
            except (TypeError, ValueError):
                pass
    return 180.0


def _outbound_poll_interval_seconds() -> float:
    runtime = _load_config().get("runtime")
    if isinstance(runtime, dict):
        raw = runtime.get("client_poll_interval_seconds")
        if raw not in (None, ""):
            try:
                interval = float(raw)
                if interval > 0:
                    return interval
            except (TypeError, ValueError):
                pass
    return 2.0


def _persistence_enabled() -> bool:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return True
    raw = runtime.get("persistence_enabled", True)
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in {"0", "false", "no", "off"}


def _recover_incomplete_tasks_as_failed() -> bool:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return True
    raw = runtime.get("recover_incomplete_tasks_as_failed", True)
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in {"0", "false", "no", "off"}


def _database_path() -> Path:
    runtime = _load_config().get("runtime")
    if isinstance(runtime, dict):
        raw = str(runtime.get("database_path") or "").strip()
        if raw:
            return Path(raw).expanduser()
    return get_hermes_home() / "plugins" / "hermes_a2a" / "data" / "a2a.sqlite3"


def _database_url() -> str:
    path = _database_path().resolve()
    return f"sqlite+aiosqlite:///{path}"


def _persistence_available() -> bool:
    return (
        create_async_engine is not None
        and DatabaseTaskStore is not None
        and DatabasePushNotificationConfigStore is not None
    )


class _A2ABearerUser(User):
    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def user_name(self) -> str:
        return _authenticated_owner_name()


def _authenticated_owner_name() -> str:
    return "a2a-bearer"


def _public_transport_url() -> str:
    return f"{_public_base_url()}/a2a/jsonrpc"


def _extract_bearer_token(request: Request) -> str:
    header = str(request.headers.get("authorization") or "").strip()
    if not header:
        return ""
    parts = header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return ""
    return parts[1].strip()


def _auth_error_response(message: str, status_code: int = 401) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": status_code, "message": message}},
        status_code=status_code,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _mark_request_authenticated(request: Request) -> None:
    request.scope["auth"] = AuthCredentials(["authenticated"])
    request.scope["user"] = _A2ABearerUser()


def _build_server_context(request: Request) -> ServerCallContext:
    state: dict[str, Any] = {"headers": dict(request.headers)}
    if "auth" in request.scope:
        state["auth"] = request.scope["auth"]
    auth = request.scope.get("auth")
    scopes = getattr(auth, "scopes", None)
    if isinstance(scopes, (list, tuple, set)) and "authenticated" in scopes:
        return ServerCallContext(
            user=_A2ABearerUser(),
            state=state,
        )
    return ServerCallContext(state=state)


def _validate_auth_configuration() -> None:
    if not _require_bearer_auth():
        return
    if _get_token():
        return
    if _fail_start_without_token():
        raise RuntimeError(
            "A2A bearer auth is enabled but no server token is configured in token_env/HERMES_A2A_TOKEN"
        )
    logger.warning(
        "A2A bearer auth is enabled but server token is missing; inbound auth enforcement is disabled"
    )


def _build_card_security_schemes() -> dict[str, Any]:
    if not _require_bearer_auth():
        return {}
    if _PROTOBUF_SDK:
        return {
            "bearerAuth": SecurityScheme(
                http_auth_security_scheme=HTTPAuthSecurityScheme(
                    scheme="bearer",
                    bearer_format="opaque-token",
                )
            )
        }
    return {
        "bearerAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "opaque-token",
        }
    }


def _build_card_security_requirements() -> list[Any]:
    if not _require_bearer_auth():
        return []
    if _PROTOBUF_SDK:
        requirement = SecurityRequirement()
        requirement.schemes["bearerAuth"].list.append("")
        return [requirement]
    return [{"bearerAuth": []}]


def _apply_card_security(card: AgentCard, *, include_requirements: bool) -> AgentCard:
    schemes = _build_card_security_schemes()
    requirements = _build_card_security_requirements() if include_requirements else []
    if _PROTOBUF_SDK:
        if schemes:
            for name, scheme in schemes.items():
                card.security_schemes[name].CopyFrom(scheme)
        if requirements:
            card.security_requirements.extend(requirements)
        return card

    if schemes:
        card.security_schemes = schemes
    if requirements:
        card.security_requirements = requirements
    return card


def _task_state_name(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip().lower()
    try:
        return str(int(value))
    except Exception:
        return str(value).strip().lower()


def _is_terminal_task_state(value: Any) -> bool:
    state = _task_state_name(value)
    return state in {
        "completed",
        "failed",
        "canceled",
        "rejected",
        str(getattr(TaskState, "TASK_STATE_COMPLETED", "")),
        str(getattr(TaskState, "TASK_STATE_FAILED", "")),
        str(getattr(TaskState, "TASK_STATE_CANCELED", "")),
        str(getattr(TaskState, "TASK_STATE_REJECTED", "")),
    }


async def _dispose_persistent_backend_async() -> None:
    backend = _STATE.get("persistent_backend")
    if not backend:
        return
    engine = backend.get("engine")
    if engine is not None:
        with contextlib.suppress(Exception):
            await engine.dispose()
    with _STATE_LOCK:
        _STATE.pop("persistent_backend", None)


async def _ensure_persistent_backend_async() -> tuple[Any, Any]:
    if not _persistence_enabled() or not _persistence_available():
        return InMemoryTaskStore(), InMemoryPushNotificationConfigStore()

    db_url = _database_url()
    cached = _STATE.get("persistent_backend")
    if cached and cached.get("db_url") == db_url:
        return cached["task_store"], cached["push_config_store"]

    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_async_engine(db_url)
    task_store = DatabaseTaskStore(
        engine=engine,
    )
    push_config_store = DatabasePushNotificationConfigStore(
        engine=engine,
    )
    await task_store.initialize()
    await push_config_store.initialize()
    backend = {
        "db_url": db_url,
        "engine": engine,
        "task_store": task_store,
        "push_config_store": push_config_store,
        "recovered": False,
    }
    with _STATE_LOCK:
        previous = _STATE.get("persistent_backend")
        _STATE["persistent_backend"] = backend
    if previous and previous.get("engine") is not None:
        with contextlib.suppress(Exception):
            await previous["engine"].dispose()
    return task_store, push_config_store


def _recovery_message(task_id: str, context_id: str) -> Message:
    text = "Task marked failed after server restart before completion."
    if _PROTOBUF_SDK:
        return Message(
            role=Role.ROLE_AGENT,
            task_id=task_id,
            context_id=context_id,
            message_id=str(uuid.uuid4()),
            parts=[Part(text=text)],
        )
    return Message(
        role=Role.agent,
        taskId=task_id,
        contextId=context_id,
        messageId=str(uuid.uuid4()),
        parts=[Part(text=text)],
    )


def _mark_task_failed_after_restart(task: Any) -> None:
    task_id = _task_identifier(task)
    context_id = _task_context_id(task)
    message = _recovery_message(task_id, context_id)
    if _PROTOBUF_SDK:
        task.status.state = TaskState.TASK_STATE_FAILED
        task.status.message.CopyFrom(message)
        ts = Timestamp()
        ts.FromDatetime(datetime.now(timezone.utc))
        task.status.timestamp.CopyFrom(ts)
        return
    task.status = TaskStatus(
        state=TaskState.failed,
        message=message,
    )


async def _recover_incomplete_tasks_async() -> int:
    if not _persistence_enabled() or not _recover_incomplete_tasks_as_failed():
        return 0
    if not _persistence_available():
        logger.warning("Persistent A2A storage requested but SQL backend is unavailable; skipping recovery")
        return 0

    cached = _STATE.get("persistent_backend")
    if cached and cached.get("recovered"):
        return 0

    task_store, _push_config_store = await _ensure_persistent_backend_async()
    context = ServerCallContext()
    page_token = ""
    recovered = 0
    while True:
        request = ListTasksRequest(page_size=200)
        if page_token:
            request.page_token = page_token
        response = await task_store.list(request, context)
        for task in getattr(response, "tasks", []) or []:
            if _is_terminal_task_state(_task_status_state(task)):
                continue
            _mark_task_failed_after_restart(task)
            await task_store.save(task, context)
            recovered += 1
        page_token = str(getattr(response, "next_page_token", "") or "")
        if not page_token:
            break

    with _STATE_LOCK:
        backend = _STATE.get("persistent_backend")
        if backend is not None:
            backend["recovered"] = True
    return recovered


def _get_storage_backend() -> tuple[Any, Any]:
    if not _persistence_enabled():
        return InMemoryTaskStore(), InMemoryPushNotificationConfigStore()
    if not _persistence_available():
        logger.warning("Persistent A2A storage requested but SQL backend is unavailable; falling back to in-memory stores")
        return InMemoryTaskStore(), InMemoryPushNotificationConfigStore()
    return _run_sync_or_async(_ensure_persistent_backend_async)


def initialize_runtime_storage(recover: bool = True) -> int:
    if not _persistence_enabled():
        return 0
    _run_sync_or_async(_ensure_persistent_backend_async)
    if not recover:
        return 0
    try:
        return int(_run_sync_or_async(_recover_incomplete_tasks_async) or 0)
    except Exception:
        logger.exception("Failed to recover persisted A2A tasks during startup")
        return 0


class _HermesA2AContextBuilder:
    def build(self, request: Request) -> ServerCallContext:
        return _build_server_context(request)


def _wrap_rpc_route_with_bearer_auth(route: BaseRoute) -> BaseRoute:
    if not isinstance(route, Route):
        return route
    endpoint = route.endpoint

    async def _guarded_endpoint(request: Request):
        if not _require_bearer_auth():
            return await endpoint(request)
        expected = _get_token()
        if not expected:
            if _fail_start_without_token():
                return _auth_error_response(
                    "Bearer authentication is enabled but server token is not configured",
                    503,
                )
            return await endpoint(request)
        token = _extract_bearer_token(request)
        if not token:
            return _auth_error_response("Missing bearer token", 401)
        if token != expected:
            return _auth_error_response("Invalid bearer token", 403)
        _mark_request_authenticated(request)
        return await endpoint(request)

    return Route(
        path=route.path,
        endpoint=_guarded_endpoint,
        methods=list(route.methods or []),
        name=route.name,
        include_in_schema=route.include_in_schema,
    )


def _build_agent_card_routes(card: AgentCard) -> list[BaseRoute]:
    if create_agent_card_routes is None:
        return []
    routes = list(
        create_agent_card_routes(
            card,
            card_url="/.well-known/agent-card.json",
        )
    )
    if _allow_anonymous_agent_card():
        return routes

    guarded: list[BaseRoute] = []
    for route in routes:
        if not isinstance(route, Route):
            guarded.append(route)
            continue
        endpoint = route.endpoint

        async def _guarded_card(request: Request, _endpoint=endpoint):
            expected = _get_token()
            if not expected:
                if _fail_start_without_token():
                    return _auth_error_response(
                        "Bearer authentication is enabled but server token is not configured",
                        503,
                    )
                return await _endpoint(request)
            token = _extract_bearer_token(request)
            if not token:
                return _auth_error_response("Missing bearer token", 401)
            if token != expected:
                return _auth_error_response("Invalid bearer token", 403)
            return await _endpoint(request)

        guarded.append(
            Route(
                path=route.path,
                endpoint=_guarded_card,
                methods=list(route.methods or []),
                name=route.name,
                include_in_schema=route.include_in_schema,
            )
        )
    return guarded


async def _can_reach_local_server(host: str, port: int) -> bool:
    base = _public_base_url().rstrip("/")
    if not base:
        base = f"http://127.0.0.1:{port}"
    try:
        async with httpx.AsyncClient(timeout=2) as client:
            response = await client.get(f"{base}/.well-known/agent-card.json")
        return response.status_code == 200
    except Exception:
        return False


def _build_agent_card() -> AgentCard:
    base_url = _public_base_url()
    transport_url = _public_transport_url()
    if _PROTOBUF_SDK:
        card = AgentCard(
            name="Hermes A2A",
            description="Hermes A2A platform backed by the official A2A Python SDK.",
            version="1.0.0",
        )
        card.capabilities.streaming = True
        card.capabilities.push_notifications = True
        card.capabilities.extended_agent_card = True
        card.default_input_modes.append("text")
        card.default_output_modes.extend(["text", "task-status"])
        card.supported_interfaces.add(
            url=transport_url,
            protocol_binding=_TRANSPORT_JSONRPC,
            protocol_version="1.0.0",
        )
        card.provider.url = base_url
        card.provider.organization = "Hermes"
        card.skills.add(
            id="a2a-agent-calling",
            name="A2A Agent Calling",
            description="Call remote A2A agents and expose Hermes as an A2A agent.",
        )
        card.skills[0].tags.extend(["a2a", "hermes"])
        card.skills[0].examples.extend(["hello", "summarize this text"])
        card.skills[0].input_modes.append("text")
        card.skills[0].output_modes.extend(["text", "task-status"])
        return _apply_card_security(card, include_requirements=False)

    card = AgentCard(
        name="Hermes A2A",
        description="Hermes A2A platform backed by the official A2A Python SDK.",
        version="1.0.0",
        url=f"{base_url}/.well-known/agent-card.json",
        protocol_version="1.0.0",
        preferred_transport=_TRANSPORT_JSONRPC,
        capabilities=AgentCapabilities(
            streaming=True,
            push_notifications=True,
            extended_agent_card=True,
        ),
        default_input_modes=["text"],
        default_output_modes=["text", "task-status"],
        skills=[
            AgentSkill(
                id="a2a-agent-calling",
                name="A2A Agent Calling",
                description="Call remote A2A agents and expose Hermes as an A2A agent.",
                tags=["a2a", "hermes"],
                examples=["hello", "summarize this text"],
                input_modes=["text"],
                output_modes=["text", "task-status"],
            )
        ],
        additional_interfaces=[
            AgentInterface(transport=_TRANSPORT_JSONRPC, url=transport_url),
        ],
    )
    return _apply_card_security(card, include_requirements=False)


def _build_extended_agent_card() -> AgentCard:
    if _PROTOBUF_SDK:
        card = AgentCard()
        card.CopyFrom(_build_agent_card())
        return _apply_card_security(card, include_requirements=_require_bearer_auth())

    card = AgentCard(**json.loads(json.dumps(_build_agent_card().model_dump(by_alias=True))))
    return _apply_card_security(card, include_requirements=_require_bearer_auth())


def _build_request_handler(llm: Any | None = None) -> DefaultRequestHandler:
    task_store, push_config_store = _get_storage_backend()
    executor = _HermesA2AExecutor(llm=llm, task_store=task_store)
    push_sender = BasePushNotificationSender(
        httpx.AsyncClient(timeout=_outbound_client_timeout_seconds()),
        push_config_store,
    )
    handler_kwargs = {
        "agent_executor": executor,
        "task_store": task_store,
        "push_config_store": push_config_store,
        "push_sender": push_sender,
    }
    if _PROTOBUF_SDK:
        handler_kwargs["agent_card"] = _build_agent_card()
        handler_kwargs["extended_agent_card"] = _build_extended_agent_card()
    handler = DefaultRequestHandler(**handler_kwargs)
    _install_safe_active_task_registry_cleanup(handler)
    return handler


async def _cancel_and_wait(task: Any, *, timeout: float = 2.0) -> None:
    if not isinstance(task, asyncio.Task):
        return
    if not task.done():
        task.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await asyncio.wait_for(task, timeout=timeout)


async def _wait_task_exit(task: Any, *, timeout: float = 0.2) -> bool:
    if not isinstance(task, asyncio.Task):
        return True
    if task.done():
        return True
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        return task.done()
    except Exception:
        return True
    return True


async def _shutdown_active_task_runtime(active_task: Any) -> None:
    request_queue = getattr(active_task, "_request_queue", None)
    if request_queue is not None:
        shutdown = getattr(request_queue, "shutdown", None)
        if callable(shutdown):
            with contextlib.suppress(Exception):
                shutdown(immediate=True)

    for attr_name in ("_event_queue_agent", "_event_queue_subscribers"):
        queue = getattr(active_task, attr_name, None)
        close = getattr(queue, "close", None)
        if callable(close):
            with contextlib.suppress(Exception):
                await asyncio.wait_for(close(immediate=True), timeout=2)

    await _cancel_and_wait(getattr(active_task, "_producer_task", None))
    await _cancel_and_wait(getattr(active_task, "_consumer_task", None))

    finished = getattr(active_task, "_is_finished", None)
    if isinstance(finished, asyncio.Event):
        finished.set()


async def _settle_active_task_runtime(active_task: Any, *, settle_timeout: float = 0.2) -> None:
    producer_task = getattr(active_task, "_producer_task", None)
    consumer_task = getattr(active_task, "_consumer_task", None)
    producer_done = await _wait_task_exit(producer_task, timeout=settle_timeout)
    consumer_done = await _wait_task_exit(consumer_task, timeout=settle_timeout)
    if producer_done and consumer_done:
        return
    await _shutdown_active_task_runtime(active_task)


def _install_safe_active_task_registry_cleanup(handler: Any) -> None:
    registry = getattr(handler, "_active_task_registry", None)
    if registry is None or getattr(registry, "_hermes_safe_cleanup_installed", False):
        return

    cleanup_tasks = getattr(registry, "_cleanup_tasks", None)
    remove_task = getattr(registry, "_remove_task", None)
    if not isinstance(cleanup_tasks, set) or not callable(remove_task):
        return

    async def _cleanup_then_remove(active_task: Any) -> None:
        await _settle_active_task_runtime(active_task)
        await remove_task(active_task.task_id)

    def _safe_on_active_task_cleanup(active_task: Any) -> None:
        logger.debug("Hermes safe cleanup scheduled for active task %s", getattr(active_task, "task_id", ""))
        task = asyncio.create_task(
            _cleanup_then_remove(active_task),
            name=f"cleanup:{getattr(active_task, 'task_id', 'unknown')}",
        )
        cleanup_tasks.add(task)
        task.add_done_callback(cleanup_tasks.discard)

    registry._on_active_task_cleanup = _safe_on_active_task_cleanup
    registry._hermes_safe_cleanup_installed = True


async def _drain_handler_runtime(handler: Any) -> None:
    if handler is None:
        return

    running_agents = getattr(handler, "_running_agents", None)
    running_agents_lock = getattr(handler, "_running_agents_lock", None)
    queue_manager = getattr(handler, "_queue_manager", None)
    background_tasks = getattr(handler, "_background_tasks", None)
    active_task_registry = getattr(handler, "_active_task_registry", None)

    task_ids: list[str] = []
    producer_items: list[tuple[str, asyncio.Task]] = []
    active_tasks: list[Any] = []
    cleanup_tasks: list[asyncio.Task] = []

    registry_tasks = getattr(active_task_registry, "_active_tasks", None)
    if isinstance(registry_tasks, dict):
        active_tasks = list(registry_tasks.values())

    registry_cleanup_tasks = getattr(active_task_registry, "_cleanup_tasks", None)
    if isinstance(registry_cleanup_tasks, set):
        cleanup_tasks = [
            task for task in registry_cleanup_tasks if isinstance(task, asyncio.Task)
        ]

    for active_task in active_tasks:
        await _shutdown_active_task_runtime(active_task)

    for cleanup_task in cleanup_tasks:
        await _cancel_and_wait(cleanup_task)

    if isinstance(registry_tasks, dict):
        registry_tasks.clear()
    if isinstance(registry_cleanup_tasks, set):
        registry_cleanup_tasks.clear()

    if isinstance(running_agents, dict) and isinstance(running_agents_lock, asyncio.Lock):
        async with running_agents_lock:
            producer_items = [
                (str(task_id), task)
                for task_id, task in running_agents.items()
                if isinstance(task, asyncio.Task)
            ]
    elif isinstance(running_agents, dict):
        producer_items = [
            (str(task_id), task)
            for task_id, task in running_agents.items()
            if isinstance(task, asyncio.Task)
        ]

    for task_id, producer_task in producer_items:
        task_ids.append(task_id)
        if not producer_task.done():
            producer_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await asyncio.wait_for(producer_task, timeout=2)

    if isinstance(queue_manager, object):
        for task_id in task_ids:
            close = getattr(queue_manager, "close", None)
            if callable(close):
                with contextlib.suppress(Exception):
                    await close(task_id)

        task_queue = getattr(queue_manager, "_task_queue", None)
        if isinstance(task_queue, dict):
            for task_id in list(task_queue.keys()):
                close = getattr(queue_manager, "close", None)
                if callable(close):
                    with contextlib.suppress(Exception):
                        await close(task_id)

    if isinstance(running_agents, dict):
        running_agents.clear()

    background_list = list(background_tasks) if isinstance(background_tasks, set) else []
    for task in background_list:
        if isinstance(task, asyncio.Task) and not task.done():
            task.cancel()

    for task in background_list:
        if isinstance(task, asyncio.Task):
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(task, timeout=2)

    if isinstance(background_tasks, set):
        background_tasks.clear()


def _wrap_protected_route(route: BaseRoute) -> BaseRoute:
    if isinstance(route, Mount):
        wrapped_routes = [_wrap_protected_route(child) for child in route.routes]
        return Mount(
            path=route.path,
            routes=wrapped_routes,
            name=route.name,
        )
    if not isinstance(route, Route):
        return route
    endpoint = route.endpoint

    async def _guarded_endpoint(request: Request):
        if not _require_bearer_auth():
            return await endpoint(request)
        expected = _get_token()
        if not expected:
            if _fail_start_without_token():
                return _auth_error_response(
                    "Bearer authentication is enabled but server token is not configured",
                    503,
                )
            return await endpoint(request)
        token = _extract_bearer_token(request)
        if not token:
            return _auth_error_response("Missing bearer token", 401)
        if token != expected:
            return _auth_error_response("Invalid bearer token", 403)
        _mark_request_authenticated(request)
        return await endpoint(request)

    return Route(
        path=route.path,
        endpoint=_guarded_endpoint,
        methods=list(route.methods or []),
        name=route.name,
        include_in_schema=route.include_in_schema,
    )



async def _extended_agent_card_response(request: Request):
    return JSONResponse(_card_to_dict(_build_extended_agent_card()))



def build_app(llm: Any | None = None):
    handler = _build_request_handler(llm=llm)
    card = _build_agent_card()
    if _HAS_SERVER_APPS and A2AStarletteApplication is not None:
        logger.info("Falling back to manual route assembly for Hermes A2A auth-aware HTTP endpoints")
    if (
        _HAS_SERVER_ROUTES
        and create_agent_card_routes is not None
        and create_jsonrpc_routes is not None
        and create_rest_routes is not None
    ):
        routes: list[BaseRoute] = []
        routes.extend(_build_agent_card_routes(card))
        routes.append(
            _wrap_protected_route(
                Route(
                    path="/extendedAgentCard",
                    endpoint=_extended_agent_card_response,
                    methods=["GET", "HEAD"],
                    name="handle_authenticated_agent_card",
                )
            )
        )
        rest_routes = create_rest_routes(
            handler,
            context_builder=_HermesA2AContextBuilder(),
        )
        rpc_routes = create_jsonrpc_routes(
            handler,
            rpc_url="/a2a/jsonrpc",
            context_builder=_HermesA2AContextBuilder(),
        )
        routes.extend(_wrap_protected_route(route) for route in rpc_routes)
        routes.extend(
            _wrap_protected_route(route)
            for route in rest_routes
            if getattr(route, "path", "") != "/extendedAgentCard"
        )
        app = Starlette(routes=routes)
        app.state.a2a_handler = handler
        return app
    raise RuntimeError("Installed a2a-sdk does not provide a supported HTTP server interface")


def _extract_part_text(part: Any) -> str:
    if part is None:
        return ""
    if _PROTOBUF_SDK:
        text = getattr(part, "text", None)
        if text:
            return str(text)
        return ""
    text = getattr(part, "text", None)
    if text:
        return str(text)
    root = getattr(part, "root", None)
    if root is not None:
        text = getattr(root, "text", None)
        if text:
            return str(text)
    if hasattr(part, "model_dump"):
        dumped = part.model_dump(by_alias=True)
        if isinstance(dumped, dict):
            text = dumped.get("text")
            if text:
                return str(text)
    return ""


def _extract_message_text(message: Message | None) -> list[str]:
    if message is None:
        return []
    texts: list[str] = []
    for part in getattr(message, "parts", []) or []:
        text = _extract_part_text(part).strip()
        if text:
            texts.append(text)
    return texts


def _extract_artifact_text(artifact: Artifact | None) -> list[str]:
    if artifact is None:
        return []
    texts: list[str] = []
    for part in getattr(artifact, "parts", []) or []:
        text = _extract_part_text(part).strip()
        if text:
            texts.append(text)
    return texts


def _extract_part_file(part: Any) -> dict[str, Any] | None:
    if part is None:
        return None
    if _PROTOBUF_SDK:
        payload: dict[str, Any] = {}
        url = getattr(part, "url", None)
        filename = getattr(part, "filename", None)
        media_type = getattr(part, "media_type", None)
        raw = getattr(part, "raw", None)
        if url not in (None, ""):
            payload["uri"] = str(url)
        if filename not in (None, ""):
            payload["name"] = str(filename)
        if media_type not in (None, ""):
            payload["mimeType"] = str(media_type)
        if raw not in (None, b""):
            payload["bytes"] = base64.b64encode(bytes(raw)).decode("ascii")
        return payload or None

    root = getattr(part, "root", None)
    file_obj = getattr(root, "file", None) if root is not None else None
    if file_obj is not None:
        payload = {}
        uri = getattr(file_obj, "uri", None)
        if uri not in (None, ""):
            payload["uri"] = str(uri)
        name = getattr(file_obj, "name", None)
        if name not in (None, ""):
            payload["name"] = str(name)
        mime_type = getattr(file_obj, "mime_type", None)
        if mime_type not in (None, ""):
            payload["mimeType"] = str(mime_type)
        raw_bytes = getattr(file_obj, "bytes", None)
        if raw_bytes not in (None, ""):
            payload["bytes"] = str(raw_bytes)
        return payload or None

    dumped = _part_to_dict(part)
    file_payload = dumped.get("file")
    return file_payload if isinstance(file_payload, dict) and file_payload else None


def _part_to_user_content_parts(part: Any) -> list[dict[str, Any]]:
    text = _extract_part_text(part).strip()
    if text:
        return [{"type": "text", "text": text}]

    file_payload = _extract_part_file(part)
    if not file_payload:
        dumped = _part_to_dict(part)
        data_payload = dumped.get("data")
        if data_payload not in (None, ""):
            return [{"type": "text", "text": json.dumps(data_payload, ensure_ascii=False)}]
        return []

    filename = str(file_payload.get("name") or "").strip() or None
    url = str(file_payload.get("uri") or "").strip() or None
    media_type = str(file_payload.get("mimeType") or "").strip() or None
    raw_b64 = str(file_payload.get("bytes") or "").strip()
    raw_bytes = b""
    if raw_b64:
        try:
            raw_bytes = _decode_base64_payload(raw_b64)
        except Exception:
            raw_bytes = base64.b64decode(raw_b64)

    if raw_bytes:
        image_mime = media_type if _is_image_media_type(media_type) else _guess_image_mime_from_path(Path(filename or "")) if filename else None
        if image_mime and _is_image_media_type(image_mime):
            return [
                {"type": "text", "text": f"[Attached image: {_attachment_display_name(filename=filename, url=url)}]" + (f"\nURI: {url}" if url else "")},
                {"type": "image_url", "image_url": {"url": _image_data_url(raw_bytes, image_mime)}},
            ]
        decoded = _decode_text_bytes(raw_bytes, media_type)
        if decoded is not None:
            return [{"type": "text", "text": _format_attachment_text(body=decoded, filename=filename, url=url)}]
        return [{
            "type": "text",
            "text": _format_attachment_text(
                body=f"[Binary file omitted: {len(raw_bytes)} bytes, mime={media_type or 'unknown'}]",
                filename=filename,
                url=url,
            ),
        }]

    if url:
        url_path = Path(urlparse(url).path or "")
        image_mime = media_type if _is_image_media_type(media_type) else _guess_image_mime_from_path(url_path)
        if image_mime and _is_image_media_type(image_mime) and urlparse(url).scheme in {"http", "https", "data"}:
            return [
                {"type": "text", "text": f"[Attached image: {_attachment_display_name(filename=filename, url=url)}]\nURI: {url}"},
                {"type": "image_url", "image_url": {"url": url}},
            ]
        path = _path_from_file_uri(url)
        if path is not None and path.exists() and path.is_file():
            media_type = media_type or _guess_media_type(path)
            image_mime = media_type if _is_image_media_type(media_type) else _guess_image_mime_from_path(path)
            if image_mime and _is_image_media_type(image_mime):
                return [
                    {"type": "text", "text": f"[Attached image: {_attachment_display_name(filename=filename or path.name, url=url)}]\nURI: {url}"},
                    {"type": "image_url", "image_url": {"url": str(path)}},
                ]
            try:
                file_bytes = path.read_bytes()
            except OSError as exc:
                return [{
                    "type": "text",
                    "text": _format_attachment_text(
                        body=f"[Could not read attached file: {exc}]",
                        filename=filename,
                        url=url,
                    ),
                }]
            decoded = _decode_text_bytes(file_bytes, media_type)
            if decoded is not None:
                return [{
                    "type": "text",
                    "text": _format_attachment_text(
                        body=decoded,
                        filename=filename or path.name,
                        url=url,
                    ),
                }]
            return [{
                "type": "text",
                "text": _format_attachment_text(
                    body=f"[Binary file omitted: {len(file_bytes)} bytes, mime={media_type or 'unknown'}]",
                    filename=filename or path.name,
                    url=url,
                ),
            }]

        return [{
            "type": "text",
            "text": _format_attachment_text(
                body="[Resource link only; Hermes cannot read non-file A2A resource URIs directly.]",
                filename=filename,
                url=url,
            ),
        }]

    return []


def _message_to_user_content(message: Any) -> str | list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    text_parts: list[str] = []
    for part in getattr(message, "parts", []) or []:
        converted = _part_to_user_content_parts(part)
        for item in converted:
            parts.append(item)
            if item.get("type") == "text":
                text_parts.append(str(item.get("text") or ""))
    if not parts:
        return ""
    if all(part.get("type") == "text" for part in parts):
        return "\n".join(text for text in text_parts if text).strip()
    return parts


def _materialize_data_url_for_vision(image_url: str) -> tuple[str, Path]:
    header, _, data = str(image_url or "").partition(",")
    mime = "image/jpeg"
    if header.startswith("data:"):
        mime_part = header[len("data:"):].split(";", 1)[0].strip()
        if mime_part.startswith("image/"):
            mime = mime_part
    suffix = {
        "image/png": ".png",
        "image/gif": ".gif",
        "image/webp": ".webp",
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
    }.get(mime, ".jpg")
    tmp = tempfile.NamedTemporaryFile(prefix="hermes_a2a_image_", suffix=suffix, delete=False)
    try:
        with tmp:
            tmp.write(base64.b64decode(data))
    except Exception:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
        raise
    path = Path(tmp.name)
    return str(path), path


def _extract_image_paths_from_user_content(content: str | list[dict[str, Any]]) -> tuple[list[str], list[Path]]:
    if not isinstance(content, list):
        return [], []
    paths: list[str] = []
    cleanup_paths: list[Path] = []
    for part in content:
        if not isinstance(part, dict):
            continue
        if part.get("type") != "image_url":
            continue
        image_data = part.get("image_url", {})
        url = image_data.get("url", "") if isinstance(image_data, dict) else str(image_data or "")
        if not url:
            continue
        if url.startswith("data:image/"):
            try:
                temp_path, cleanup_path = _materialize_data_url_for_vision(url)
            except Exception:
                logger.warning("Hermes A2A could not materialize data-image input for vision pre-analysis", exc_info=True)
                continue
            paths.append(temp_path)
            cleanup_paths.append(cleanup_path)
            continue
        parsed = urlparse(url)
        if parsed.scheme == "file":
            path = _path_from_file_uri(url)
            if path is not None and path.exists() and path.is_file():
                paths.append(str(path))
            continue
        if parsed.scheme in {"http", "https"}:
            paths.append(url)
            continue
        if not parsed.scheme:
            path = Path(url)
            if path.is_absolute() or (path.exists() and path.is_file()):
                paths.append(str(path))
    return paths, cleanup_paths


def _strip_image_parts_from_user_content(
    content: str | list[dict[str, Any]],
    *,
    drop_attachment_text: bool = False,
) -> str | list[dict[str, Any]]:
    if not isinstance(content, list):
        return content
    filtered: list[dict[str, Any]] = []
    for part in content:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "image_url":
            continue
        if drop_attachment_text and part.get("type") == "text":
            text = str(part.get("text") or "")
            if text.startswith("[Attached image:"):
                continue
        filtered.append(part)
    text_parts = [
        str(part.get("text") or "")
        for part in filtered
        if isinstance(part, dict) and part.get("type") == "text"
    ]
    if filtered and all(isinstance(part, dict) and part.get("type") == "text" for part in filtered):
        return "\n".join(text for text in text_parts if text).strip()
    return filtered


_VISION_PREANALYSIS_FAILURE_MARKERS = (
    "The user sent an image but I couldn't quite see it this time",
    "The user sent an image but something went wrong when I tried to look at it",
)

_VISION_RETRY_HINT_MARKER = "[If you need a closer look, use vision_analyze with image_url:"

_VISION_TEMPORARILY_UNAVAILABLE_TEXT = (
    "Image received, but vision analysis is temporarily unavailable. Please try again later.\n"
    "已收到图片，但视觉识别暂时不可用，请稍后重试。"
)


def _vision_preanalysis_retry_window_seconds() -> float:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return 15.0
    raw = runtime.get("vision_preanalysis_retry_window_seconds")
    if raw in (None, ""):
        return 15.0
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        return 15.0
    return max(seconds, 0.0)


def _vision_preanalysis_retry_interval_seconds() -> float:
    runtime = _load_config().get("runtime")
    if not isinstance(runtime, dict):
        return 0.5
    raw = runtime.get("vision_preanalysis_retry_interval_seconds")
    if raw in (None, ""):
        return 0.5
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        return 0.5
    return max(seconds, 0.0)


def _is_vision_preanalysis_failure_text(text: str) -> bool:
    return any(marker in text for marker in _VISION_PREANALYSIS_FAILURE_MARKERS)


def _strip_vision_retry_hints(text: str) -> str:
    lines = []
    for line in str(text or "").splitlines():
        if _VISION_RETRY_HINT_MARKER in line:
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def _format_inbound_vision_summary(summary: str, user_text: str) -> str:
    cleaned_summary = str(summary or "").strip()
    cleaned_user_text = str(user_text or "").strip()
    parts = [
        "[Vision pre-analysis already completed for the attached image.]",
        "[Use the visual summary below as the ground truth for this turn. Do not call vision_analyze again unless the user explicitly asks for a second inspection or zoom-in.]",
    ]
    if cleaned_summary:
        parts.append(cleaned_summary)
    if cleaned_user_text:
        parts.append(cleaned_user_text)
    return "\n\n".join(part for part in parts if part).strip()


def _inbound_vision_ephemeral_system_prompt() -> str:
    return (
        "For this turn, the attached image has already been analyzed before you were called. "
        "Treat the provided visual summary as the authoritative image content. "
        "Do not call vision_analyze again unless the user explicitly asks you to re-check, zoom in, "
        "or inspect a different image."
    )


async def _enrich_user_content_with_vision(
    content: str | list[dict[str, Any]],
) -> tuple[str | list[dict[str, Any]], list[Path], bool, bool]:
    image_paths, cleanup_paths = _extract_image_paths_from_user_content(content)
    if not image_paths:
        return content, [], False, False
    text_only = _strip_image_parts_from_user_content(content, drop_attachment_text=True)
    if isinstance(text_only, list):
        base_text = "\n".join(
            str(part.get("text") or "")
            for part in text_only
            if isinstance(part, dict) and part.get("type") == "text"
        ).strip()
    else:
        base_text = str(text_only or "").strip()

    try:
        from gateway.run import GatewayRunner

        runner = GatewayRunner()
    except Exception:
        logger.warning("Hermes A2A vision pre-analysis failed; falling back to native image input", exc_info=True)
        return content, cleanup_paths, False, False

    last_text = ""
    retry_window_seconds = _vision_preanalysis_retry_window_seconds()
    retry_interval_seconds = _vision_preanalysis_retry_interval_seconds()
    deadline = time.monotonic() + retry_window_seconds
    while True:
        try:
            enriched_text = await runner._enrich_message_with_vision(base_text, image_paths)
        except Exception:
            logger.warning("Hermes A2A vision pre-analysis attempt failed; falling back to native image input", exc_info=True)
            return content, cleanup_paths, False, False
        cleaned_text = _strip_vision_retry_hints(str(enriched_text or ""))
        if _is_vision_preanalysis_failure_text(str(enriched_text or "")):
            last_text = cleaned_text
            if time.monotonic() < deadline:
                if retry_interval_seconds > 0:
                    await asyncio.sleep(retry_interval_seconds)
                continue
            return _VISION_TEMPORARILY_UNAVAILABLE_TEXT, cleanup_paths, True, False
        if cleaned_text:
            # Match Hermes gateway text-routing behaviour: once vision succeeds,
            # prefer the textual summary instead of leaving the model free to pick
            # an unrelated OCR/tool path on the same image again.
            return _format_inbound_vision_summary(cleaned_text, base_text), cleanup_paths, False, True

    if last_text:
        return _format_inbound_vision_summary(last_text, base_text), cleanup_paths, False, True
    return _strip_image_parts_from_user_content(content, drop_attachment_text=True), cleanup_paths, False, False


def _stable_inbound_session_id(context_id: str) -> str:
    prefix = _inbound_session_id_prefix()
    if not context_id:
        return f"{prefix}:{uuid.uuid4()}"
    digest = hashlib.sha256(context_id.encode("utf-8")).hexdigest()[:24]
    return f"{prefix}:{digest}"


def _load_session_conversation_history(session_id: str) -> list[dict[str, Any]]:
    if not session_id:
        return []
    try:
        from hermes_state import SessionDB

        db = SessionDB()
        try:
            history = db.get_messages_as_conversation(session_id) or []
        finally:
            close = getattr(db, "close", None)
            if callable(close):
                with contextlib.suppress(Exception):
                    close()
        return [msg for msg in history if msg.get("role") != "session_meta"]
    except Exception:
        logger.debug("Failed to load Hermes session conversation history for %s", session_id, exc_info=True)
        return []


def _make_inbound_agent(*, session_id: str, ephemeral_system_prompt: str | None = None) -> Any:
    from run_agent import AIAgent
    from gateway.run import _load_gateway_config, _resolve_gateway_model, _resolve_runtime_agent_kwargs, GatewayRunner
    from hermes_cli.tools_config import _get_platform_tools

    user_config = _load_gateway_config()
    runtime_kwargs = _resolve_runtime_agent_kwargs()
    model = _resolve_gateway_model(user_config)
    reasoning_config = GatewayRunner._load_reasoning_config()
    service_tier = GatewayRunner._load_service_tier()
    fallback_model = GatewayRunner._load_fallback_model()

    enabled_toolsets: list[str]
    if _inbound_use_main_toolsets():
        enabled_toolsets = sorted(_get_platform_tools(user_config, _inbound_platform_tool_key()))
    else:
        enabled_toolsets = []
    enabled_toolsets = sorted(set(enabled_toolsets) | set(_inbound_enabled_toolsets()))
    disabled_toolsets = _inbound_disabled_toolsets() or ((user_config.get("agent") or {}).get("disabled_toolsets") or None)

    session_db = None
    try:
        from hermes_state import SessionDB

        session_db = SessionDB()
    except Exception:
        logger.debug("Hermes session DB unavailable for A2A inbound agent", exc_info=True)

    return AIAgent(
        model=model,
        **runtime_kwargs,
        max_iterations=_inbound_max_iterations(),
        quiet_mode=True,
        verbose_logging=False,
        enabled_toolsets=enabled_toolsets or None,
        disabled_toolsets=disabled_toolsets,
        ephemeral_system_prompt=ephemeral_system_prompt,
        session_id=session_id,
        platform=_inbound_platform_tool_key(),
        session_db=session_db,
        fallback_model=fallback_model,
        reasoning_config=reasoning_config,
        service_tier=service_tier,
        skip_memory=_inbound_skip_memory(),
        skip_context_files=_inbound_skip_context_files(),
    )


def _part_to_dict(part: Any) -> dict[str, Any]:
    if part is None:
        return {}
    if hasattr(part, "SerializeToString") and hasattr(part, "DESCRIPTOR"):
        try:
            return json_format.MessageToDict(part, preserving_proto_field_name=True)
        except Exception:
            pass
    if hasattr(part, "model_dump"):
        try:
            dumped = part.model_dump(by_alias=True)
            if isinstance(dumped, dict):
                payload: dict[str, Any] = {}
                if dumped.get("text") not in (None, ""):
                    payload["text"] = dumped.get("text")
                file_payload = dumped.get("file")
                if isinstance(file_payload, dict):
                    if file_payload.get("uri") not in (None, ""):
                        payload["url"] = file_payload.get("uri")
                    if file_payload.get("name") not in (None, ""):
                        payload["filename"] = file_payload.get("name")
                    if file_payload.get("mimeType") not in (None, ""):
                        payload["media_type"] = file_payload.get("mimeType")
                    if file_payload.get("bytes") not in (None, ""):
                        payload["raw"] = file_payload.get("bytes")
                if dumped.get("data") not in (None, ""):
                    payload["data"] = dumped.get("data")
                if dumped.get("metadata") not in (None, "", {}):
                    payload["metadata"] = dumped.get("metadata")
                return payload or dumped
        except Exception:
            pass
    data = getattr(part, "data", None)
    raw = getattr(part, "raw", None)
    payload: dict[str, Any] = {}
    for key in ("text", "url", "filename", "media_type", "metadata"):
        value = getattr(part, key, None)
        if value not in (None, "", {}):
            payload[key] = value
    if raw not in (None, b""):
        payload["raw"] = base64.b64encode(bytes(raw)).decode("ascii")
    if data is not None:
        payload["data"] = json.loads(json_format.MessageToJson(data))
    return payload


def _artifact_to_dict(artifact: Any) -> dict[str, Any]:
    if artifact is None:
        return {}
    if hasattr(artifact, "SerializeToString") and hasattr(artifact, "DESCRIPTOR"):
        try:
            return json_format.MessageToDict(artifact, preserving_proto_field_name=True)
        except Exception:
            pass
    if hasattr(artifact, "model_dump"):
        try:
            dumped = artifact.model_dump(by_alias=True)
            if isinstance(dumped, dict):
                return dumped
        except Exception:
            pass
    return {
        "artifact_id": str(getattr(artifact, "artifact_id", "") or ""),
        "name": str(getattr(artifact, "name", "") or ""),
        "description": str(getattr(artifact, "description", "") or ""),
        "parts": [_part_to_dict(part) for part in getattr(artifact, "parts", []) or []],
        "metadata": getattr(artifact, "metadata", None) or {},
        "extensions": list(getattr(artifact, "extensions", []) or []),
    }


def _collect_client_event_text(event: Any) -> list[str]:
    texts: list[str] = []
    if isinstance(event, Message):
        return _extract_message_text(event)

    has_field = getattr(event, "HasField", None)
    if callable(has_field):
        for field_name in ("message", "task", "artifact_update", "status_update"):
            try:
                if not event.HasField(field_name):
                    continue
            except Exception:
                continue
            if field_name == "message":
                return _extract_message_text(event.message)
            if field_name == "task":
                for artifact in getattr(event.task, "artifacts", []) or []:
                    texts.extend(_extract_artifact_text(artifact))
                status_message = getattr(getattr(event.task, "status", None), "message", None)
                texts.extend(_extract_message_text(status_message))
                return texts
            if field_name == "artifact_update":
                texts.extend(_extract_artifact_text(event.artifact_update.artifact))
                return texts
            if field_name == "status_update":
                status_message = getattr(getattr(event.status_update, "status", None), "message", None)
                texts.extend(_extract_message_text(status_message))
                return texts

    if isinstance(event, tuple) and len(event) == 2:
        task, update = event
        if task is not None:
            for artifact in getattr(task, "artifacts", []) or []:
                texts.extend(_extract_artifact_text(artifact))
            status_message = getattr(getattr(task, "status", None), "message", None)
            texts.extend(_extract_message_text(status_message))
        if update is not None:
            artifact = getattr(update, "artifact", None)
            if artifact is not None:
                texts.extend(_extract_artifact_text(artifact))
            status = getattr(update, "status", None)
            if status is not None:
                texts.extend(_extract_message_text(getattr(status, "message", None)))
        return texts

    return texts


def _extract_task_from_event(event: Any) -> Any | None:
    if event is None:
        return None
    if isinstance(event, tuple) and len(event) == 2:
        task, _update = event
        return task
    if hasattr(event, "HasField") and callable(getattr(event, "HasField", None)):
        try:
            if event.HasField("task"):
                return event.task
        except Exception:
            pass
    if hasattr(event, "status") and _task_identifier(event):
        return event
    return None


def _task_identifier(task: Any) -> str:
    if task is None:
        return ""
    return str(getattr(task, "id", "") or "").strip()


def _task_context_id(task: Any) -> str:
    if task is None:
        return ""
    return str(getattr(task, "context_id", "") or "").strip()


def _task_status_state(task: Any) -> Any:
    if task is None:
        return None
    status = getattr(task, "status", None)
    if status is None:
        return None
    return getattr(status, "state", None)


def _task_history_text(task: Any) -> list[str]:
    if task is None:
        return []
    texts: list[str] = []
    for message in getattr(task, "history", []) or []:
        texts.extend(_extract_message_text(message))
    return texts


def _collect_task_result_text(task: Any) -> list[str]:
    artifact_texts: list[str] = []
    if task is None:
        return artifact_texts
    for artifact in getattr(task, "artifacts", []) or []:
        artifact_texts.extend(_extract_artifact_text(artifact))
    if artifact_texts:
        return [text for text in artifact_texts if text]
    texts: list[str] = []
    status_message = getattr(getattr(task, "status", None), "message", None)
    texts.extend(_extract_message_text(status_message))
    return [text for text in texts if text]


def _card_to_dict(card: Any) -> dict[str, Any]:
    if card is None:
        return {}
    if hasattr(card, "SerializeToString") and hasattr(card, "DESCRIPTOR"):
        try:
            return json_format.MessageToDict(card, preserving_proto_field_name=True)
        except Exception:
            pass
    if hasattr(card, "model_dump"):
        try:
            dumped = card.model_dump(by_alias=True)
            if isinstance(dumped, dict):
                return dumped
        except Exception:
            pass
    return {}


def _task_to_dict(task: Any) -> dict[str, Any]:
    if task is None:
        return {}
    if hasattr(task, "SerializeToString") and hasattr(task, "DESCRIPTOR"):
        try:
            return json_format.MessageToDict(task, preserving_proto_field_name=True)
        except Exception:
            pass
    if hasattr(task, "model_dump"):
        try:
            dumped = task.model_dump(by_alias=True)
            if isinstance(dumped, dict):
                return dumped
        except Exception:
            pass
    return {
        "id": _task_identifier(task),
        "context_id": _task_context_id(task),
        "status": {
            "state": _task_state_name(_task_status_state(task)),
            "texts": _extract_message_text(getattr(getattr(task, "status", None), "message", None)),
        },
        "artifacts": [_artifact_to_dict(artifact) for artifact in getattr(task, "artifacts", []) or []],
        "artifact_texts": _collect_task_result_text(task),
        "history_texts": _task_history_text(task),
    }


def _event_kind(event: Any) -> str:
    if event is None:
        return "unknown"
    if isinstance(event, Message):
        return "message"
    has_field = getattr(event, "HasField", None)
    if callable(has_field):
        for name, kind in (
            ("message", "message"),
            ("task", "task"),
            ("status_update", "status"),
            ("artifact_update", "artifact"),
        ):
            try:
                if event.HasField(name):
                    return kind
            except Exception:
                pass
    if isinstance(event, tuple) and len(event) == 2:
        _task, update = event
        if getattr(update, "artifact", None) is not None:
            return "artifact"
        if getattr(update, "status", None) is not None:
            return "status"
        if _extract_task_from_event(event) is not None:
            return "task"
    if _extract_task_from_event(event) is not None:
        return "task"
    return "unknown"


def _event_raw_kind(event: Any) -> str:
    if event is None:
        return "None"
    if isinstance(event, tuple):
        return "tuple"
    return type(event).__name__


def _event_to_dict(event: Any) -> dict[str, Any]:
    task = _extract_task_from_event(event)
    texts = [text for text in _collect_client_event_text(event) if text]
    payload: dict[str, Any] = {
        "type": _event_kind(event),
        "raw_kind": _event_raw_kind(event),
        "text": "\n".join(dict.fromkeys(texts)).strip(),
        "texts": texts,
        "task_id": _task_identifier(task),
        "context_id": _task_context_id(task),
    }
    artifact = None
    if isinstance(event, tuple) and len(event) == 2:
        _task, update = event
        artifact = getattr(update, "artifact", None) if update is not None else None
    elif hasattr(event, "HasField") and callable(getattr(event, "HasField", None)):
        try:
            if event.HasField("artifact_update"):
                artifact = event.artifact_update.artifact
        except Exception:
            pass
    if artifact is not None:
        payload["artifact"] = _artifact_to_dict(artifact)
        payload["artifact_parts"] = [_part_to_dict(part) for part in getattr(artifact, "parts", []) or []]
        payload["artifact_metadata"] = getattr(artifact, "metadata", None) or {}
        payload["artifact_name"] = str(getattr(artifact, "name", "") or "")
        payload["artifact_id"] = str(getattr(artifact, "artifact_id", "") or "")
    if task is not None:
        payload["task"] = _task_to_dict(task)
    return payload


def _message_identifier(message: Any) -> str:
    if message is None:
        return ""
    return str(
        getattr(message, "message_id", "") or getattr(message, "messageId", "") or ""
    ).strip()


def _message_role_name(message: Any) -> str:
    if message is None:
        return ""
    role = getattr(message, "role", None)
    if role is None:
        return ""
    role_user = getattr(Role, "ROLE_USER", getattr(Role, "user", None))
    role_agent = getattr(Role, "ROLE_AGENT", getattr(Role, "agent", None))
    if role == role_user:
        return "user"
    if role == role_agent:
        return "agent"
    if isinstance(role, str):
        return role.strip().lower()
    role_name = str(getattr(role, "name", "") or "").strip().lower()
    if role_name:
        return role_name
    return str(role).strip().lower()


def _normalize_conversation_role(value: Any) -> str:
    role = str(value or "").strip().lower()
    if role in {"role_user", "user"}:
        return "user"
    if role in {"role_agent", "agent", "assistant"}:
        return "assistant"
    return ""


async def _build_context_conversation_messages(
    task_store: Any,
    call_context: ServerCallContext,
    context_id: str,
) -> list[dict[str, str]]:
    if not context_id or task_store is None:
        return []
    tasks: list[Any] = []
    page_token = ""
    while True:
        request = ListTasksRequest(context_id=context_id, page_size=200, include_artifacts=True)
        if page_token:
            request.page_token = page_token
        response = await task_store.list(request, call_context)
        tasks.extend(list(getattr(response, "tasks", []) or []))
        page_token = str(getattr(response, "next_page_token", "") or "")
        if not page_token:
            break
    tasks.sort(
        key=lambda task: (
            getattr(getattr(task, "status", None), "timestamp", None).ToJsonString()
            if getattr(getattr(task, "status", None), "HasField", lambda _name: False)("timestamp")
            else "",
            _task_identifier(task),
        )
    )

    messages: list[dict[str, str]] = []
    for task in tasks:
        history = list(getattr(task, "history", []) or [])
        for item in history:
            role = _normalize_conversation_role(_message_role_name(item))
            text = "\n".join(text for text in _extract_message_text(item) if text).strip()
            if role and text:
                messages.append({"role": role, "content": text})

        artifact_text = "\n".join(text for text in _collect_task_result_text(task) if text).strip()
        if artifact_text:
            messages.append({"role": "assistant", "content": artifact_text})
            continue

        status_message = getattr(getattr(task, "status", None), "message", None)
        status_role = _normalize_conversation_role(_message_role_name(status_message))
        status_text = "\n".join(text for text in _extract_message_text(status_message) if text).strip()
        if status_role == "assistant" and status_text:
            messages.append({"role": "assistant", "content": status_text})

    return messages


def _decode_base64_payload(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.b64decode(value + padding)


def _guess_media_type(path: Path) -> str:
    guessed, _encoding = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def _is_text_media_type(media_type: str) -> bool:
    media_type = str(media_type or "").lower()
    return media_type.startswith("text/") or media_type in {
        "application/json",
        "application/xml",
        "application/yaml",
        "application/x-yaml",
    }


def _is_image_media_type(media_type: str | None) -> bool:
    mime = str(media_type or "").split(";", 1)[0].strip().lower()
    return mime.startswith("image/")


def _guess_image_mime_from_path(path: Path) -> str | None:
    suffix = path.suffix.lower()
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
        ".svg": "image/svg+xml",
    }.get(suffix)


def _image_data_url(data: bytes, mime_type: str) -> str:
    return f"data:{mime_type};base64,{base64.b64encode(data).decode('ascii')}"


def _path_from_file_uri(uri: str) -> Path | None:
    raw = (uri or "").strip()
    if not raw:
        return None

    parsed = urlparse(raw)
    if parsed.scheme and parsed.scheme != "file":
        return None

    if parsed.scheme == "file":
        if parsed.netloc and parsed.netloc not in {"", "localhost"}:
            return None
        path_text = unquote(parsed.path or "")
    else:
        path_text = unquote(raw)

    if len(path_text) >= 3 and path_text[0] == "/" and path_text[2] == ":" and path_text[1].isalpha():
        drive = path_text[1].lower()
        rest = path_text[3:].lstrip("/\\").replace("\\", "/")
        return Path("/mnt") / drive / rest
    if len(path_text) >= 2 and path_text[1] == ":" and path_text[0].isalpha():
        drive = path_text[0].lower()
        rest = path_text[2:].lstrip("/\\").replace("\\", "/")
        return Path("/mnt") / drive / rest

    return Path(path_text)


def _decode_text_bytes(data: bytes, media_type: str | None) -> str | None:
    if b"\x00" in data and not _is_text_media_type(media_type or ""):
        return None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _attachment_display_name(filename: str | None = None, url: str | None = None) -> str:
    raw_filename = str(filename or "").strip()
    if raw_filename:
        return raw_filename
    raw_url = str(url or "").strip()
    if not raw_url:
        return "resource"
    parsed = urlparse(raw_url)
    candidate = parsed.path if parsed.scheme else raw_url
    return Path(unquote(candidate)).name or raw_url or "resource"


def _format_attachment_text(
    *,
    body: str,
    filename: str | None = None,
    url: str | None = None,
    note: str | None = None,
) -> str:
    display = _attachment_display_name(filename=filename, url=url)
    header = f"[Attached file: {display}]"
    if note:
        header += f" ({note})"
    lines = [header]
    if url:
        lines.append(f"URI: {url}")
    lines.append("")
    lines.append(body)
    return "\n".join(lines)


def _to_proto_value(value: Any) -> Any:
    if not _PROTOBUF_SDK:
        return value
    if isinstance(value, Value):
        return value
    proto = Value()
    if value is None:
        proto.null_value = 0
    elif isinstance(value, bool):
        proto.bool_value = value
    elif isinstance(value, (int, float)):
        proto.number_value = float(value)
    elif isinstance(value, str):
        proto.string_value = value
    elif isinstance(value, list):
        proto.list_value.values.extend(_to_proto_value(item) for item in value)
    elif isinstance(value, dict):
        proto.struct_value.CopyFrom(_to_proto_struct(value))
    else:
        proto.string_value = str(value)
    return proto


def _to_proto_struct(value: dict[str, Any]) -> Any:
    if not _PROTOBUF_SDK:
        return value
    if isinstance(value, Struct):
        return value
    proto = Struct()
    for key, item in value.items():
        proto.fields[str(key)].CopyFrom(_to_proto_value(item))
    return proto


def _build_part_from_dict(payload: dict[str, Any]) -> Any:
    if not _PROTOBUF_SDK:
        if payload.get("text") not in (None, ""):
            part_payload: dict[str, Any] = {"text": str(payload.get("text"))}
            if payload.get("metadata") not in (None, ""):
                part_payload["metadata"] = payload.get("metadata")
            return Part(**part_payload)
        if payload.get("raw") not in (None, "") or payload.get("url") not in (None, ""):
            file_payload: dict[str, Any] = {}
            filename = str(payload.get("filename") or "").strip() or None
            media_type = str(payload.get("media_type") or "").strip() or None
            if payload.get("raw") not in (None, ""):
                raw_value = payload["raw"]
                raw_bytes = _decode_base64_payload(raw_value) if isinstance(raw_value, str) else bytes(raw_value)
                file_payload["bytes"] = base64.b64encode(raw_bytes).decode("ascii")
            elif payload.get("url") not in (None, ""):
                file_payload["uri"] = str(payload.get("url"))
            if filename:
                file_payload["name"] = filename
            if media_type:
                file_payload["mimeType"] = media_type
            part_payload = {"file": file_payload}
            if payload.get("metadata") not in (None, ""):
                part_payload["metadata"] = payload.get("metadata")
            return Part(**part_payload)
        if payload.get("data") not in (None, ""):
            part_payload = {"data": payload.get("data")}
            if payload.get("metadata") not in (None, ""):
                part_payload["metadata"] = payload.get("metadata")
            return Part(**part_payload)
        raise ValueError("part payload must contain text, file, or data")

    kwargs: dict[str, Any] = {}
    for key in ("text", "url", "filename", "media_type"):
        value = payload.get(key)
        if value not in (None, ""):
            kwargs[key] = value
    if payload.get("raw") not in (None, ""):
        raw_value = payload["raw"]
        kwargs["raw"] = _decode_base64_payload(raw_value) if isinstance(raw_value, str) else raw_value
    if payload.get("data") not in (None, ""):
        kwargs["data"] = _to_proto_value(payload["data"])
    if payload.get("metadata") not in (None, ""):
        kwargs["metadata"] = _to_proto_struct(payload["metadata"])
    return Part(**kwargs)


def _build_parts_from_file_paths(file_paths: list[str]) -> list[Any]:
    parts: list[Any] = []
    for raw_path in file_paths:
        path = Path(str(raw_path)).expanduser()
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"file path not found: {path}")
        media_type = _guess_media_type(path)
        data = path.read_bytes()
        payload: dict[str, Any] = {"filename": path.name, "media_type": media_type}
        if _is_text_media_type(media_type):
            payload["text"] = data.decode("utf-8")
        else:
            payload["raw"] = data
        parts.append(_build_part_from_dict(payload))
    return parts


def _build_message_parts(args: dict[str, Any]) -> list[Any]:
    parts: list[Any] = []
    task_query = str(args.get("task_query") or "").strip()
    if task_query:
        parts.append(Part(text=task_query))
    raw_parts = args.get("parts") or []
    if raw_parts:
        if not isinstance(raw_parts, list):
            raise ValueError("parts must be a list")
        for item in raw_parts:
            if not isinstance(item, dict):
                raise ValueError("each part must be an object")
            parts.append(_build_part_from_dict(item))
    raw_file_paths = args.get("file_paths") or []
    if raw_file_paths:
        if not isinstance(raw_file_paths, list):
            raise ValueError("file_paths must be a list")
        parts.extend(_build_parts_from_file_paths([str(item) for item in raw_file_paths]))
    if not parts:
        raise ValueError("one of task_query, parts, or file_paths is required")
    return parts


def _build_send_message_request(args: dict[str, Any]) -> tuple[Any, str]:
    parts = _build_message_parts(args)
    context_id = str(args.get("context_id") or "").strip()
    task_id = str(args.get("task_id") or "").strip()
    if _PROTOBUF_SDK:
        from a2a.types.a2a_pb2 import SendMessageRequest

        message = Message(
            role=Role.ROLE_USER,
            message_id=str(uuid.uuid4()),
            parts=parts,
        )
        if context_id:
            message.context_id = context_id
        if task_id:
            message.task_id = task_id
        configuration = SendMessageConfiguration(return_immediately=True)
        return SendMessageRequest(message=message, configuration=configuration), _message_identifier(message)

    message = Message(
        role=Role.user,
        messageId=str(uuid.uuid4()),
        parts=parts,
    )
    if context_id:
        message.contextId = context_id
    if task_id:
        message.taskId = task_id
    return message, _message_identifier(message)


def _verify_card_signatures(card_payload: dict[str, Any], args: dict[str, Any]) -> None:
    if not args.get("verify_signature"):
        return
    secret = str(args.get("signature_secret") or "").strip()
    if not secret:
        raise ValueError("signature_secret is required when verify_signature=true")
    signatures = card_payload.get("signatures") or []
    if not isinstance(signatures, list) or not signatures:
        raise ValueError("extended agent card does not include signatures")
    protected_payload = None
    card_signatures: list[dict[str, Any]] = []
    for item in signatures:
        if not isinstance(item, dict):
            continue
        protected = str(item.get("protected") or "").strip()
        signature = str(item.get("signature") or "").strip()
        header = item.get("header") or {}
        if not protected or not signature:
            continue
        if protected_payload is None:
            protected_payload = protected
        if protected != protected_payload:
            raise ValueError("inconsistent protected payload across signatures")
        card_signatures.append(
            {
                "protected": protected,
                "signature": signature,
                "header": header,
            }
        )
    if not protected_payload or not card_signatures:
        raise ValueError("extended agent card does not include a usable signature")

    expected_input = protected_payload.encode("utf-8")
    matched = False
    for item in card_signatures:
        header = item["header"] if isinstance(item["header"], dict) else {}
        alg = str(header.get("alg") or "HS256").strip().upper()
        if alg != "HS256":
            raise ValueError(f"unsupported signature alg: {alg}")
        expected_sig = hmac.new(secret.encode("utf-8"), expected_input, hashlib.sha256).digest()
        encoded_sig = base64.urlsafe_b64encode(expected_sig).decode("ascii").rstrip("=")
        if hmac.compare_digest(encoded_sig, item["signature"]):
            matched = True
            break
    if not matched:
        raise ValueError("extended agent card signature verification failed")


async def _resolve_terminal_task_from_send_event(
    client: Any,
    event_task: Any,
    *,
    deadline: float,
    poll_interval: float,
) -> Any:
    if event_task is None:
        return None
    task_id = _task_identifier(event_task)
    if task_id and not _is_terminal_task_state(_task_status_state(event_task)):
        return await _poll_task_until_terminal(
            client,
            task_id,
            deadline=deadline,
            poll_interval=poll_interval,
        )
    return event_task


def _list_tasks_response_to_dict(response: Any) -> dict[str, Any]:
    if response is None:
        return {"tasks": []}
    if hasattr(response, "SerializeToString") and hasattr(response, "DESCRIPTOR"):
        try:
            return json_format.MessageToDict(response, preserving_proto_field_name=True)
        except Exception:
            pass
    tasks = getattr(response, "tasks", []) or []
    return {
        "tasks": [_task_to_dict(task) for task in tasks],
        "next_page_token": str(getattr(response, "next_page_token", "") or ""),
        "page_size": int(getattr(response, "page_size", 0) or 0),
        "total_size": int(getattr(response, "total_size", 0) or 0),
    }


def _push_notification_config_to_dict(config: Any) -> dict[str, Any]:
    if config is None:
        return {}
    if hasattr(config, "SerializeToString") and hasattr(config, "DESCRIPTOR"):
        try:
            return json_format.MessageToDict(config, preserving_proto_field_name=True)
        except Exception:
            pass
    if hasattr(config, "model_dump"):
        try:
            dumped = config.model_dump(by_alias=True)
            if isinstance(dumped, dict):
                return dumped
        except Exception:
            pass
    authentication = getattr(config, "authentication", None)
    return {
        "tenant": str(getattr(config, "tenant", "") or ""),
        "id": str(getattr(config, "id", "") or ""),
        "task_id": str(getattr(config, "task_id", "") or ""),
        "url": str(getattr(config, "url", "") or ""),
        "token": str(getattr(config, "token", "") or ""),
        "authentication": {
            "scheme": str(getattr(authentication, "scheme", "") or ""),
            "credentials": str(getattr(authentication, "credentials", "") or ""),
        },
    }


def _list_push_notification_configs_response_to_dict(response: Any) -> dict[str, Any]:
    if response is None:
        return {"configs": []}
    if hasattr(response, "SerializeToString") and hasattr(response, "DESCRIPTOR"):
        try:
            return json_format.MessageToDict(response, preserving_proto_field_name=True)
        except Exception:
            pass
    configs = getattr(response, "configs", []) or []
    return {
        "configs": [_push_notification_config_to_dict(config) for config in configs],
        "next_page_token": str(getattr(response, "next_page_token", "") or ""),
    }


def _serialize_result(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _run_sync_or_async(coro_factory) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())

    result: dict[str, Any] = {}
    error: list[BaseException] = []
    done = threading.Event()

    def _runner() -> None:
        try:
            result["value"] = asyncio.run(coro_factory())
        except BaseException as exc:  # pragma: no cover - propagated to caller
            error.append(exc)
        finally:
            done.set()

    threading.Thread(target=_runner, daemon=True).start()
    done.wait()
    if error:
        raise error[0]
    return result.get("value")


async def _poll_task_until_terminal(
    client: Any,
    task_id: str,
    *,
    deadline: float,
    poll_interval: float,
) -> Any:
    if not task_id:
        return None
    while True:
        if time.monotonic() >= deadline:
            raise TimeoutError(f"A2A task polling timed out for task_id={task_id}")
        if _PROTOBUF_SDK:
            if GetTaskRequest is None:
                raise RuntimeError("GetTaskRequest is unavailable in installed a2a-sdk")
            task = await client.get_task(GetTaskRequest(id=task_id))
        else:
            task = await client.get_task({"id": task_id})
        if _is_terminal_task_state(_task_status_state(task)):
            return task
        await asyncio.sleep(poll_interval)


async def _build_outbound_client(agent_address: str, token: str = "") -> Any:
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    httpx_client = httpx.AsyncClient(timeout=_outbound_client_timeout_seconds(), headers=headers)
    resolver = A2ACardResolver(httpx_client, agent_address.rstrip("/"))
    card = await resolver.get_agent_card()
    factory = ClientFactory(
        ClientConfig(
            httpx_client=httpx_client,
            streaming=True,
            polling=True,
        )
    )
    return httpx_client, factory.create(card)


async def _call_task_method(agent_address: str, token: str, method: str, request: Any) -> Any:
    httpx_client, client = await _build_outbound_client(agent_address, token)
    try:
        return await getattr(client, method)(request)
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            with contextlib.suppress(Exception):
                await close()
        await httpx_client.aclose()


def _iter_peer_configs() -> list[dict[str, Any]]:
    peers = _load_config().get("peers") or []
    return [peer for peer in peers if isinstance(peer, dict)]


def _find_peer_config(peer_name: str = "", agent_address: str = "") -> dict[str, Any] | None:
    normalized_name = str(peer_name or "").strip()
    normalized_address = _normalize_agent_address(agent_address)

    if normalized_name:
        for peer in _iter_peer_configs():
            if str(peer.get("name", "")).strip() == normalized_name:
                return peer

    if normalized_address:
        for peer in _iter_peer_configs():
            if _normalize_agent_address(str(peer.get("url") or "")) == normalized_address:
                return peer

    return None


def _resolve_peer_agent_address(peer_name: str) -> str:
    peer = _find_peer_config(peer_name=peer_name)
    if not peer:
        return ""
    return _normalize_agent_address(str(peer.get("url") or ""))


def _resolve_peer_token(peer_name: str = "", agent_address: str = "") -> str:
    peer = _find_peer_config(peer_name=peer_name, agent_address=agent_address)
    if not peer:
        return ""
    env_name = str(peer.get("token_env") or "").strip()
    if env_name:
        return _get_env_value(env_name)
    return ""


class _HermesA2AExecutor(AgentExecutor):
    def __init__(self, llm: Any | None = None, task_store: Any | None = None) -> None:
        self._llm = llm
        self._task_store = task_store

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        user_input = context.get_user_input().strip()
        task_id = context.task_id or str(uuid.uuid4())
        context_id = context.context_id or str(uuid.uuid4())
        user_message = context.message
        if user_message is None:
            return

        if _PROTOBUF_SDK:
            await event_queue.enqueue_event(
                Task(
                    id=task_id,
                    context_id=context_id,
                    status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED),
                    history=[user_message],
                )
            )
        else:
            await event_queue.enqueue_event(
                Task(
                    id=task_id,
                    context_id=context_id,
                    status=TaskStatus(state=TaskState.submitted),
                    history=[user_message],
                )
            )

        updater = TaskUpdater(
            event_queue=event_queue,
            task_id=task_id,
            context_id=context_id,
        )
        await updater.start_work(message=updater.new_agent_message([Part(text="Working...")]))

        text = await self._run_hermes_agent(
            context_id=str(context_id),
            task_id=str(task_id),
            user_message=user_message,
            fallback_text=user_input,
        )
        await updater.add_artifact(
            parts=[Part(text=text)],
            name="response",
            last_chunk=True,
        )
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        updater = TaskUpdater(
            event_queue=event_queue,
            task_id=context.task_id or "",
            context_id=context.context_id or "",
        )
        await updater.cancel()

    async def _build_messages(self, context: RequestContext, user_input: str) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = []
        context_id = str(context.context_id or "").strip()
        if context_id and self._task_store is not None:
            messages.extend(
                await _build_context_conversation_messages(
                    self._task_store,
                    context.call_context,
                    context_id,
                )
            )
        if user_input:
            messages.append({"role": "user", "content": user_input})
        return messages

    async def _run_hermes_agent(
        self,
        *,
        context_id: str,
        task_id: str,
        user_message: Any,
        fallback_text: str,
    ) -> str:
        session_id = _stable_inbound_session_id(context_id)
        user_content = _message_to_user_content(user_message)
        user_content, cleanup_paths, vision_hard_fail, vision_summary_ready = await _enrich_user_content_with_vision(user_content)
        if not user_content:
            for cleanup_path in cleanup_paths:
                with contextlib.suppress(OSError):
                    cleanup_path.unlink()
            return fallback_text or "Hello."
        if vision_hard_fail:
            for cleanup_path in cleanup_paths:
                with contextlib.suppress(OSError):
                    cleanup_path.unlink()
            return str(user_content).strip() or fallback_text or "Hello."

        history = _load_session_conversation_history(session_id)

        def _run_sync() -> str:
            agent = _make_inbound_agent(
                session_id=session_id,
                ephemeral_system_prompt=_inbound_vision_ephemeral_system_prompt() if vision_summary_ready else None,
            )
            try:
                result = agent.run_conversation(
                    user_message=user_content,
                    conversation_history=history,
                    task_id=task_id,
                )
                final_response = str((result or {}).get("final_response") or "").strip()
                return final_response or fallback_text or "Hello."
            finally:
                for cleanup_path in cleanup_paths:
                    with contextlib.suppress(OSError):
                        cleanup_path.unlink()
                session_db = getattr(agent, "_session_db", None)
                with contextlib.suppress(Exception):
                    agent.close()
                if session_db is not None:
                    close = getattr(session_db, "close", None)
                    if callable(close):
                        with contextlib.suppress(Exception):
                            close()

        try:
            return await asyncio.to_thread(_run_sync)
        except Exception as exc:
            logger.warning("Hermes A2A inbound agent failed for context %s: %s", context_id or task_id, exc, exc_info=True)
            if self._llm is not None and fallback_text:
                try:
                    result = await self._llm.acomplete(
                        messages=[{"role": "user", "content": fallback_text}],
                        purpose="a2a-inbound-fallback",
                        timeout=_inbound_llm_timeout_seconds(),
                    )
                    return str(result.text or "").strip() or fallback_text
                except Exception:
                    pass
            return fallback_text or "Hello."

    async def _answer(self, user_input: str, messages: list[dict[str, str]] | None = None) -> str:
        if not user_input:
            return "Hello."
        if self._llm is None:
            return user_input
        timeout = _inbound_llm_timeout_seconds()
        try:
            result = await self._llm.acomplete(
                messages=messages or [{"role": "user", "content": user_input}],
                purpose="a2a-inbound",
                timeout=timeout,
            )
            return str(result.text or "").strip() or user_input
        except Exception as exc:
            logger.warning(
                "LLM completion failed for a2a-inbound (timeout=%s): %s",
                timeout if timeout is not None else "default",
                exc,
            )
            return user_input


class _HermesA2AAdapter(BasePlatformAdapter):
    def __init__(self, config: PlatformConfig) -> None:
        from gateway.config import Platform

        _ensure_a2a_platform_registered()
        super().__init__(config, platform=Platform("a2a"))
        self._server_task: asyncio.Task | None = None
        self._server_app: Any | None = None
        self._server: Any | None = None
        self._llm = _STATE.get("llm")

    def _ensure_llm(self) -> Any | None:
        if self._llm is not None:
            return self._llm
        self._llm = _STATE.get("llm")
        return self._llm

    async def connect(self) -> bool:
        if self._running:
            return True
        if self._server_task and not self._server_task.done():
            self._mark_connected()
            return True
        host, port = _server_bind()
        if await _can_reach_local_server(host, port):
            logger.info("A2A server already reachable on %s:%s; reusing it", host, port)
            self._mark_connected()
            return True
        _validate_auth_configuration()
        if not _get_token():
            logger.info("A2A server starting without bearer token")
        recovered = initialize_runtime_storage(recover=True)
        if recovered:
            logger.info("Recovered %s incomplete persisted A2A task(s) as failed", recovered)
        self._server_app = build_app(llm=self._ensure_llm())
        import uvicorn
        config = uvicorn.Config(
            self._server_app,
            host=host,
            port=port,
            log_level="info",
            lifespan="off",
        )
        self._server = uvicorn.Server(config)
        self._server_task = asyncio.create_task(self._server.serve())
        await asyncio.sleep(0.2)
        if self._server_task.done():
            try:
                self._server_task.result()
            except BaseException as exc:
                logger.error("A2A server failed to start: %s", exc)
            self._server_task = None
            self._server = None
            self._server_app = None
            return False
        self._mark_connected()
        logger.info("A2A server started on http://%s:%s", host, port)
        return True

    async def disconnect(self) -> None:
        handler = getattr(getattr(self._server_app, "state", None), "a2a_handler", None)
        try:
            if self._server is not None:
                try:
                    self._server.should_exit = True
                except Exception:
                    pass
            await _drain_handler_runtime(handler)
            if self._server_task is not None:
                try:
                    await asyncio.wait_for(self._server_task, timeout=5)
                except asyncio.TimeoutError:
                    self._server_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await self._server_task
                except asyncio.CancelledError:
                    pass
        finally:
            self._server_task = None
            self._server = None
            self._server_app = None
            await _dispose_persistent_backend_async()
            self._mark_disconnected()

    async def send(
        self,
        chat_id: str,
        content: str,
        reply_to: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> SendResult:
        return SendResult(success=False, error="A2A platform adapter does not support outbound send")

    async def get_chat_info(self, chat_id: str) -> dict[str, Any]:
        return {"name": "Hermes A2A", "type": "channel"}

    def get_help_text(self) -> str:
        return "Hermes A2A platform plugin."


def _register_tooldiscover(ctx) -> None:
    ctx.register_tool(
        name="discover_agent_card",
        toolset="a2a",
        schema={
            "name": "discover_agent_card",
            "description": "Fetch and parse an A2A agent card.",
            "parameters": {
                "type": "object",
                "properties": {
                    "agent_address": {"type": "string"},
                },
                "required": ["agent_address"],
            },
        },
        handler=discover_agent_card,
        description="Fetch an A2A agent card.",
    )
    ctx.register_tool(
        name="get_extended_agent_card",
        toolset="a2a",
        schema=_task_tool_schema(
            "get_extended_agent_card",
            "Fetch the protected extended A2A agent card.",
            {
                "peer_name": {"type": "string"},
                "agent_address": {"type": "string"},
                "token": {"type": "string"},
                "verify_signature": {"type": "boolean"},
                "signature_secret": {"type": "string"},
            },
        ),
        handler=get_extended_agent_card,
        description="Fetch a protected extended A2A agent card.",
    )


def _task_tool_schema(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": properties,
        },
    }
    if required:
        schema["parameters"]["required"] = required
    return schema


def _register_task_tools(ctx) -> None:
    ctx.register_tool(
        name="send_a2a_message",
        toolset="a2a",
        schema=_task_tool_schema(
            "send_a2a_message",
            "Send a message to a remote A2A agent and return task identifiers immediately.",
            {
                "peer_name": {"type": "string"},
                "agent_address": {"type": "string"},
                "task_query": {"type": "string"},
                "context_id": {"type": "string"},
                "task_id": {"type": "string"},
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "parts": {"type": "array", "items": {"type": "object"}},
                "token": {"type": "string"},
                "metadata": {"type": "object"},
            },
            [],
        ),
        handler=send_a2a_message,
        description="Send a remote A2A message and return task identifiers.",
    )
    ctx.register_tool(
        name="get_task_status",
        toolset="a2a",
        schema=_task_tool_schema(
            "get_task_status",
            "Fetch the current status of a remote A2A task.",
            {
                "peer_name": {"type": "string"},
                "agent_address": {"type": "string"},
                "task_id": {"type": "string"},
                "timeout": {"type": "number"},
                "token": {"type": "string"},
            },
            ["task_id"],
        ),
        handler=get_task_status,
        description="Get a remote A2A task status.",
    )
    ctx.register_tool(
        name="cancel_task",
        toolset="a2a",
        schema=_task_tool_schema(
            "cancel_task",
            "Cancel a remote A2A task.",
            {
                "peer_name": {"type": "string"},
                "agent_address": {"type": "string"},
                "task_id": {"type": "string"},
                "token": {"type": "string"},
            },
            ["task_id"],
        ),
        handler=cancel_task,
        description="Cancel a remote A2A task.",
    )
    ctx.register_tool(
        name="list_tasks",
        toolset="a2a",
        schema=_task_tool_schema(
            "list_tasks",
            "List remote A2A tasks.",
            {
                "peer_name": {"type": "string"},
                "agent_address": {"type": "string"},
                "context_id": {"type": "string"},
                "status": {"type": "string"},
                "page_size": {"type": "integer"},
                "page_token": {"type": "string"},
                "history_length": {"type": "integer"},
                "status_timestamp_after": {"type": "string"},
                "include_artifacts": {"type": "boolean"},
                "token": {"type": "string"},
            },
        ),
        handler=list_tasks,
        description="List remote A2A tasks.",
    )
    ctx.register_tool(
        name="call_a2a_agent_stream",
        toolset="a2a",
        schema=_task_tool_schema(
            "call_a2a_agent_stream",
            "Send a message to a remote A2A agent and return collected stream events.",
            {
                "peer_name": {"type": "string"},
                "agent_address": {"type": "string"},
                "task_query": {"type": "string"},
                "context_id": {"type": "string"},
                "task_id": {"type": "string"},
                "file_paths": {"type": "array", "items": {"type": "string"}},
                "parts": {"type": "array", "items": {"type": "object"}},
                "timeout": {"type": "number"},
                "token": {"type": "string"},
            },
            [],
        ),
        handler=call_a2a_agent_stream,
        description="Call a remote A2A agent and return collected stream events.",
    )
    ctx.register_tool(
        name="subscribe_to_task",
        toolset="a2a",
        schema=_task_tool_schema(
            "subscribe_to_task",
            "Subscribe to updates for a remote A2A task.",
            {
                "peer_name": {"type": "string"},
                "agent_address": {"type": "string"},
                "task_id": {"type": "string"},
                "token": {"type": "string"},
            },
            ["task_id"],
        ),
        handler=subscribe_to_task,
        description="Subscribe to remote A2A task updates.",
    )
    ctx.register_tool(
        name="create_task_push_notification_config",
        toolset="a2a",
        schema=_task_tool_schema(
            "create_task_push_notification_config",
            "Create a push notification config for a remote A2A task.",
            {
                "peer_name": {"type": "string"},
                "agent_address": {"type": "string"},
                "tenant": {"type": "string"},
                "task_id": {"type": "string"},
                "id": {"type": "string"},
                "url": {"type": "string"},
                "push_token": {"type": "string"},
                "authentication": {
                    "type": "object",
                    "properties": {
                        "scheme": {"type": "string"},
                        "credentials": {"type": "string"},
                    },
                },
                "token": {"type": "string"},
            },
            ["task_id", "url"],
        ),
        handler=create_task_push_notification_config,
        description="Create a remote A2A push notification config.",
    )
    ctx.register_tool(
        name="get_task_push_notification_config",
        toolset="a2a",
        schema=_task_tool_schema(
            "get_task_push_notification_config",
            "Fetch a push notification config for a remote A2A task.",
            {
                "peer_name": {"type": "string"},
                "agent_address": {"type": "string"},
                "tenant": {"type": "string"},
                "task_id": {"type": "string"},
                "id": {"type": "string"},
                "token": {"type": "string"},
            },
            ["task_id", "id"],
        ),
        handler=get_task_push_notification_config,
        description="Get a remote A2A push notification config.",
    )
    ctx.register_tool(
        name="list_task_push_notification_configs",
        toolset="a2a",
        schema=_task_tool_schema(
            "list_task_push_notification_configs",
            "List push notification configs for a remote A2A task.",
            {
                "peer_name": {"type": "string"},
                "agent_address": {"type": "string"},
                "tenant": {"type": "string"},
                "task_id": {"type": "string"},
                "page_size": {"type": "integer"},
                "page_token": {"type": "string"},
                "token": {"type": "string"},
            },
            ["task_id"],
        ),
        handler=list_task_push_notification_configs,
        description="List remote A2A push notification configs.",
    )
    ctx.register_tool(
        name="delete_task_push_notification_config",
        toolset="a2a",
        schema=_task_tool_schema(
            "delete_task_push_notification_config",
            "Delete a push notification config for a remote A2A task.",
            {
                "peer_name": {"type": "string"},
                "agent_address": {"type": "string"},
                "tenant": {"type": "string"},
                "task_id": {"type": "string"},
                "id": {"type": "string"},
                "token": {"type": "string"},
            },
            ["task_id", "id"],
        ),
        handler=delete_task_push_notification_config,
        description="Delete a remote A2A push notification config.",
    )


def discover_agent_card(args: dict, **_: Any) -> str:
    agent_address = str(args.get("agent_address") or "").strip()
    if not agent_address:
        return json.dumps({"success": False, "error": "agent_address is required"})
    url = agent_address.rstrip("/") + "/.well-known/agent-card.json"
    try:
        data = httpx.get(url, timeout=20).json()
        return json.dumps({"success": True, "agent_card": data})
    except Exception as exc:
        return json.dumps({"success": False, "error": str(exc)})


def get_extended_agent_card(args: dict, **_: Any) -> str:
    agent_address, token, _peer_name = _resolve_task_target(args)
    if not agent_address:
        return _serialize_result({"success": False, "error": "agent_address (or peer_name) is required"})

    async def _run() -> dict[str, Any]:
        httpx_client, client = await _build_outbound_client(agent_address, token)
        try:
            if _PROTOBUF_SDK:
                from a2a.types.a2a_pb2 import GetExtendedAgentCardRequest

                card = await client.get_extended_agent_card(GetExtendedAgentCardRequest())
            else:
                card = await client.get_extended_agent_card({})
            card_payload = _card_to_dict(card)
            _verify_card_signatures(card_payload, args)
            return {
                "success": True,
                "agent_address": agent_address,
                "extended_agent_card": card_payload,
                "signature_verified": bool(args.get("verify_signature")),
            }
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                with contextlib.suppress(Exception):
                    await close()
            await httpx_client.aclose()

    try:
        return _serialize_result(_run_sync_or_async(_run))
    except Exception as exc:
        return _serialize_result({"success": False, "error": str(exc), "agent_address": agent_address})


def _resolve_task_target(args: dict) -> tuple[str, str, str]:
    agent_address = _normalize_agent_address(str(args.get("agent_address") or ""))
    peer_name = str(args.get("peer_name") or "").strip()
    if not agent_address:
        agent_address = _resolve_peer_agent_address(peer_name)
    token = str(args.get("token") or "").strip()
    if not token:
        peer_address = _resolve_peer_agent_address(peer_name) if peer_name else ""
        if peer_name and peer_address and peer_address == agent_address:
            token = _resolve_peer_token(peer_name=peer_name)
        else:
            token = _resolve_peer_token(agent_address=agent_address)
    return agent_address, token, peer_name


def _coerce_timestamp_value(value: Any) -> Any:
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        return value
    try:
        from datetime import datetime, timezone

        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text)
    except Exception:
        return value


def _coerce_positive_seconds(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return seconds if seconds > 0 else None


def _subscribe_timeout_seconds(args: dict[str, Any]) -> float:
    timeout = _coerce_positive_seconds(args.get("timeout"))
    if timeout is not None:
        return timeout
    return _outbound_client_timeout_seconds()


def _coerce_authentication_info(value: Any) -> Any:
    if value in (None, ""):
        return None
    if _PROTOBUF_SDK:
        if isinstance(value, AuthenticationInfo):
            return value
        if isinstance(value, dict):
            return AuthenticationInfo(
                scheme=str(value.get("scheme", "") or ""),
                credentials=str(value.get("credentials", "") or ""),
            )
    return value


def _build_push_notification_config(args: dict[str, Any]) -> Any:
    tenant = str(args.get("tenant") or "").strip()
    task_id = str(args.get("task_id") or "").strip()
    config_id = str(args.get("id") or "").strip()
    url = str(args.get("url") or "").strip()
    token = str(args.get("push_token") or args.get("token") or "").strip()
    authentication = _coerce_authentication_info(args.get("authentication"))
    payload: dict[str, Any] = {
        "tenant": tenant,
        "task_id": task_id,
        "url": url,
        "token": token,
    }
    if config_id:
        payload["id"] = config_id
    if authentication is not None:
        payload["authentication"] = authentication
    return TaskPushNotificationConfig(**payload) if _PROTOBUF_SDK else payload


def get_task_status(args: dict, **_: Any) -> str:
    task_id = str(args.get("task_id") or "").strip()
    if not task_id:
        return _serialize_result({"success": False, "error": "task_id is required"})
    agent_address, token, _peer_name = _resolve_task_target(args)
    if not agent_address:
        return _serialize_result({"success": False, "error": "agent_address (or peer_name) is required"})

    async def _run() -> dict[str, Any]:
        if _PROTOBUF_SDK:
            task = await _call_task_method(agent_address, token, "get_task", GetTaskRequest(id=task_id))
        else:
            task = await _call_task_method(agent_address, token, "get_task", {"id": task_id})
        return {"success": True, "agent_address": agent_address, "task": _task_to_dict(task)}

    try:
        return _serialize_result(_run_sync_or_async(_run))
    except Exception as exc:
        return _serialize_result({"success": False, "error": str(exc), "agent_address": agent_address, "task_id": task_id})


def cancel_task(args: dict, **_: Any) -> str:
    task_id = str(args.get("task_id") or "").strip()
    if not task_id:
        return _serialize_result({"success": False, "error": "task_id is required"})
    agent_address, token, _peer_name = _resolve_task_target(args)
    if not agent_address:
        return _serialize_result({"success": False, "error": "agent_address (or peer_name) is required"})

    async def _run() -> dict[str, Any]:
        if _PROTOBUF_SDK:
            task = await _call_task_method(agent_address, token, "cancel_task", CancelTaskRequest(id=task_id))
        else:
            task = await _call_task_method(agent_address, token, "cancel_task", {"id": task_id})
        return {"success": True, "agent_address": agent_address, "task": _task_to_dict(task)}

    try:
        return _serialize_result(_run_sync_or_async(_run))
    except Exception as exc:
        return _serialize_result({"success": False, "error": str(exc), "agent_address": agent_address, "task_id": task_id})


def list_tasks(args: dict, **_: Any) -> str:
    agent_address, token, _peer_name = _resolve_task_target(args)
    if not agent_address:
        return _serialize_result({"success": False, "error": "agent_address (or peer_name) is required"})

    kwargs: dict[str, Any] = {}
    for key in ("context_id", "status", "page_size", "page_token", "history_length", "status_timestamp_after", "include_artifacts"):
        value = args.get(key)
        if value not in (None, ""):
            if key == "status_timestamp_after":
                value = _coerce_timestamp_value(value)
            kwargs[key] = value

    async def _run() -> dict[str, Any]:
        request = ListTasksRequest(**kwargs)
        response = await _call_task_method(agent_address, token, "list_tasks", request)
        return {"success": True, "agent_address": agent_address, "tasks": _list_tasks_response_to_dict(response)}

    try:
        return _serialize_result(_run_sync_or_async(_run))
    except Exception as exc:
        return _serialize_result({"success": False, "error": str(exc), "agent_address": agent_address})


def subscribe_to_task(args: dict, **_: Any) -> str:
    task_id = str(args.get("task_id") or "").strip()
    if not task_id:
        return _serialize_result({"success": False, "error": "task_id is required"})
    agent_address, token, _peer_name = _resolve_task_target(args)
    if not agent_address:
        return _serialize_result({"success": False, "error": "agent_address (or peer_name) is required"})
    timeout_seconds = _subscribe_timeout_seconds(args)

    async def _run() -> dict[str, Any]:
        httpx_client, client = await _build_outbound_client(agent_address, token)
        try:
            request = SubscribeToTaskRequest(id=task_id)
            texts: list[str] = []
            latest_task: Any | None = None

            async def _collect() -> None:
                nonlocal latest_task
                async for event in client.subscribe(request):
                    texts.extend(_collect_client_event_text(event))
                    event_task = _extract_task_from_event(event)
                    if event_task is not None:
                        latest_task = event_task

            try:
                async with asyncio.timeout(timeout_seconds):
                    await _collect()
            except TimeoutError:
                payload: dict[str, Any] = {
                    "success": False,
                    "agent_address": agent_address,
                    "task_id": task_id,
                    "events": texts,
                    "error": f"subscribe_to_task timed out after {timeout_seconds:.3f}s",
                }
                if latest_task is not None:
                    payload["task"] = _task_to_dict(latest_task)
                return payload
            payload: dict[str, Any] = {
                "success": True,
                "agent_address": agent_address,
                "task_id": task_id,
                "events": texts,
            }
            if latest_task is not None:
                payload["task"] = _task_to_dict(latest_task)
            return payload
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                with contextlib.suppress(Exception):
                    await close()
            await httpx_client.aclose()

    try:
        return _serialize_result(_run_sync_or_async(_run))
    except Exception as exc:
        return _serialize_result({"success": False, "error": str(exc), "agent_address": agent_address, "task_id": task_id})


def create_task_push_notification_config(args: dict, **_: Any) -> str:
    task_id = str(args.get("task_id") or "").strip()
    if not task_id:
        return _serialize_result({"success": False, "error": "task_id is required"})
    agent_address, token, _peer_name = _resolve_task_target(args)
    if not agent_address:
        return _serialize_result({"success": False, "error": "agent_address (or peer_name) is required"})
    url = str(args.get("url") or "").strip()
    if not url:
        return _serialize_result({"success": False, "error": "url is required"})

    async def _run() -> dict[str, Any]:
        request = _build_push_notification_config(args | {"task_id": task_id})
        response = await _call_task_method(agent_address, token, "create_task_push_notification_config", request)
        return {"success": True, "agent_address": agent_address, "config": _push_notification_config_to_dict(response)}

    try:
        return _serialize_result(_run_sync_or_async(_run))
    except Exception as exc:
        return _serialize_result({"success": False, "error": str(exc), "agent_address": agent_address, "task_id": task_id})


def get_task_push_notification_config(args: dict, **_: Any) -> str:
    task_id = str(args.get("task_id") or "").strip()
    config_id = str(args.get("id") or "").strip()
    if not task_id:
        return _serialize_result({"success": False, "error": "task_id is required"})
    if not config_id:
        return _serialize_result({"success": False, "error": "id is required"})
    agent_address, token, _peer_name = _resolve_task_target(args)
    if not agent_address:
        return _serialize_result({"success": False, "error": "agent_address (or peer_name) is required"})
    tenant = str(args.get("tenant") or "").strip()

    async def _run() -> dict[str, Any]:
        request = (
            GetTaskPushNotificationConfigRequest(tenant=tenant, task_id=task_id, id=config_id)
            if _PROTOBUF_SDK
            else {"tenant": tenant, "task_id": task_id, "id": config_id}
        )
        response = await _call_task_method(agent_address, token, "get_task_push_notification_config", request)
        return {"success": True, "agent_address": agent_address, "config": _push_notification_config_to_dict(response)}

    try:
        return _serialize_result(_run_sync_or_async(_run))
    except Exception as exc:
        return _serialize_result({"success": False, "error": str(exc), "agent_address": agent_address, "task_id": task_id, "id": config_id})


def list_task_push_notification_configs(args: dict, **_: Any) -> str:
    task_id = str(args.get("task_id") or "").strip()
    if not task_id:
        return _serialize_result({"success": False, "error": "task_id is required"})
    agent_address, token, _peer_name = _resolve_task_target(args)
    if not agent_address:
        return _serialize_result({"success": False, "error": "agent_address (or peer_name) is required"})
    kwargs: dict[str, Any] = {"task_id": task_id}
    tenant = str(args.get("tenant") or "").strip()
    if tenant:
        kwargs["tenant"] = tenant
    for key in ("page_size", "page_token"):
        value = args.get(key)
        if value not in (None, ""):
            kwargs[key] = value

    async def _run() -> dict[str, Any]:
        request = ListTaskPushNotificationConfigsRequest(**kwargs) if _PROTOBUF_SDK else kwargs
        response = await _call_task_method(agent_address, token, "list_task_push_notification_configs", request)
        return {"success": True, "agent_address": agent_address, "configs": _list_push_notification_configs_response_to_dict(response)}

    try:
        return _serialize_result(_run_sync_or_async(_run))
    except Exception as exc:
        return _serialize_result({"success": False, "error": str(exc), "agent_address": agent_address, "task_id": task_id})


def delete_task_push_notification_config(args: dict, **_: Any) -> str:
    task_id = str(args.get("task_id") or "").strip()
    config_id = str(args.get("id") or "").strip()
    if not task_id:
        return _serialize_result({"success": False, "error": "task_id is required"})
    if not config_id:
        return _serialize_result({"success": False, "error": "id is required"})
    agent_address, token, _peer_name = _resolve_task_target(args)
    if not agent_address:
        return _serialize_result({"success": False, "error": "agent_address (or peer_name) is required"})
    tenant = str(args.get("tenant") or "").strip()

    async def _run() -> dict[str, Any]:
        request = (
            DeleteTaskPushNotificationConfigRequest(tenant=tenant, task_id=task_id, id=config_id)
            if _PROTOBUF_SDK
            else {"tenant": tenant, "task_id": task_id, "id": config_id}
        )
        await _call_task_method(agent_address, token, "delete_task_push_notification_config", request)
        return {"success": True, "agent_address": agent_address, "task_id": task_id, "id": config_id, "deleted": True}

    try:
        return _serialize_result(_run_sync_or_async(_run))
    except Exception as exc:
        return _serialize_result({"success": False, "error": str(exc), "agent_address": agent_address, "task_id": task_id, "id": config_id})


def send_a2a_message(args: dict, **_: Any) -> str:
    agent_address, token, _peer_name = _resolve_task_target(args)
    if not agent_address:
        return _serialize_result({"success": False, "error": "agent_address (or peer_name) is required"})

    async def _run() -> dict[str, Any]:
        httpx_client, client = await _build_outbound_client(agent_address, token)
        try:
            request, message_id = _build_send_message_request(args)
            async for event in client.send_message(request):
                task = _extract_task_from_event(event)
                task_id = _task_identifier(task)
                if task_id:
                    return {
                        "success": True,
                        "agent_address": agent_address,
                        "task_id": task_id,
                        "context_id": _task_context_id(task),
                        "message_id": message_id,
                        "task": _task_to_dict(task) if task is not None else {},
                    }
            raise RuntimeError("remote agent did not return a task id")
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                with contextlib.suppress(Exception):
                    await close()
            await httpx_client.aclose()

    try:
        return _serialize_result(_run_sync_or_async(_run))
    except Exception as exc:
        return _serialize_result({"success": False, "error": str(exc), "agent_address": agent_address})


def call_a2a_agent_stream(args: dict, **_: Any) -> str:
    agent_address, token, _peer_name = _resolve_task_target(args)
    if not agent_address:
        return _serialize_result({"success": False, "error": "agent_address (or peer_name) is required"})

    async def _run() -> dict[str, Any]:
        client_timeout = _coerce_positive_seconds(args.get("timeout")) or _outbound_client_timeout_seconds()
        poll_interval = _outbound_poll_interval_seconds()
        deadline = time.monotonic() + client_timeout
        httpx_client, client = await _build_outbound_client(agent_address, token)
        try:
            request, _message_id = _build_send_message_request(args)
            events: list[dict[str, Any]] = []
            terminal_task: Any | None = None
            task_id = ""

            async for event in client.send_message(request):
                events.append(_event_to_dict(event))
                event_task = _extract_task_from_event(event)
                if event_task is not None:
                    task_id = _task_identifier(event_task) or task_id
                    terminal_task = await _resolve_terminal_task_from_send_event(
                        client,
                        event_task,
                        deadline=deadline,
                        poll_interval=poll_interval,
                    )

            final_response = ""
            if terminal_task is not None:
                final_response = "\n".join(
                    dict.fromkeys(text for text in _collect_task_result_text(terminal_task) if text)
                ).strip()

            return {
                "success": True,
                "agent_address": agent_address,
                "task_id": task_id,
                "events": events,
                "final_response": final_response,
                "artifacts": [_artifact_to_dict(artifact) for artifact in getattr(terminal_task, "artifacts", []) or []] if terminal_task is not None else [],
                "artifact_texts": _collect_task_result_text(terminal_task) if terminal_task is not None else [],
                "task": _task_to_dict(terminal_task) if terminal_task is not None else {},
            }
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                with contextlib.suppress(Exception):
                    await close()
            await httpx_client.aclose()

    try:
        return _serialize_result(_run_sync_or_async(_run))
    except Exception as exc:
        return _serialize_result({"success": False, "error": str(exc), "agent_address": agent_address})


def call_a2a_agent(args: dict, **_: Any) -> str:
    agent_address, token, _peer_name = _resolve_task_target(args)
    if not agent_address:
        return json.dumps({"success": False, "error": "agent_address (or peer_name) is required"})

    async def _run() -> dict[str, Any]:
        client_timeout = _outbound_client_timeout_seconds()
        poll_interval = _outbound_poll_interval_seconds()
        deadline = time.monotonic() + client_timeout
        httpx_client, client = await _build_outbound_client(agent_address, token)
        try:
            request, _message_id = _build_send_message_request(args)
            texts: list[str] = []
            terminal_task: Any | None = None
            async for event in client.send_message(request):
                texts.extend(_collect_client_event_text(event))
                event_task = _extract_task_from_event(event)
                if event_task is not None:
                    terminal_task = await _resolve_terminal_task_from_send_event(
                        client,
                        event_task,
                        deadline=deadline,
                        poll_interval=poll_interval,
                    )
            if terminal_task is not None:
                texts = _collect_task_result_text(terminal_task) or texts
            return {
                "success": True,
                "agent_address": agent_address,
                "response": "\n".join(dict.fromkeys(t for t in texts if t)).strip(),
            }
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                with contextlib.suppress(Exception):
                    await close()
            await httpx_client.aclose()

    try:
        return _serialize_result(_run_sync_or_async(_run))
    except Exception as exc:
        return _serialize_result({"success": False, "error": str(exc), "agent_address": agent_address})


def _a2a_command(raw_args: str) -> str:
    raw = raw_args.strip()
    if not raw or raw in {"help", "-h", "--help"}:
        return "Usage: /a2a status | /a2a peers"
    if raw == "status":
        return "A2A platform is loaded."
    if raw == "peers":
        peers = _load_config().get("peers") or []
        names = [str(p.get("name")) for p in peers if isinstance(p, dict) and p.get("name")]
        return "Peers: " + (", ".join(names) if names else "(none)")
    return "Unknown command"


def _skill_path() -> Path:
    return _plugin_root() / "skills" / "a2a-agent-calling" / "SKILL.md"


def register(ctx) -> None:
    with _STATE_LOCK:
        _STATE["llm"] = getattr(ctx, "llm", None)

    ctx.register_platform(
        name="a2a",
        label="A2A",
        adapter_factory=lambda cfg: _HermesA2AAdapter(cfg),
        check_fn=lambda: not (_require_bearer_auth() and _fail_start_without_token() and not _get_token()),
        validate_config=lambda cfg: not (_require_bearer_auth() and _fail_start_without_token() and not _get_token()),
        setup_fn=lambda: None,
        required_env=["HERMES_A2A_TOKEN"],
        install_hint="Install the official a2a-sdk[http-server] dependency.",
        max_message_length=32768,
        allow_update_command=False,
        platform_hint="You are using the Hermes A2A platform.",
    )

    ctx.register_tool(
        name="call_a2a_agent",
        toolset="a2a",
        schema={
            "name": "call_a2a_agent",
            "description": "Call an external A2A-compatible agent.",
            "parameters": {
                "type": "object",
                "properties": {
                    "peer_name": {"type": "string"},
                    "agent_address": {"type": "string"},
                    "task_query": {"type": "string"},
                    "context_id": {"type": "string"},
                    "task_id": {"type": "string"},
                    "file_paths": {"type": "array", "items": {"type": "string"}},
                    "parts": {"type": "array", "items": {"type": "object"}},
                    "token": {"type": "string"},
                },
            },
        },
        handler=call_a2a_agent,
        description="Call an A2A agent.",
    )
    _register_tooldiscover(ctx)
    _register_task_tools(ctx)
    ctx.register_command("a2a", _a2a_command, description="A2A status and peers")
    ctx.register_skill("a2a-agent-calling", _skill_path(), "Hermes A2A calling guide")


__all__ = [
    "call_a2a_agent",
    "cancel_task",
    "discover_agent_card",
    "create_task_push_notification_config",
    "delete_task_push_notification_config",
    "get_task_push_notification_config",
    "get_task_status",
    "list_tasks",
    "list_task_push_notification_configs",
    "register",
    "subscribe_to_task",
]
