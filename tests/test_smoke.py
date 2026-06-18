from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import importlib.util
import tempfile
import sys
from pathlib import Path

from starlette.requests import Request


def test_plugin_importable():
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader


def test_runtime_timeout_helpers():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert mod._outbound_client_timeout_seconds() > 0
    assert mod._outbound_poll_interval_seconds() > 0
    assert mod._is_terminal_task_state("completed") is True
    assert mod._is_terminal_task_state("working") is False
    assert mod._database_path().name == "a2a.sqlite3"
    assert mod._require_bearer_auth() is True
    assert mod._allow_anonymous_agent_card() is True
    assert mod._fail_start_without_token() is True


def test_collect_task_result_prefers_artifact_text():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakePart:
        def __init__(self, text):
            self.text = text

    class FakeArtifact:
        def __init__(self, parts):
            self.parts = parts

    class FakeMessage:
        def __init__(self, parts):
            self.parts = parts

    class FakeStatus:
        def __init__(self, message):
            self.message = message

    class FakeTask:
        def __init__(self):
            self.artifacts = [FakeArtifact([FakePart("final answer")])]
            self.status = FakeStatus(FakeMessage([FakePart("Working...")]))

    assert mod._collect_task_result_text(FakeTask()) == ["final answer"]


def test_register_and_build_app():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeCtx:
        def __init__(self):
            self.platforms = []
            self.tools = []
            self.commands = []
            self.skills = []
            self.llm = None

        def register_platform(self, **kwargs):
            self.platforms.append(kwargs)

        def register_tool(self, **kwargs):
            self.tools.append(kwargs)

        def register_command(self, *args, **kwargs):
            self.commands.append((args, kwargs))

        def register_skill(self, *args, **kwargs):
            self.skills.append((args, kwargs))

    ctx = FakeCtx()
    mod.register(ctx)

    assert len(ctx.platforms) == 1
    assert len(ctx.tools) == 13
    assert len(ctx.commands) == 1
    assert len(ctx.skills) == 1
    card = mod._build_agent_card()
    extended_card = mod._build_extended_agent_card()
    assert card.capabilities.push_notifications is True
    assert card.capabilities.extended_agent_card is True
    assert "bearerAuth" in card.security_schemes
    assert len(card.security_requirements) == 0
    assert "bearerAuth" in extended_card.security_schemes
    assert len(extended_card.security_requirements) == 1
    assert mod.build_app() is not None


def test_task_tools_return_json():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeTask:
        id = "t1"
        context_id = "c1"
        status = None
        artifacts = []
        history = []

    assert mod._task_to_dict(FakeTask())["id"] == "t1"
    assert mod._list_tasks_response_to_dict(type("Resp", (), {"tasks": [FakeTask()], "next_page_token": "", "page_size": 1, "total_size": 1})())["total_size"] == 1

def test_subscribe_timeout_config_helper():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert mod._subscribe_timeout_seconds({"timeout": 1.5}) == 1.5
    assert mod._subscribe_timeout_seconds({"timeout": "2"}) == 2.0
    assert mod._subscribe_timeout_seconds({"timeout": 0}) > 0



def test_adapter_reuses_existing_server():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    from gateway.config import PlatformConfig

    adapter = mod._HermesA2AAdapter(PlatformConfig(enabled=True))

    async def _run():
        ok = await adapter.connect()
        assert ok is True
        assert adapter.is_connected is True
        await adapter.disconnect()
        assert adapter.is_connected is False

    asyncio.run(_run())


def test_subscribe_timeout_returns_failure():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeClient:
        async def subscribe(self, request):
            while True:
                await asyncio.sleep(0.01)
                if False:
                    yield request

        async def close(self):
            return None

    class FakeHttpxClient:
        async def aclose(self):
            return None

    async def fake_build_outbound_client(agent_address, token):
        return FakeHttpxClient(), FakeClient()

    async def fake_resolver(*args, **kwargs):
        return None

    mod._build_outbound_client = fake_build_outbound_client
    result = mod.subscribe_to_task({"agent_address": "http://127.0.0.1:18803", "task_id": "t1", "timeout": 0.01})
    assert '"success": false' in result
    assert 'timed out' in result


def test_event_to_dict_normalizes_message_and_task():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    if mod._PROTOBUF_SDK:
        message = mod.Message(
            role=mod.Role.ROLE_USER,
            message_id="m1",
            parts=[mod.Part(text="hello")],
        )
        payload = mod._event_to_dict(message)
        assert payload["type"] == "message"
        assert payload["text"] == "hello"

        task = mod.Task(
            id="task-1",
            context_id="ctx-1",
            status=mod.TaskStatus(state=mod.TaskState.TASK_STATE_COMPLETED),
        )
        payload = mod._event_to_dict(task)
        assert payload["type"] == "task"
        assert payload["task_id"] == "task-1"


