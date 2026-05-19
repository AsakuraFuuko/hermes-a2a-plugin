# hermes_a2a

Hermes A2A platform plugin built on the official A2A Python SDK.

## Live checks

Both local gateways should be running first:

- default gateway: `http://127.0.0.1:18802`
- xiaoai gateway: `http://127.0.0.1:18803`

Check that both agent cards advertise push notifications:

```bash
curl --noproxy '*' -sf http://127.0.0.1:18802/.well-known/agent-card.json | jq -r '.capabilities.pushNotifications'
curl --noproxy '*' -sf http://127.0.0.1:18803/.well-known/agent-card.json | jq -r '.capabilities.pushNotifications'
```

Run the opt-in live regression tests:

```bash
HERMES_A2A_LIVE_TESTS=1 /root/.hermes/hermes-agent/venv/bin/pytest -q tests/test_live.py
```

The live suite covers:

- agent card reachability and `pushNotifications=true`
- real task creation and task tools
- `cancel_task` against a temporary slow A2A server
- `subscribe_to_task` event streaming
- `call_a2a_agent` end-to-end response polling
- real push notification callback delivery to a local HTTP endpoint
- callback `5xx` failure tolerance: task completion should still be observable via task APIs even if notification delivery fails
- callback unreachable tolerance: task completion should still be observable via task APIs even if delivery cannot connect

The plugin now defaults to persistent task and push-config storage under:

- `/root/.hermes/plugins/hermes_a2a/data/a2a.sqlite3`

On gateway restart, any persisted task that was still non-terminal is recovered as `TASK_STATE_FAILED` instead of disappearing.

Optional endpoint overrides:

- `HERMES_A2A_DEFAULT_ADDR`
- `HERMES_A2A_REMOTE_ADDR`

## Failure hints

- `Push notifications are not supported by the agent`: the remote card does not expose `pushNotifications=true`, or the server was started without push notification support wired into the request handler.
- `Task not found`: the task id usually came from an older gateway process or a different target gateway.
- callback not received: verify the callback URL is reachable from the target gateway process and that `subscribe_to_task` or another task-producing flow actually emitted task events after the config was created.
- callback returned non-2xx: notification delivery can fail while the task itself still reaches `TASK_STATE_COMPLETED`; verify with `get_task_status` if the streaming side times out or only shows `Working...`.
- callback connection failed: a refused or unreachable callback endpoint can still leave the task in `TASK_STATE_COMPLETED`; use `get_task_status` to confirm the terminal state when delivery-side failures are expected.
