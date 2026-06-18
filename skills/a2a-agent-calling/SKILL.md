# A2A Agent Calling

Use this skill when you need to call another A2A agent through the `hermes_a2a`
plugin.

## Targeting

Prefer `peer_name` when the peer is configured in `plugins/hermes_a2a/config.yaml`.
Use `agent_address` only when calling a raw endpoint directly.

Auth resolution is peer-scoped:

- explicit `token` wins
- otherwise the plugin resolves auth from `peer_name`
- otherwise it tries to match the configured peer by `agent_address`
- there is no global outbound default token fallback

If you call a raw `agent_address` that does not match a configured peer, pass
`token` explicitly.

## Tool Index

### Discovery and inspection

- `discover_agent_card`
  fetch the public agent card from `agent_address`
- `get_extended_agent_card`
  fetch the protected extended card; supports `peer_name`, `token`,
  `verify_signature`, and `signature_secret`

### Task creation and execution

- `call_a2a_agent`
  send one request and wait for the remote task to finish; best for short tasks
- `call_a2a_agent_stream`
  send one request, collect stream events, and still wait for terminal state;
  supports `timeout`
- `send_a2a_message`
  send once and return early with `task_id` and `context_id`; best for long tasks

### Task lifecycle

- `get_task_status`
  fetch the latest state of a remote task
- `list_tasks`
  inspect visible tasks with filters such as `context_id`, `status`,
  `page_size`, `page_token`, `history_length`, `status_timestamp_after`,
  `include_artifacts`
- `subscribe_to_task`
  stream live updates for one task
- `cancel_task`
  cancel a remote task

### Push notification configs

- `create_task_push_notification_config`
- `get_task_push_notification_config`
- `list_task_push_notification_configs`
- `delete_task_push_notification_config`

Use these only when the remote agent supports push notifications and you need a
callback-driven flow.

## Common Arguments

- `peer_name`
  preferred logical target, for example `cocoa`, `rize`, `chiya`, `syaro`
- `agent_address`
  raw endpoint such as `http://127.0.0.1:18803`
- `task_query`
  text prompt for the remote agent
- `task_id`
  existing remote task identifier
- `context_id`
  conversation context to continue
- `token`
  bearer token when peer config cannot resolve auth
- `file_paths`
  local files converted into A2A parts automatically
- `parts`
  structured parts using `text`, `raw`, `url`, `data`, `filename`,
  `media_type`, `metadata`

## How To Choose The Right Tool

### Short, synchronous task

Use `call_a2a_agent`.

Examples:

- quick confirmation
- short summary
- one small follow-up question

Important:

- this waits until the remote task reaches terminal state
- it is not suitable for long searches, deep research, or report writing
- it is bounded by the plugin runtime client timeout

### Short task, but you want events

Use `call_a2a_agent_stream`.

Use this when you want streamed intermediate events and a final response in one
call. It still blocks until the task completes or the timeout expires.

### Long-running task

Use `send_a2a_message`, then keep the returned `task_id`.

Recommended flow:

1. `send_a2a_message`
2. keep `task_id`
3. `subscribe_to_task` for live progress if useful
4. fall back to `get_task_status` if the stream times out
5. use `list_tasks` if you need broader task inspection

Examples:

- web search
- multi-step analysis
- long report generation
- anything likely to run past the synchronous timeout window

### Remote debugging or diagnosis

Start with:

1. `discover_agent_card`
2. `get_extended_agent_card` if auth or signatures matter
3. `list_tasks` or `get_task_status` for task-side inspection

## Practical Patterns

### One-shot call by peer name

- `peer_name`: `syaro`
- `task_query`: `Summarize this text`

### Long task by peer name

1. call `send_a2a_message` with `peer_name`
2. capture `task_id`
3. use `subscribe_to_task`
4. if needed, fall back to `get_task_status`

### File-based task

Use `file_paths` with:

- `send_a2a_message`
- `call_a2a_agent`
- `call_a2a_agent_stream`

### Structured multi-part task

Use `parts` with:

- `call_a2a_agent`
- `call_a2a_agent_stream`
- `send_a2a_message`

### Signed extended card verification

Use `get_extended_agent_card` with:

- `verify_signature=true`
- `signature_secret=<secret>`

## Failure Hints

- `401 Missing bearer token`
  no bearer token was sent to a protected endpoint
- `403 Invalid bearer token`
  bearer token was sent but did not match the remote expectation
- `agent_address (or peer_name) is required`
  neither target form was provided
- `Task not found`
  the task belongs to another gateway instance, another peer, or an older process
- `Push notifications are not supported by the agent`
  the remote card does not advertise `pushNotifications=true`
- `extended agent card signature verification failed`
  the supplied `signature_secret` did not validate the remote signature
- `subscribe_to_task timed out`
  the task may still complete; confirm with `get_task_status`

## Team Guidance

For Rabbit House style collaboration:

- use `call_a2a_agent` only for short requests
- use `send_a2a_message` plus task follow-up for search, analysis, and report work
- prefer `peer_name` over raw `agent_address` when peers are already configured