def test_send_a2a_message_returns_identifiers():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeClient:
        async def send_message(self, request):
            yield mod.Task(
                id="task-send-1",
                context_id="ctx-send-1",
                status=mod.TaskStatus(state=mod.TaskState.TASK_STATE_SUBMITTED),
            )

        async def close(self):
            return None

    class FakeHttpxClient:
        async def aclose(self):
            return None

    async def fake_build_outbound_client(agent_address, token):
        return FakeHttpxClient(), FakeClient()

    mod._build_outbound_client = fake_build_outbound_client
    payload = mod.json.loads(
        mod.send_a2a_message(
            {
                "agent_address": "http://127.0.0.1:18803",
                "task_query": "hello",
            }
        )
    )
    assert payload["success"] is True
    assert payload["task_id"] == "task-send-1"
    assert payload["context_id"] == "ctx-send-1"
    assert payload["message_id"]


def test_build_message_parts_supports_text_file_and_structured_parts():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "sample.txt"
        path.write_text("file-body", encoding="utf-8")
        parts = mod._build_message_parts(
            {
                "task_query": "hello",
                "file_paths": [str(path)],
                "parts": [
                    {"url": "https://example.com/a.png", "filename": "a.png"},
                    {"raw": base64.b64encode(b"raw-body").decode("ascii"), "filename": "raw.bin"},
                    {"data": {"k": "v"}, "metadata": {"m": 1}},
                ],
            }
        )
        dumped = [mod._part_to_dict(part) for part in parts]
        assert dumped[0]["text"] == "hello"
        assert any(part.get("text") == "file-body" for part in dumped)
        assert any(part.get("url") == "https://example.com/a.png" for part in dumped)
        assert any(part.get("raw") for part in dumped)
        assert any(part.get("data") == {"k": "v"} for part in dumped)


def test_build_send_message_request_supports_context_and_task_reuse():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    request, _message_id = mod._build_send_message_request(
        {
            "task_query": "hello",
            "context_id": "ctx-123",
            "task_id": "task-123",
        }
    )
    message = request.message if hasattr(request, "message") else request
    assert getattr(message, "context_id", "") == "ctx-123" or getattr(message, "contextId", "") == "ctx-123"
    assert getattr(message, "task_id", "") == "task-123" or getattr(message, "taskId", "") == "task-123"


def test_executor_builds_messages_from_context_history():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeTaskStore:
        async def list(self, request, call_context):
            task = mod.Task(
                id="task-old",
                context_id="ctx-same",
                status=mod.TaskStatus(state=mod.TaskState.TASK_STATE_COMPLETED),
                history=[
                    mod.Message(
                        role=mod.Role.ROLE_USER,
                        message_id="u1",
                        parts=[mod.Part(text="第一轮用户问题")],
                    )
                ],
                artifacts=[mod.Artifact(parts=[mod.Part(text="第一轮助手回答")])],
            )
            return type("Resp", (), {"tasks": [task], "next_page_token": ""})()

    class FakeLLM:
        def __init__(self):
            self.messages = None

        async def acomplete(self, *, messages, purpose, timeout):
            self.messages = messages
            return type("Resp", (), {"text": "第二轮答案"})()

    from a2a.types.a2a_pb2 import SendMessageRequest

    request = SendMessageRequest(
        message=mod.Message(
            role=mod.Role.ROLE_USER,
            message_id="u2",
            context_id="ctx-same",
            parts=[mod.Part(text="第二轮用户问题")],
        ),
        configuration=mod.SendMessageConfiguration(return_immediately=True),
    )
    llm = FakeLLM()
    executor = mod._HermesA2AExecutor(llm=llm, task_store=FakeTaskStore())
    context = mod.RequestContext(
        call_context=mod.ServerCallContext(),
        request=request,
        context_id="ctx-same",
    )

    messages = mod._run_sync_or_async(lambda: executor._build_messages(context, "第二轮用户问题"))
    result = mod._run_sync_or_async(lambda: executor._answer("第二轮用户问题", messages))
    assert result == "第二轮答案"
    assert llm.messages == [
        {"role": "user", "content": "第一轮用户问题"},
        {"role": "assistant", "content": "第一轮助手回答"},
        {"role": "user", "content": "第二轮用户问题"},
    ]


