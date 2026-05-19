# A2A Plugin

基于官方 `a2a-sdk` 与当前 Hermes 插件机制重写的 A2A 插件。

当前实现只保留新的能力面，不兼容旧插件的历史模块划分和命令集合。插件同时提供：
- Hermes tools: `call_a2a_agent`, `discover_agent_card`, `get_task_status`, `list_tasks`
- Hermes tools: `call_a2a_agent`, `discover_agent_card`, `get_task_status`, `cancel_task`, `list_tasks`
- Hermes slash/CLI: `/a2a ...` 与 `hermes a2a ...`
- Hermes platform: `a2a_gateway`
- 入站 A2A runtime：按官方 SDK server 路径暴露 `/.well-known/agent-card.json` 和 `/a2a/jsonrpc`

## 当前能力

- outbound 调用走官方 `a2a-sdk` client
- inbound server 走官方 `a2a-sdk` server
- inbound 请求会真实桥接到 Hermes `AIAgent`
- 支持 bearer token 保护入站 JSON-RPC
- runtime 侧复用 Hermes 主配置的 provider/model/toolsets/fallback
- 插件内可管理 peers 和 runtime 生命周期

## 配置

配置文件路径：

```text
~/.hermes/plugins/a2a/config.yaml
```

示例见 [config.example.yaml](/root/.hermes/plugins/a2a/config.example.yaml)。

关键项：

```yaml
enabled: true

peers:
  - name: example
    url: http://127.0.0.1:18812
    token_env: A2A_DEFAULT_TOKEN

server:
  enabled: true
  host: 0.0.0.0
  port: 18802
  token_env: HERMES_A2A_TOKEN
  public_host: 127.0.0.1
  public_base_url: ""

runtime:
  provider: ""
  model: ""
  api_key_env: ""
  base_url: ""
  api_mode: ""
  session_id_prefix: a2a-inbound
  use_main_toolsets: true
  platform_tool_key: api_server
  enabled_toolsets: []
  disabled_toolsets: []
  skip_memory: false
  skip_context_files: false
  max_iterations: 90
```

## 命令

```bash
hermes a2a config
hermes a2a peers
hermes a2a add-peer <name> <url> [--token-env TOKEN_ENV] [--capability CAP]
hermes a2a remove-peer <name>
hermes a2a runtime-status
hermes a2a runtime-start
hermes a2a runtime-stop
hermes a2a runtime-restart
hermes a2a discover <peer_name>
hermes a2a call <peer_name> "<prompt>"
hermes a2a status <peer_name> <task_id>
hermes a2a cancel <peer_name> <task_id>
hermes a2a tasks <peer_name>
```

会话内同样可用：

```text
/a2a config
/a2a peers
/a2a add-peer demo http://127.0.0.1:18812
/a2a runtime-start
/a2a call demo hello
```

## 验证

当前已完成的验证：

- `python -m py_compile` 通过
- `pytest tests/test_smoke.py -q` 通过
- 真实启动临时 runtime 于 `127.0.0.1:18812`
- 真实获取 agent card 成功
- 真实通过官方 `a2a-sdk` client 调用新 runtime，返回 Hermes `AIAgent` 响应成功
