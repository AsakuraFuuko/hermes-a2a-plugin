"""Regression test for handler-level A2A stream sequencing."""

from __future__ import annotations

import json
import subprocess
import textwrap


def test_handler_stream_starts_with_task_and_finishes_with_text():
    probe = textwrap.dedent(
        """
        import asyncio
        import importlib.util
        import json
        import sys
        import time

        plugin_root = '/root/.hermes/plugins/a2a'
        if plugin_root not in sys.path:
            sys.path.insert(0, plugin_root)

        spec = importlib.util.spec_from_file_location(
            'a2a_plugin_server_for_probe',
            f'{plugin_root}/server.py',
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        from a2a.server.context import ServerCallContext
        from a2a.server.request_handlers.default_request_handler_v2 import DefaultRequestHandlerV2
        from a2a.server.tasks.inmemory_task_store import InMemoryTaskStore
        from a2a.types import Message, Part, Role, SendMessageRequest, TaskState

        class FakeSessionDB:
            def get_messages_as_conversation(self, session_id):
                return []

        def fake_run_sync(
            session_id,
            user_message,
            conversation_history,
            stream_delta_callback=None,
            tool_gen_callback=None,
            session_db=None,
        ):
            if stream_delta_callback:
                stream_delta_callback('handler')
                time.sleep(0.02)
                stream_delta_callback(' sequence ok')
            return 'handler sequence ok', [], 1

        async def main():
            module._get_session_db = lambda: FakeSessionDB()
            module._run_sync = fake_run_sync

            executor = module.HermesA2AAgentExecutor(timeout=5)
            handler = DefaultRequestHandlerV2(
                agent_executor=executor,
                task_store=InMemoryTaskStore(),
                agent_card=module._build_agent_card(18802, '127.0.0.1'),
                extended_agent_card=module._build_agent_card(18802, '127.0.0.1'),
            )
            request = SendMessageRequest(
                message=Message(
                    message_id='handler-seq-msg-1',
                    role=Role.ROLE_USER,
                    parts=[Part(text='请只回复：handler sequence ok')],
                )
            )

            events = []
            async for event in handler.on_message_send_stream(request, ServerCallContext()):
                entry = {'type': type(event).__name__}
                if hasattr(event, 'status'):
                    entry['state'] = TaskState.Name(event.status.state)
                    if getattr(event.status, 'message', None) and event.status.message.parts:
                        entry['status_text'] = event.status.message.parts[0].text
                if hasattr(event, 'artifact') and event.artifact.parts:
                    entry['artifact_text'] = event.artifact.parts[0].text
                if entry['type'] == 'Task':
                    if event.artifacts:
                        entry['task_artifact_text'] = event.artifacts[0].parts[0].text
                    if event.history:
                        entry['history_text'] = event.history[0].parts[0].text
                events.append(entry)

            executor.shutdown()
            print(json.dumps(events, ensure_ascii=False))

        asyncio.run(main())
        """
    )

    result = subprocess.run(
        ["./venv/bin/python", "-c", probe],
        cwd="/root/.hermes/hermes-agent",
        text=True,
        capture_output=True,
        check=True,
    )

    lines = [line for line in result.stdout.splitlines() if line.strip()]
    events = json.loads(lines[-1])

    assert events[0]["type"] == "Task"
    assert events[0]["state"] == "TASK_STATE_SUBMITTED"

    assert events[1]["type"] == "TaskStatusUpdateEvent"
    assert events[1]["state"] == "TASK_STATE_WORKING"

    artifact_events = [event for event in events if event["type"] == "TaskArtifactUpdateEvent"]
    assert artifact_events
    assert artifact_events[-1]["artifact_text"] == "handler sequence ok"

    status_events = [event for event in events if event["type"] == "TaskStatusUpdateEvent"]
    assert status_events[-1]["state"] == "TASK_STATE_COMPLETED"
    assert status_events[-1]["status_text"] == "handler sequence ok"

    final_task = events[-1]
    assert final_task["type"] == "Task"
    assert final_task["state"] == "TASK_STATE_COMPLETED"
    assert final_task["status_text"] == "handler sequence ok"
    assert final_task["task_artifact_text"] == "handler sequence ok"
    assert final_task["history_text"] == "handler sequence ok"