def test_part_to_dict_and_build_message_parts_support_file_parts_on_pydantic_sdk():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "sample.txt"
        path.write_text("file-body", encoding="utf-8")
        parts = mod._build_message_parts(
            {
                "task_query": "hello",
                "file_paths": [str(path)],
                "parts": [
                    {"url": "https://example.com/a.png", "filename": "a.png", "media_type": "image/png"},
                    {"raw": base64.b64encode(b"raw-body").decode("ascii"), "filename": "raw.bin"},
                    {"data": {"k": "v"}, "metadata": {"m": 1}},
                ],
            }
        )
    dumped = [mod._part_to_dict(part) for part in parts]
    assert dumped[0]["text"] == "hello"
    assert any(part.get("text") == "file-body" for part in dumped)
    assert any(part.get("url") == "https://example.com/a.png" for part in dumped)
    assert any(part.get("raw") for part in dumped)
    assert any(part.get("data") == {"k": "v"} for part in dumped)


def test_message_to_user_content_handles_remote_images_and_binary_files():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    image_message = mod.Message(
        role=mod.Role.ROLE_USER,
        message_id="m-image",
        parts=[mod._build_part_from_dict({"url": "https://example.com/cat.png", "filename": "cat.png", "media_type": "image/png"})],
    )
    image_content = mod._message_to_user_content(image_message)
    assert isinstance(image_content, list)
    assert any(part.get("type") == "image_url" for part in image_content)

    binary_message = mod.Message(
        role=mod.Role.ROLE_USER,
        message_id="m-bin",
        parts=[mod._build_part_from_dict({"raw": base64.b64encode(b"\x00\x01\x02").decode("ascii"), "filename": "blob.bin", "media_type": "application/octet-stream"})],
    )
    binary_content = mod._message_to_user_content(binary_message)
    assert isinstance(binary_content, str)
    assert "Binary file omitted" in binary_content


def test_executor_run_hermes_agent_uses_runtime_agent_path(monkeypatch):
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    calls = {}

    class FakeAgent:
        def run_conversation(self, *, user_message, conversation_history, task_id):
            calls["user_message"] = user_message
            calls["conversation_history"] = conversation_history
            calls["task_id"] = task_id
            return {"final_response": "agent-answer"}

        def close(self):
            calls["closed"] = True

    def _fake_make_inbound_agent(*, session_id, ephemeral_system_prompt=None):
        calls["session_id"] = session_id
        calls["ephemeral_system_prompt"] = ephemeral_system_prompt
        return FakeAgent()

    monkeypatch.setattr(mod, "_make_inbound_agent", _fake_make_inbound_agent)
    monkeypatch.setattr(mod, "_load_session_conversation_history", lambda session_id: [{"role": "assistant", "content": "prev"}])

    message = mod.Message(
        role=mod.Role.ROLE_USER,
        message_id="m1",
        parts=[mod.Part(text="hello")],
    )
    executor = mod._HermesA2AExecutor()
    result = mod._run_sync_or_async(
        lambda: executor._run_hermes_agent(
            context_id="ctx-1",
            task_id="task-1",
            user_message=message,
            fallback_text="hello",
        )
    )
    assert result == "agent-answer"
    assert calls["task_id"] == "task-1"
    assert calls["conversation_history"] == [{"role": "assistant", "content": "prev"}]
    assert calls["ephemeral_system_prompt"] is None
    assert calls["closed"] is True


def test_run_hermes_agent_prefers_vision_enrichment_for_local_images(monkeypatch):
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    calls = {}
    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9WlH0x8AAAAASUVORK5CYII="
    )

    class FakeAgent:
        def run_conversation(self, *, user_message, conversation_history, task_id):
            calls["user_message"] = user_message
            calls["conversation_history"] = conversation_history
            calls["task_id"] = task_id
            return {"final_response": "vision-first"}

        def close(self):
            return None

    async def fake_enrich(content):
        calls["pre_enrich_content"] = content
        return (
            mod._format_inbound_vision_summary("[vision summary]\nA2A VISION 314159\nRED APPLE", "读图"),
            [],
            False,
            True,
        )

    def _fake_make_inbound_agent(*, session_id, ephemeral_system_prompt=None):
        calls["ephemeral_system_prompt"] = ephemeral_system_prompt
        return FakeAgent()

    monkeypatch.setattr(mod, "_make_inbound_agent", _fake_make_inbound_agent)
    monkeypatch.setattr(mod, "_load_session_conversation_history", lambda session_id: [])
    monkeypatch.setattr(mod, "_enrich_user_content_with_vision", fake_enrich)

    with tempfile.TemporaryDirectory() as tmpdir:
        image_path = Path(tmpdir) / "test.png"
        image_path.write_bytes(png_bytes)
        message = mod.Message(
            role=mod.Role.ROLE_USER,
            message_id="m-img",
            parts=[
                mod.Part(text="读图"),
                mod._build_part_from_dict({"url": image_path.as_uri(), "filename": "test.png", "media_type": "image/png"}),
            ],
        )
        executor = mod._HermesA2AExecutor()
        result = mod._run_sync_or_async(
            lambda: executor._run_hermes_agent(
                context_id="ctx-vision",
                task_id="task-vision",
                user_message=message,
                fallback_text="读图",
            )
        )
    assert result == "vision-first"
    assert isinstance(calls["pre_enrich_content"], list)
    assert any(part.get("type") == "image_url" for part in calls["pre_enrich_content"])
    assert calls["user_message"].startswith("[Vision pre-analysis already completed")
    assert "Do not call vision_analyze again" in calls["user_message"]
    assert calls["ephemeral_system_prompt"] == mod._inbound_vision_ephemeral_system_prompt()


