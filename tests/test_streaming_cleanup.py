"""Tests for retiring duplicate streaming implementation."""

from pathlib import Path
import importlib.util


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
STREAMING_FILE = PLUGIN_ROOT / "streaming" / "sse_handler.py"
SERVER_FILE = PLUGIN_ROOT / "server.py"


def load_sse_handler_module():
    spec = importlib.util.spec_from_file_location("retired_sse_handler", STREAMING_FILE)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_sse_handler_is_retired_stub():
    module = load_sse_handler_module()

    assert module.RETIRED_STREAMING_IMPLEMENTATION is True
    assert "server.py" in module.RETIRED_REASON
    assert callable(module.get_retirement_notice)


def test_server_remains_canonical_streaming_implementation():
    content = SERVER_FILE.read_text()

    assert "TaskArtifactUpdateEvent" in content
    assert "TaskStatusUpdateEvent" in content
    assert "delta_queue" in content
    assert "streaming/sse_handler.py" not in content


def test_server_uses_lifespan_shutdown_instead_of_on_event():
    content = SERVER_FILE.read_text()

    assert "asynccontextmanager" in content
    assert "FastAPI(lifespan=lifespan)" in content
    assert '@fastapi_app.on_event("shutdown")' not in content
