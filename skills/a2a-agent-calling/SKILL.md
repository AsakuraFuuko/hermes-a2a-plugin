# A2A Agent Calling

Use `discover_agent_card` to inspect a remote A2A agent first.
Use `get_extended_agent_card` when you need the protected extended card, especially with signature verification.
Use `call_a2a_agent` for the fastest path when you only want the final result.
Use `get_task_status`, `cancel_task`, `list_tasks`, and `subscribe_to_task` when the remote task may run longer or when you need task-level visibility.
Use `create_task_push_notification_config`, `get_task_push_notification_config`, `list_task_push_notification_configs`, and `delete_task_push_notification_config` to manage task push notification configs.

Examples:
- `agent_address`: `http://127.0.0.1:18800`
- `task_query`: `Summarize this text`

If a peer name is configured, `peer_name` can be used instead of `agent_address`.
`list_tasks` uses remote task filters such as `context_id`, `status`, and pagination fields.
Push notification configs use `task_id`, `id`, `url`, `push_token`, and optional `authentication`.
Protected remote endpoints usually need a `token` argument that matches the remote `HERMES_A2A_TOKEN`.
Sending tools now also accept:

- `file_paths`:
  local file paths that are converted into A2A parts
- `parts`:
  structured parts using `text`, `raw`, `url`, `data`, `filename`, `media_type`, `metadata`
- `verify_signature` + `signature_secret`:
  strict verification for `get_extended_agent_card`

Recommended patterns:

- One-shot call:
  `call_a2a_agent`
- File-based task creation:
  `send_a2a_message` with `file_paths`
- Structured multi-part call:
  `call_a2a_agent` or `call_a2a_agent_stream` with `parts`
- Long task:
  trigger once, keep `task_id`, then use `subscribe_to_task`; if the stream times out, fall back to `get_task_status`
- Debugging:
  `discover_agent_card` or `get_extended_agent_card` first, then `list_tasks` or `get_task_status`
- Push callback flow:
  create the push config before waiting on the task output

Common failures:

- `401` or `403`:
  missing or wrong bearer token
- `Task not found`:
  task id belongs to another gateway instance or older process
- `Push notifications are not supported by the agent`:
  remote card does not advertise `pushNotifications=true`
- signature verification failure:
  the remote extended card was fetched, but the supplied `signature_secret` did not validate the signature
- subscribe timeout with only `Working...`:
  the task may still finish; confirm via `get_task_status`