def test_enrich_user_content_with_vision_materializes_data_image_and_cleans_up(monkeypatch):
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    captured = {}
    png_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9WlH0x8AAAAASUVORK5CYII="

    class FakeRunner:
        def __init__(self, profile_name=None):
            captured["profile_name"] = profile_name

        async def _enrich_message_with_vision(self, user_text, image_paths):
            captured["user_text"] = user_text
            captured["image_paths"] = list(image_paths)
            assert len(image_paths) == 1
            temp_path = Path(image_paths[0])
            assert temp_path.exists()
            captured["temp_path"] = temp_path
            return f"[vision summary]\n{user_text}"

    monkeypatch.setitem(sys.modules, "gateway.run", type("FakeGatewayRun", (), {"GatewayRunner": FakeRunner}))

    result, cleanup_paths, hard_fail, summary_ready = mod._run_sync_or_async(
        lambda: mod._enrich_user_content_with_vision(
            [
                {"type": "text", "text": "请读图"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png_b64}"}},
            ]
        )
    )
    assert result.startswith("[Vision pre-analysis already completed for the attached image.]")
    assert "[vision summary]\n请读图" in result
    assert hard_fail is False
    assert summary_ready is True
    assert len(cleanup_paths) == 1
    assert cleanup_paths[0] == captured["temp_path"]
    assert captured["temp_path"].exists() is True


def test_strip_image_parts_from_user_content_drops_attachment_scaffold_when_requested():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    content = [
        {"type": "text", "text": "[Attached image: test.png]\nURI: file:///tmp/test.png"},
        {"type": "image_url", "image_url": {"url": "/tmp/test.png"}},
        {"type": "text", "text": "请读图"},
    ]
    stripped = mod._strip_image_parts_from_user_content(content, drop_attachment_text=True)
    assert stripped == "请读图"


def test_enrich_user_content_with_vision_retries_beyond_two_attempts(monkeypatch):
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeRunner:
        def __init__(self):
            self.calls = 0

        async def _enrich_message_with_vision(self, user_text, image_paths):
            self.calls += 1
            if self.calls >= 3:
                return f"[vision summary]\n{user_text}"
            return (
                "[The user sent an image but I couldn't quite see it this time (>_<) "
                "You can try looking at it yourself with vision_analyze using image_url: "
                f"{image_paths[0]}]\n\n{user_text}"
            )

    monkeypatch.setitem(sys.modules, "gateway.run", type("FakeGatewayRun", (), {"GatewayRunner": FakeRunner}))
    monkeypatch.setattr(mod, "_vision_preanalysis_retry_window_seconds", lambda: 5.0)
    monkeypatch.setattr(mod, "_vision_preanalysis_retry_interval_seconds", lambda: 0.0)

    result, cleanup_paths, hard_fail, summary_ready = mod._run_sync_or_async(
        lambda: mod._enrich_user_content_with_vision(
            [
                {"type": "text", "text": "请读图"},
                {"type": "image_url", "image_url": {"url": "/tmp/hermes-a2a-vision-test.png"}},
            ]
        )
    )
    assert hard_fail is False
    assert result.startswith("[Vision pre-analysis already completed for the attached image.]")
    assert "[vision summary]\n请读图" in result
    assert summary_ready is True
    assert cleanup_paths == []


def test_enrich_user_content_with_vision_hard_fails_after_retry_window(monkeypatch):
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeRunner:
        async def _enrich_message_with_vision(self, user_text, image_paths):
            return (
                "[The user sent an image but I couldn't quite see it this time (>_<) "
                "You can try looking at it yourself with vision_analyze using image_url: "
                f"{image_paths[0]}]\n\n{user_text}"
            )

    monkeypatch.setitem(sys.modules, "gateway.run", type("FakeGatewayRun", (), {"GatewayRunner": FakeRunner}))
    monkeypatch.setattr(mod, "_vision_preanalysis_retry_window_seconds", lambda: 0.0)
    monkeypatch.setattr(mod, "_vision_preanalysis_retry_interval_seconds", lambda: 0.0)

    result, cleanup_paths, hard_fail, summary_ready = mod._run_sync_or_async(
        lambda: mod._enrich_user_content_with_vision(
            [
                {"type": "text", "text": "请读图"},
                {"type": "image_url", "image_url": {"url": "/tmp/hermes-a2a-vision-test.png"}},
            ]
        )
    )
    assert hard_fail is True
    assert result == mod._VISION_TEMPORARILY_UNAVAILABLE_TEXT
    assert summary_ready is False
    assert cleanup_paths == []


