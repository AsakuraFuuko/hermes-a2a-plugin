"""Tests for A2A context propagation."""

import json
from pathlib import Path
import sys
import types

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.tools import a2a_tools


def test_call_a2a_agent_auto_context_id_from_parent_session(monkeypatch):
    calls = []

    def fake_call(agent_address, task_query, token, session_id=None):
        calls.append(
            {
                "agent_address": agent_address,
                "task_query": task_query,
                "token": token,
                "session_id": session_id,
            }
        )
        return "remote reply"

    monkeypatch.setattr(a2a_tools, "_call_a2a_agent_sync", fake_call)

    raw = a2a_tools.call_a2a_agent_handler(
        {"agent_address": "http://127.0.0.1:18800", "task_query": "ping"},
        session_id="main-session-1",
    )
    data = json.loads(raw)

    assert data["success"] is True
    assert data["response"] == "remote reply"
    assert data["auto_session_id"] is True
    assert data["session_id"].startswith("hermes-a2a-")
    assert data["context_id"] == data["session_id"]
    assert data["parent_session_id"] == "main-session-1"
    assert data["transcript_ref"] == (
        f"a2a:http://127.0.0.1:18800:{data['session_id']}"
    )
    assert calls == [
        {
            "agent_address": "http://127.0.0.1:18800",
            "task_query": "ping",
            "token": "",
            "session_id": data["session_id"],
        }
    ]


def test_call_a2a_agent_keeps_explicit_session_id(monkeypatch):
    calls = []

    def fake_call(agent_address, task_query, token, session_id=None):
        calls.append(session_id)
        return "remote reply"

    monkeypatch.setattr(a2a_tools, "_call_a2a_agent_sync", fake_call)

    raw = a2a_tools.call_a2a_agent_handler(
        {
            "agent_address": "http://127.0.0.1:18800",
            "task_query": "ping",
            "session_id": "explicit-context",
        },
        session_id="main-session-1",
    )
    data = json.loads(raw)

    assert data["success"] is True
    assert data["session_id"] == "explicit-context"
    assert data["context_id"] == "explicit-context"
    assert data["auto_session_id"] is False
    assert calls == ["explicit-context"]


def test_call_a2a_agent_mirrors_transcript_to_child_session(monkeypatch):
    writes = []

    class FakeSessionDB:
        def ensure_session(self, session_id, source="unknown", **kwargs):
            writes.append(
                {
                    "op": "ensure_session",
                    "session_id": session_id,
                    "source": source,
                    "kwargs": kwargs,
                }
            )
            return session_id

        def append_message(self, session_id, role, content=None, **kwargs):
            writes.append(
                {
                    "op": "append_message",
                    "session_id": session_id,
                    "role": role,
                    "content": content,
                    "kwargs": kwargs,
                }
            )
            return len(writes)

        def get_session(self, session_id):
            return {"message_count": 2}

    def fake_call(agent_address, task_query, token, session_id=None):
        return "remote reply"

    monkeypatch.setattr(a2a_tools, "_call_a2a_agent_sync", fake_call)
    monkeypatch.setitem(
        sys.modules,
        "hermes_state",
        types.SimpleNamespace(SessionDB=FakeSessionDB),
    )

    raw = a2a_tools.call_a2a_agent_handler(
        {"agent_address": "http://127.0.0.1:18800", "task_query": "ping"},
        session_id="main-session-1",
    )
    data = json.loads(raw)
    local_session_id = f"a2a-outbound:{data['session_id']}"

    assert data["local_transcript_session_id"] == local_session_id
    assert data["local_transcript"] == {
        "persisted": True,
        "session_id": local_session_id,
        "message_count": 2,
        "parent_session_id": "main-session-1",
        "source": "a2a-outbound",
        "visible_in_default_session_list": False,
        "lookup_hint": (
            "This is a child session, so default `hermes sessions list` hides it. "
            "Use SessionDB/get_session, session_search, or include_children=True to inspect it."
        ),
        "latest_exchange": {
            "user": "ping",
            "assistant": "remote reply",
        },
    }
    assert writes == [
        {
            "op": "ensure_session",
            "session_id": local_session_id,
            "source": "a2a-outbound",
            "kwargs": {"parent_session_id": "main-session-1"},
        },
        {
            "op": "append_message",
            "session_id": local_session_id,
            "role": "user",
            "content": "ping",
            "kwargs": {"tool_name": "a2a:http://127.0.0.1:18800"},
        },
        {
            "op": "append_message",
            "session_id": local_session_id,
            "role": "assistant",
            "content": "remote reply",
            "kwargs": {"tool_name": "a2a:http://127.0.0.1:18800"},
        },
    ]


def test_call_a2a_agent_reports_when_no_local_mirror_without_parent(monkeypatch):
    def fake_call(agent_address, task_query, token, session_id=None):
        return "remote reply"

    monkeypatch.setattr(a2a_tools, "_call_a2a_agent_sync", fake_call)

    raw = a2a_tools.call_a2a_agent_handler(
        {"agent_address": "http://127.0.0.1:18800", "task_query": "ping"}
    )
    data = json.loads(raw)

    assert data["success"] is True
    assert data["local_transcript_session_id"] is None
    assert data["local_transcript"] == {
        "persisted": False,
        "session_id": None,
        "message_count": 0,
        "visible_in_default_session_list": False,
        "note": "No local mirror was written because parent_session_id or context_id was missing.",
    }


def test_call_a2a_agent_reports_empty_remote_reply_as_error(monkeypatch):
    def fake_call(agent_address, task_query, token, session_id=None):
        raise a2a_tools.A2AAgentError(
            "Remote agent returned no text content (state=completed, task_id=t-1)."
        )

    monkeypatch.setattr(a2a_tools, "_call_a2a_agent_sync", fake_call)

    raw = a2a_tools.call_a2a_agent_handler(
        {"agent_address": "http://127.0.0.1:18800", "task_query": "ping"}
    )
    data = json.loads(raw)

    assert data == {
        "error": (
            "Remote agent error: Remote agent returned no text content "
            "(state=completed, task_id=t-1)."
        ),
        "success": False,
    }
