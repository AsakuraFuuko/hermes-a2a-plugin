# A2A Agent Calling

Use `discover_agent_card` to inspect a remote A2A agent.
Use `call_a2a_agent` to send a task query to a remote agent.
Use `get_task_status`, `cancel_task`, `list_tasks`, and `subscribe_to_task` to manage remote tasks.
Use `create_task_push_notification_config`, `get_task_push_notification_config`, `list_task_push_notification_configs`, and `delete_task_push_notification_config` to manage task push notification configs.

Examples:
- `agent_address`: `http://127.0.0.1:18800`
- `task_query`: `Summarize this text`

If a peer name is configured, `peer_name` can be used instead of `agent_address`.
`list_tasks` uses remote task filters such as `context_id`, `status`, and pagination fields.
Push notification configs use `task_id`, `id`, `url`, `push_token`, and optional `authentication`.