def test_verify_card_signatures_accepts_valid_hs256_signature():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    protected = "test-protected"
    signature = base64.urlsafe_b64encode(
        hmac.new(b"secret", protected.encode("utf-8"), hashlib.sha256).digest()
    ).decode("ascii").rstrip("=")
    card = {
        "signatures": [
            {
                "protected": protected,
                "signature": signature,
                "header": {"alg": "HS256"},
            }
        ]
    }
    mod._verify_card_signatures(card, {"verify_signature": True, "signature_secret": "secret"})


def test_verify_card_signatures_rejects_invalid_signature():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    card = {
        "signatures": [
            {
                "protected": "test-protected",
                "signature": "invalid",
                "header": {"alg": "HS256"},
            }
        ]
    }
    try:
        mod._verify_card_signatures(card, {"verify_signature": True, "signature_secret": "secret"})
    except ValueError as exc:
        assert "verification failed" in str(exc)
    else:
        raise AssertionError("expected signature verification failure")


def test_call_a2a_agent_stream_returns_events_and_final_response():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    completed_task = mod.Task(
        id="task-stream-1",
        context_id="ctx-stream-1",
        status=mod.TaskStatus(
            state=mod.TaskState.TASK_STATE_COMPLETED,
            message=mod.Message(
                role=mod.Role.ROLE_AGENT,
                message_id="m-agent-1",
                parts=[mod.Part(text="Working...")],
            ),
        ),
        artifacts=[mod.Artifact(parts=[mod.Part(text="STREAM_DONE")])],
    )

    class FakeClient:
        async def send_message(self, request):
            yield completed_task

        async def close(self):
            return None

    class FakeHttpxClient:
        async def aclose(self):
            return None

    async def fake_build_outbound_client(agent_address, token):
        return FakeHttpxClient(), FakeClient()

    mod._build_outbound_client = fake_build_outbound_client
    payload = mod.json.loads(
        mod.call_a2a_agent_stream(
            {
                "agent_address": "http://127.0.0.1:18803",
                "task_query": "hello",
            }
        )
    )
    assert payload["success"] is True
    assert payload["task_id"] == "task-stream-1"
    assert payload["final_response"] == "STREAM_DONE"
    assert payload["artifacts"]
    assert payload["artifact_texts"] == ["STREAM_DONE"]
    assert payload["events"]
    assert payload["events"][0]["type"] == "task"


def test_call_a2a_agent_uses_peer_token_env_from_dotenv_when_env_missing(monkeypatch, tmp_path):
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    hermes_home = tmp_path / "hermes-home"
    hermes_home.mkdir()
    (hermes_home / ".env").write_text("XIAOXIA_A2A_TOKEN=dotenv-token-123\n", encoding="utf-8")
    plugin_dir = hermes_home / "plugins" / "hermes_a2a"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "config.yaml").write_text(
        "peers:\n"
        "  - name: xiaoxia\n"
        "    url: http://127.0.0.1:18800\n"
        "    token_env: XIAOXIA_A2A_TOKEN\n",
        encoding="utf-8",
    )

    captured: dict[str, str] = {}

    completed_task = mod.Task(
        id="task-dotenv-token-1",
        context_id="ctx-dotenv-token-1",
        status=mod.TaskStatus(
            state=mod.TaskState.TASK_STATE_COMPLETED,
            message=mod.Message(
                role=mod.Role.ROLE_AGENT,
                message_id="m-agent-dotenv-token-1",
                parts=[mod.Part(text="ok")],
            ),
        ),
        artifacts=[mod.Artifact(parts=[mod.Part(text="ok")])],
    )

    class FakeClient:
        async def send_message(self, request):
            yield completed_task

        async def close(self):
            return None

    class FakeHttpxClient:
        async def aclose(self):
            return None

    async def fake_build_outbound_client(agent_address, token):
        captured["agent_address"] = agent_address
        captured["token"] = token
        return FakeHttpxClient(), FakeClient()

    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    monkeypatch.delenv("XIAOXIA_A2A_TOKEN", raising=False)
    mod._build_outbound_client = fake_build_outbound_client

    payload = mod.json.loads(
        mod.call_a2a_agent(
            {
                "peer_name": "xiaoxia",
                "task_query": "hello",
            }
        )
    )

    assert payload["success"] is True
    assert captured["agent_address"] == "http://127.0.0.1:18800"
    assert captured["token"] == "dotenv-token-123"


