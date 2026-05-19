# A2A Plugin

Hermes plugin that exposes an inbound A2A runtime and outbound A2A client tools
using the official `a2a-sdk`.

This rewrite intentionally drops the legacy implementation shape and keeps only
the current Hermes plugin surfaces:
- plugin tools
- `/a2a` session command
- `hermes a2a` CLI command
- `a2a_gateway` platform adapter
- inbound A2A runtime served through the official SDK server stack

## Features

- outbound calls via official `a2a-sdk` client transports
- inbound runtime via official `a2a-sdk` server routes
- Hermes `AIAgent` execution bridge for inbound A2A requests
- bearer-token protection for inbound JSON-RPC
- plugin-local peer management and runtime lifecycle commands
- runtime configuration that can reuse Hermes provider/model/toolset settings

## Files

- `runtime_server.py`: inbound runtime
- `tools/outbound.py`: outbound client tools
- `adapter.py`: `a2a_gateway` platform registration
- `cli.py`: slash and CLI command surface
- `storage/server.py`: managed runtime helpers
- `storage/peers.py`: peer persistence helpers
- `sdk_loader.py`: upstream `a2a-sdk` import isolation

## Configuration

Primary config path:

```text
~/.hermes/plugins/a2a/config.yaml
```

Example:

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

## Commands

CLI:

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

Session command:

```text
/a2a config
/a2a peers
/a2a add-peer demo http://127.0.0.1:18812
/a2a runtime-start
/a2a call demo hello
```

## Validation

Validated during development with:

- `python -m py_compile` on plugin modules
- `pytest tests/test_smoke.py -q`
- live agent card fetch against the rewritten runtime
- live `a2a-sdk` client call into the rewritten runtime with Hermes response
