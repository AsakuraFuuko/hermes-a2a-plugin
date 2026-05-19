from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path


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
    assert len(ctx.tools) == 6
    assert len(ctx.commands) == 1
    assert len(ctx.skills) == 1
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