def test_call_a2a_agent_stream_uses_peer_token_env_from_dotenv_when_env_missing(monkeypatch, tmp_path):
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    hermes_home = tmp_path / "hermes-home"
    hermes_home.mkdir()
    (hermes_home / ".env").write_text("XIAOXIA_A2A_TOKEN=dotenv-token-stream-123\n", encoding="utf-8")
    plugin_dir = hermes_home / "plugins" / "hermes_a2a"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "config.yaml").write_text(
        "peers:\n"
        "  - name: xiaoxia\n"
        "    url: http://127.0.0.1:18800\n"
        "    token_env: XIAOXIA_A2A_TOKEN\n",
        encoding="utf-8",
    )

    captured: dict[str, str] = {}

    completed_task = mod.Task(
        id="task-dotenv-token-stream-1",
        context_id="ctx-dotenv-token-stream-1",
        status=mod.TaskStatus(
            state=mod.TaskState.TASK_STATE_COMPLETED,
            message=mod.Message(
                role=mod.Role.ROLE_AGENT,
                message_id="m-agent-dotenv-token-stream-1",
                parts=[mod.Part(text="ok")],
            ),
        ),
        artifacts=[mod.Artifact(parts=[mod.Part(text="ok")])],
    )

    class FakeClient:
        async def send_message(self, request):
            yield completed_task

        async def close(self):
            return None

    class FakeHttpxClient:
        async def aclose(self):
            return None

    async def fake_build_outbound_client(agent_address, token):
        captured["agent_address"] = agent_address
        captured["token"] = token
        return FakeHttpxClient(), FakeClient()

    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    monkeypatch.delenv("XIAOXIA_A2A_TOKEN", raising=False)
    mod._build_outbound_client = fake_build_outbound_client

    payload = mod.json.loads(
        mod.call_a2a_agent_stream(
            {
                "peer_name": "xiaoxia",
                "task_query": "hello",
            }
        )
    )

    assert payload["success"] is True
    assert captured["agent_address"] == "http://127.0.0.1:18800"
    assert captured["token"] == "dotenv-token-stream-123"


def test_call_a2a_agent_does_not_use_global_default_token_without_peer_match(monkeypatch, tmp_path):
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    hermes_home = tmp_path / "hermes-home"
    hermes_home.mkdir()
    (hermes_home / ".env").write_text("A2A_DEFAULT_TOKEN=should-not-be-used\n", encoding="utf-8")

    captured: dict[str, str] = {}

    completed_task = mod.Task(
        id="task-no-default-token-1",
        context_id="ctx-no-default-token-1",
        status=mod.TaskStatus(
            state=mod.TaskState.TASK_STATE_COMPLETED,
            message=mod.Message(
                role=mod.Role.ROLE_AGENT,
                message_id="m-agent-no-default-token-1",
                parts=[mod.Part(text="ok")],
            ),
        ),
        artifacts=[mod.Artifact(parts=[mod.Part(text="ok")])],
    )

    class FakeClient:
        async def send_message(self, request):
            yield completed_task

        async def close(self):
            return None

    class FakeHttpxClient:
        async def aclose(self):
            return None

    async def fake_build_outbound_client(agent_address, token):
        captured["agent_address"] = agent_address
        captured["token"] = token
        return FakeHttpxClient(), FakeClient()

    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    monkeypatch.delenv("A2A_DEFAULT_TOKEN", raising=False)
    mod._build_outbound_client = fake_build_outbound_client

    payload = mod.json.loads(
        mod.call_a2a_agent(
            {
                "agent_address": "http://127.0.0.1:19999",
                "task_query": "hello",
            }
        )
    )

    assert payload["success"] is True
    assert captured["agent_address"] == "http://127.0.0.1:19999"
    assert captured["token"] == ""


def test_get_extended_agent_card_requires_target():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    payload = mod.json.loads(mod.get_extended_agent_card({}))
    assert payload["success"] is False
    assert "agent_address" in payload["error"]


def test_get_extended_agent_card_requires_secret_when_verification_enabled():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeClient:
        async def get_extended_agent_card(self, request):
            return mod._build_extended_agent_card()

        async def close(self):
            return None

    class FakeHttpxClient:
        async def aclose(self):
            return None

    async def fake_build_outbound_client(agent_address, token):
        return FakeHttpxClient(), FakeClient()

    mod._build_outbound_client = fake_build_outbound_client
    payload = mod.json.loads(
        mod.get_extended_agent_card(
            {
                "agent_address": "http://127.0.0.1:18803",
                "verify_signature": True,
            }
        )
    )
    assert payload["success"] is False
    assert "signature_secret" in payload["error"]


