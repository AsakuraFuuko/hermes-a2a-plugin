"""Tests for A2A shutdown and logging helpers."""

from pathlib import Path
import sys
import types

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.core.shutdown_utils import close_loaded_http_client


def _load_server_helpers():
    source = (Path(__file__).resolve().parents[1] / "server.py").read_text()
    start = source.index("class _ExpectedA2ALogNoiseFilter")
    end = source.index("\n\n\ndef _uses_proto_a2a_types")
    namespace: dict[str, object] = {"logging": __import__("logging")}
    exec(source[start:end], namespace)
    return namespace["_ExpectedA2ALogNoiseFilter"]


class _FakeClient:
    def __init__(self, closed: bool = False):
        self.is_closed = closed
        self.close_calls = 0

    def close(self):
        self.close_calls += 1
        self.is_closed = True


def test_close_loaded_http_client_skips_when_tool_module_not_loaded():
    assert close_loaded_http_client({}) is False


def test_close_loaded_http_client_closes_loaded_module_client():
    client = _FakeClient()
    module = types.SimpleNamespace(_get_http_client=lambda: client)

    assert close_loaded_http_client({"a2a.tools.a2a_tools": module}) is True
    assert client.close_calls == 1
    assert client.is_closed is True


def test_close_loaded_http_client_skips_already_closed_client():
    client = _FakeClient(closed=True)
    module = types.SimpleNamespace(_get_http_client=lambda: client)

    assert close_loaded_http_client({"a2a.tools.a2a_tools": module}) is False
    assert client.close_calls == 0


def test_expected_log_noise_filter_suppresses_known_sdk_tracebacks():
    noise_filter = _load_server_helpers()()
    record = __import__("logging").LogRecord(
        name="a2a.compat.v0_3.jsonrpc_adapter",
        level=40,
        pathname=__file__,
        lineno=1,
        msg="Unhandled exception in v0.3 JSONRPCAdapter",
        args=(),
        exc_info=None,
    )
    record.exc_text = "Task cannot be canceled"

    assert noise_filter.filter(record) is False


def test_expected_log_noise_filter_keeps_unrelated_errors():
    noise_filter = _load_server_helpers()()
    record = __import__("logging").LogRecord(
        name="a2a.compat.v0_3.jsonrpc_adapter",
        level=40,
        pathname=__file__,
        lineno=1,
        msg="Unhandled exception in v0.3 JSONRPCAdapter",
        args=(),
        exc_info=None,
    )
    record.exc_text = "database is corrupted"

    assert noise_filter.filter(record) is True
