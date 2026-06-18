# hermes_a2a

Hermes A2A platform plugin built on the official A2A Python SDK.

## Auth and endpoint model

The plugin exposes three protocol surfaces with different access expectations:

- public agent card: `GET /.well-known/agent-card.json`
- protected JSON-RPC: `POST /a2a/jsonrpc`
- protected REST/extended card: `GET /extendedAgentCard` and the A2A REST task endpoints

Default behavior:

- public agent card is anonymous
- JSON-RPC and REST task endpoints require `Authorization: Bearer $HERMES_A2A_TOKEN`
- `/extendedAgentCard` also requires bearer auth and includes explicit `securityRequirements`

Relevant config flags in `plugins/hermes_a2a/config.yaml`:

- `server.require_bearer_auth`: default `true`
- `server.allow_anonymous_agent_card`: default `true`
- `server.fail_start_without_token`: default `true`
- `server.token_env`: default `HERMES_A2A_TOKEN`
- `peers[].token_env`: per-peer outbound bearer token source, for example `XIAOXIA_A2A_TOKEN`

If `require_bearer_auth=true` and `fail_start_without_token=true`, startup fails when the token env is missing.

## Live checks

Both local gateways should be running first:

- default gateway: `http://127.0.0.1:18802`
- xiaoai gateway: `http://127.0.0.1:18803`

Check that both agent cards advertise push notifications:

```bash
curl --noproxy '*' -sf http://127.0.0.1:18802/.well-known/agent-card.json | jq -r '.capabilities.pushNotifications'
curl --noproxy '*' -sf http://127.0.0.1:18803/.well-known/agent-card.json | jq -r '.capabilities.pushNotifications'
```

Check the protected surfaces:

```bash
curl --noproxy '*' -s -o /dev/null -w '%{http_code}\n' \
  -X POST http://127.0.0.1:18803/a2a/jsonrpc \
  -H 'content-type: application/json' \
  --data '{"jsonrpc":"2.0","id":"1","method":"GetTask","params":{"id":"missing"}}'

curl --noproxy '*' -s -o /dev/null -w '%{http_code}\n' \
  http://127.0.0.1:18803/extendedAgentCard

curl --noproxy '*' -sf \
  -H "Authorization: Bearer $HERMES_A2A_TOKEN" \
  http://127.0.0.1:18803/extendedAgentCard | jq .
```

Run the opt-in live regression tests:

```bash
HERMES_A2A_LIVE_TESTS=1 /root/.hermes/hermes-agent/venv/bin/pytest -q tests/test_live.py
```

The live suite covers:

- agent card reachability and `pushNotifications=true`
- `extendedAgentCard=true` and protected extended card access
- strict extended-card signature verification when enabled
- real task creation and task tools
- richer part sending through `task_query`, `file_paths`, and structured `parts`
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

## Recommended usage

Outbound auth resolution is peer-scoped:

- explicit tool arg `token` wins
- otherwise the plugin resolves the target peer from `peer_name` or matching `agent_address`
- then reads only that peer's `token_env`
- there is no global outbound default token fallback
- if you call a raw `agent_address` that does not match any configured peer, pass `token` explicitly

- Quick one-shot remote call:
  use `call_a2a_agent`
- File-based call:
  use `file_paths` with `send_a2a_message`, `call_a2a_agent`, or `call_a2a_agent_stream`
- Structured part call:
  use `parts` with `text`, `raw`, `url`, `data`, `filename`, `media_type`, `metadata`
- Long-running or debuggable remote task:
  create/send once, keep the returned `task_id`, then use `get_task_status`, `list_tasks`, `subscribe_to_task`
- Push-based completion tracking:
  create a push config first, then trigger or subscribe to the task
- Signed protected card fetch:
  use `get_extended_agent_card` with `verify_signature=true` and `signature_secret`

Typical long-task flow:

1. trigger a task and capture `task_id`
2. use `subscribe_to_task` for live events
3. if the stream times out, fall back to `get_task_status`
4. if needed, inspect all visible tasks with `list_tasks`

## Failure hints

- `401 Missing bearer token`: the endpoint is protected and no bearer header or tool `token` was sent
- `403 Invalid bearer token`: bearer was sent but does not match `HERMES_A2A_TOKEN`
- `extended agent card signature verification failed`: verification was enabled and the returned protected card signature did not match the provided secret
- startup failure about server token: `require_bearer_auth=true` and `fail_start_without_token=true`, but the token env is missing
- `Push notifications are not supported by the agent`: the remote card does not expose `pushNotifications=true`, or the server was started without push notification support wired into the request handler.
- `Task not found`: the task id usually came from an older gateway process or a different target gateway.
- `subscribe_to_task` timed out: the task may still complete; verify with `get_task_status`
- callback not received: verify the callback URL is reachable from the target gateway process and that `subscribe_to_task` or another task-producing flow actually emitted task events after the config was created.
- callback returned non-2xx: notification delivery can fail while the task itself still reaches `TASK_STATE_COMPLETED`; verify with `get_task_status` if the streaming side times out or only shows `Working...`.
- callback connection failed: a refused or unreachable callback endpoint can still leave the task in `TASK_STATE_COMPLETED`; use `get_task_status` to confirm the terminal state when delivery-side failures are expected.