def test_drain_handler_runtime_cleans_v2_active_tasks_and_background_tasks():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeAsyncQueue:
        def __init__(self):
            self.shutdown_calls = []

        def shutdown(self, immediate=False):
            self.shutdown_calls.append(immediate)

    class FakeEventQueue:
        def __init__(self):
            self.close_calls = []

        async def close(self, immediate=False):
            self.close_calls.append(immediate)

    class FakeActiveTask:
        def __init__(self, producer_task, consumer_task):
            self._request_queue = FakeAsyncQueue()
            self._event_queue_agent = FakeEventQueue()
            self._event_queue_subscribers = FakeEventQueue()
            self._producer_task = producer_task
            self._consumer_task = consumer_task
            self._is_finished = asyncio.Event()

    class FakeRegistry:
        def __init__(self, active_task, cleanup_task):
            self._active_tasks = {"task-v2": active_task}
            self._cleanup_tasks = {cleanup_task}

    class FakeLegacyQueueManager:
        def __init__(self):
            self.closed = []
            self._task_queue = {"task-a": object(), "task-b": object()}

        async def close(self, task_id):
            self.closed.append(task_id)
            self._task_queue.pop(task_id, None)

    class FakeHandler:
        def __init__(self, active_task, cleanup_task):
            self._running_agents = {}
            self._running_agents_lock = asyncio.Lock()
            self._background_tasks = set()
            self._queue_manager = FakeLegacyQueueManager()
            self._active_task_registry = FakeRegistry(active_task, cleanup_task)

    async def _producer():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            raise

    async def _consumer():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            raise

    async def _background():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            raise

    async def _cleanup():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            raise

    async def _run():
        producer_task = asyncio.create_task(_producer())
        consumer_task = asyncio.create_task(_consumer())
        cleanup_task = asyncio.create_task(_cleanup())
        background_task = asyncio.create_task(_background())
        active_task = FakeActiveTask(producer_task, consumer_task)
        handler = FakeHandler(active_task, cleanup_task)
        handler._running_agents["task-a"] = producer_task
        handler._background_tasks.add(background_task)

        await mod._drain_handler_runtime(handler)

        assert handler._running_agents == {}
        assert handler._background_tasks == set()
        assert handler._active_task_registry._active_tasks == {}
        assert handler._active_task_registry._cleanup_tasks == set()
        assert sorted(handler._queue_manager.closed) == ["task-a", "task-b"]
        assert active_task._request_queue.shutdown_calls == [True]
        assert active_task._event_queue_agent.close_calls == [True]
        assert active_task._event_queue_subscribers.close_calls == [True]
        assert active_task._is_finished.is_set() is True
        assert producer_task.cancelled() is True
        assert consumer_task.cancelled() is True
        assert cleanup_task.cancelled() is True
        assert background_task.cancelled() is True

    asyncio.run(_run())


def test_install_safe_active_task_registry_cleanup_waits_for_finished_tasks():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class FakeActiveTask:
        def __init__(self, producer_task, consumer_task):
            self.task_id = "task-finished"
            self._producer_task = producer_task
            self._consumer_task = consumer_task
            self._request_queue = None
            self._event_queue_agent = None
            self._event_queue_subscribers = None
            self._is_finished = asyncio.Event()
            self._is_finished.set()

    class FakeRegistry:
        def __init__(self):
            self._cleanup_tasks = set()
            self.removed = []

        async def _remove_task(self, task_id):
            self.removed.append(task_id)

    class FakeHandler:
        def __init__(self, registry):
            self._active_task_registry = registry

    async def _short_producer():
        await asyncio.sleep(0.01)

    async def _short_consumer():
        await asyncio.sleep(0.01)

    async def _run():
        registry = FakeRegistry()
        handler = FakeHandler(registry)
        mod._install_safe_active_task_registry_cleanup(handler)

        producer_task = asyncio.create_task(_short_producer())
        consumer_task = asyncio.create_task(_short_consumer())
        active_task = FakeActiveTask(producer_task, consumer_task)

        registry._on_active_task_cleanup(active_task)
        cleanup_task = next(iter(registry._cleanup_tasks))
        await cleanup_task

        assert registry.removed == ["task-finished"]
        assert producer_task.done() is True
        assert consumer_task.done() is True
        assert registry._cleanup_tasks == set()
        assert getattr(registry, "_hermes_safe_cleanup_installed", False) is True

    asyncio.run(_run())


def test_push_notification_helpers():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    payload = mod._push_notification_config_to_dict(
        type(
            "Config",
            (),
            {
                "tenant": "t",
                "id": "c1",
                "task_id": "task-1",
                "url": "http://127.0.0.1:9999",
                "token": "tok",
                "authentication": type("Auth", (), {"scheme": "bearer", "credentials": "secret"})(),
            },
        )()
    )
    assert payload["id"] == "c1"
    assert payload["authentication"]["scheme"] == "bearer"


def test_push_notification_tool_payloads():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    built = mod._build_push_notification_config(
        {
            "tenant": "tenant-1",
            "task_id": "task-1",
            "id": "cfg-1",
            "url": "http://127.0.0.1:9999",
            "push_token": "push-1",
            "authentication": {"scheme": "bearer", "credentials": "abc"},
        }
    )
    assert getattr(built, "task_id", "") == "task-1"
    assert getattr(getattr(built, "authentication", None), "scheme", "") == "bearer"


def test_persistent_storage_backend_and_recovery():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "a2a.sqlite3"
        original_load_config = mod._load_config
        original_state = dict(mod._STATE)
        mod._STATE.clear()

        def fake_load_config():
            return {
                "runtime": {
                    "persistence_enabled": True,
                    "database_path": str(db_path),
                    "recover_incomplete_tasks_as_failed": True,
                },
                "server": {"host": "127.0.0.1", "port": 18802, "public_host": "127.0.0.1"},
            }

        mod._load_config = fake_load_config

        try:
            task_store, push_store = mod._run_sync_or_async(mod._ensure_persistent_backend_async)
            assert task_store is not None
            assert push_store is not None
            assert db_path.parent.exists()

            from a2a.server.context import ServerCallContext

            if mod._PROTOBUF_SDK:
                task = mod.Task(
                    id="recover-task-1",
                    context_id="recover-ctx-1",
                    status=mod.TaskStatus(state=mod.TaskState.TASK_STATE_WORKING),
                )
            else:
                task = mod.Task(
                    id="recover-task-1",
                    context_id="recover-ctx-1",
                    status=mod.TaskStatus(state=mod.TaskState.working),
                )

            context = ServerCallContext()
            mod._run_sync_or_async(lambda: task_store.save(task, context))
            with mod._STATE_LOCK:
                if "persistent_backend" in mod._STATE:
                    mod._STATE["persistent_backend"]["recovered"] = False
            recovered = mod.initialize_runtime_storage(recover=True)
            assert recovered == 1

            saved = mod._run_sync_or_async(lambda: task_store.get("recover-task-1", context))
            assert saved is not None
            state = mod._task_status_state(saved)
            assert mod._task_state_name(state) in {
                "failed",
                str(getattr(mod.TaskState, "TASK_STATE_FAILED", "")),
            }
        finally:
            mod._load_config = original_load_config
            mod._run_sync_or_async(mod._dispose_persistent_backend_async)
            mod._STATE.clear()
            mod._STATE.update(original_state)


def test_auth_config_validation_requires_token_when_enabled():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    original_load_config = mod._load_config
    original_get_token = mod._get_token

    def fake_load_config():
        return {
            "server": {
                "require_bearer_auth": True,
                "allow_anonymous_agent_card": True,
                "fail_start_without_token": True,
            }
        }

    mod._load_config = fake_load_config
    mod._get_token = lambda: ""
    try:
        try:
            mod._validate_auth_configuration()
        except RuntimeError as exc:
            assert "server token" in str(exc)
        else:
            raise AssertionError("expected _validate_auth_configuration to fail when token is missing")
    finally:
        mod._load_config = original_load_config
        mod._get_token = original_get_token


def test_agent_card_security_requirements_follow_auth_mode():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    original_load_config = mod._load_config

    def fake_load_config():
        return {
            "server": {
                "require_bearer_auth": False,
                "allow_anonymous_agent_card": True,
                "fail_start_without_token": True,
                "public_base_url": "http://127.0.0.1:18803",
            }
        }

    mod._load_config = fake_load_config
    try:
        card = mod._build_agent_card()
        extended_card = mod._build_extended_agent_card()
        assert len(card.security_schemes) == 0
        assert len(card.security_requirements) == 0
        assert len(extended_card.security_schemes) == 0
        assert len(extended_card.security_requirements) == 0
    finally:
        mod._load_config = original_load_config


def test_build_server_context_uses_authenticated_owner():
    sys.path.insert(0, "/root/.hermes/hermes-agent")
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("a2a_plugin", root / "__init__.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/a2a/jsonrpc",
            "headers": [(b"authorization", b"Bearer test-token")],
        }
    )
    mod._mark_request_authenticated(request)
    context = mod._build_server_context(request)

    assert context.user.is_authenticated is True
    assert context.user.user_name == "a2a-bearer"
    assert context.state["headers"]["authorization"] == "Bearer test-token"
