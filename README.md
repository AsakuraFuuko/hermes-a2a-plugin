# A2A Plugin v2.3.0

**Interoperability with External A2A Agents**

Hermes Agent 插件，支持与外部 A2A (Agent-to-Agent) 协议兼容的 Agent 进行双向通信。

---

## 🚀 快速开始

### 安装

```bash
git clone https://github.com/AsakuraFuuko/hermes-a2a-plugin ~/.hermes/plugins/a2a
hermes plugins enable a2a

# 重启 Gateway 后，A2A platform adapter 会确保入站 A2A Server 已启动
hermes gateway restart
```

### 可选：启用终端 CLI 子命令

默认情况下，插件可通过会话 slash 命令 `/a2a ...` 使用。若当前 Hermes
版本尚未支持通用插件 CLI 注册，`hermes a2a ...` 需要给 Hermes core 应用
可选补丁：

```bash
cd ~/.hermes/hermes-agent
git apply ~/.hermes/plugins/a2a/patches/hermes-general-plugin-cli.patch
scripts/run_tests.sh tests/hermes_cli/test_plugin_cli_registration.py tests/test_hermes_logging.py
```

### 配置

编辑 `~/.hermes/plugins/a2a/config.yaml`：

```yaml
peers:
  - name: example-agent
    url: http://127.0.0.1:18800
    token_env: A2A_DEFAULT_TOKEN
    capabilities: [memory-core, multi-agent-routing]

server:
  enabled: true
  port: 18802
  host: 0.0.0.0
  token_env: HERMES_A2A_TOKEN
```

### 环境变量

```bash
# ~/.hermes/.env
A2A_DEFAULT_TOKEN=your-example-agent-token
HERMES_A2A_TOKEN=your-hermes-token
```

`HERMES_A2A_TOKEN` 用于保护入站 A2A Server。只要 `server.host` 不是
`127.0.0.1`，就应该设置这个 token。插件在 Hermes gateway 启动并装载
`a2a_gateway` platform 时，会通过 platform adapter 的 `connect()` 路径确保
入站 server 已运行；非 gateway 场景可用 `/a2a server start` 或
`hermes a2a server start` 手动启动。

---

## 🛠️ 功能

### 1. 调用外部 A2A Agent

```python
# 使用 peer_name (推荐)
call_a2a_agent(
    peer_name='example-agent',
    task_query='请帮我解释什么是 Python 装饰器'
)

# 或直接指定 URL
call_a2a_agent(
    agent_address='http://127.0.0.1:18800',
    task_query='ping',
    token='your-bearer-token'
)
```

### 2. 查询 Agent 能力

```python
discover_agent_card(
    agent_address='http://127.0.0.1:18800'
)
```

### 3. CLI 命令

```bash
# 终端 CLI（推荐）
hermes a2a config
hermes a2a peers
hermes a2a add-peer <name> <url> [token_env]
hermes a2a remove-peer <name>
hermes a2a server start
hermes a2a server stop
hermes a2a server restart
hermes a2a server status

# 会话 slash 命令（兼容入口）
# 查看配置
/a2a config

# 列出 Peers
/a2a list-peers

# 添加 Peer
/a2a add-peer <name> <url> [token_env]

# 移除 Peer
/a2a remove-peer <name>

# Server 管理
/a2a server start
/a2a server stop
/a2a server restart
/a2a server status
```

---

## 🏗️ 架构

### 目录结构

```
~/.hermes/plugins/a2a/
├── __init__.py              # 插件入口
├── server.py                # A2A Server 主脚本
│
├── core/                    # 核心模块
│   ├── __init__.py
│   ├── types.py             # 类型定义 (20+)
│   ├── utils.py             # 通用工具函数
│   └── config.py            # 配置验证 + 加载
│
├── storage/                 # 持久化存储
│   ├── __init__.py
│   ├── peers.py             # Peer 配置管理
│   └── server.py            # Server 生命周期管理
│
├── routing/                 # 智能路由 (pattern/skill/tag 匹配)
├── resilience/              # 弹性功能 (熔断器/健康检查/任务恢复)
│   ├── __init__.py
│   ├── circuit_breaker.py   # 四态生物启发式熔断器
│   ├── health_check.py      # Peer 健康检查
│   └── task_recovery.py     # 任务恢复
├── observability/           # 可观测性 (审计日志/metrics)
│   ├── __init__.py
│   └── audit_log.py         # JSONL 审计日志
│
├── tools/                   # Hermes 工具
│   └── a2a_tools.py         # call_a2a_agent + discover_agent_card
│
└── tests/                   # 测试套件
    └── __init__.py
```

### 模块职责

| 模块 | 职责 | 关键函数 |
|------|------|----------|
| **core/types** | 类型定义 | `PeerConfig`, `ServerConfig`, `A2APluginConfig` |
| **core/utils** | 通用工具 | `get_logger()`, `load_yaml_file()`, `check_port_in_use()` |
| **core/config** | 配置管理 | `load_config()`, `save_config()`, `ConfigValidator` |
| **storage/peers** | Peer 配置 | `get_peer_by_name()`, `add_peer()`, `remove_peer()` |
| **storage/server** | Server 管理 | `start_managed_server()`, `_server_start/stop/status()` |
| **tools/a2a_tools** | Hermes 工具 | `call_a2a_agent()`, `discover_agent_card()` |

---

## 📖 使用示例

### 示例 1: 调用示例 Agent (ExampleAgent)

```python
result = call_a2a_agent(
    peer_name='example-agent',
    task_query='帮我查询最近的记忆'
)
# 返回 JSON: {"success": true, "response": "..."}
```

### 示例 2: 调用 Hermes 自身

```python
result = call_a2a_agent(
    peer_name='hermes',
    task_query='你好，请回复 ping'
)
# 返回 JSON: {"success": true, "response": "pong！✨"}
```

### 示例 3: 多 Peer 路由

```python
# 根据 peer_name 自动选择目标
call_a2a_agent(peer_name='example-agent', task_query='...')  # → 18800
```

---

## 🔧 配置选项

### 完整配置示例

```yaml
# ~/.hermes/plugins/a2a/config.yaml

# Peer 配置
peers:
  - name: example-agent
    url: http://127.0.0.1:18800
    token_env: A2A_DEFAULT_TOKEN
    capabilities: [memory-core, multi-agent-routing]

# Server 配置
server:
  enabled: true           # 是否允许启动 Server
  port: 18802
  host: 0.0.0.0
  token_env: HERMES_A2A_TOKEN
  timeout: 120

# 弹性配置 (熔断器/健康检查/重试)
resilience:
  circuit_breaker:
    enabled: true
    failure_threshold: 5
    soft_threshold: 3
    reset_timeout_ms: 60000
    desensitized_capacity: 0.5
    recovery_rate_constant: 0.1

  health_check:
    enabled: true
    interval_ms: 30000
    timeout_ms: 5000

  retry:
    enabled: true
    max_retries: 3
    base_delay_ms: 1000
    max_delay_ms: 10000

# 路由配置 (pattern/skill/tag 匹配)
routing:
  default_peer: example-agent
  rules:
    - name: 示例任务
      match:
        pattern: "(状态 | 报告 | 分析 | 查询)"
      target:
        peer: example-agent
      priority: 10

# 可观测性配置 (审计日志/metrics)
observability:
  audit_log:
    enabled: false
    path: ~/.hermes/logs/a2a-audit.jsonl
    max_size_mb: 10
  metrics:
    enabled: false
    path: /metrics
```

---

## 🧪 测试

### 运行测试套件

```bash
cd ~/.hermes/plugins/a2a
./run_tests.sh
```

默认测试不会调用本机正在运行的 A2A peer。需要真实链路测试时再运行：

```bash
./run_tests.sh --e2e
./run_tests.sh --protocol
```

### 快速验证

```bash
cd ~/.hermes/plugins/a2a
PYTHONPATH="$(dirname "$PWD")" python3 << 'EOF'
import a2a

# 测试插件加载
config = a2a.get_config()
print(f"✅ 配置加载成功 - Peers: {len(config.peers)}")

# 测试命令渲染和 server 状态查询，不会调用外部 peer
print(a2a._a2a_slash_command("config").splitlines()[0])
print(a2a._a2a_slash_command("server status").splitlines()[0])
EOF
```

---

## 📊 版本历史

### v2.3.0 (2026-04-17) — Phase 2 迁移

**变更**:
- ✅ 模块化架构重构 (core/storage/tools)
- ✅ 类型安全配置系统
- ✅ 统一日志系统
- ✅ 代码优化 (-8% 行数)

**修复**:
- ✅ 导入路径问题 (5 处)
- ✅ CLI 命令兼容性

### v2.2.0 (2026-04-16) — 配置系统升级

**新增**:
- ✅ 类型安全配置 (dataclasses)
- ✅ JSON Schema 验证
- ✅ 配置缓存

### v2.1.0 (2026-04-15) — 多 Peer 管理

**新增**:
- ✅ peer_name 参数支持
- ✅ 默认 Peer 配置
- ✅ Token 环境变量管理

### v2.0.0 (2026-04-15) — A2A Server 集成

**新增**:
- ✅ A2A Server 内置 (端口 18802)
- ✅ 双向 A2A 通信
- ✅ CLI Server 管理命令

---

## 🔗 相关文档

- **Server 配置**: `SERVER_CONFIG.md`
- **快速参考**: `QUICK_REFERENCE.md`
- **测试说明**: `TESTING.md`
- **Skill**: `skills/a2a-agent-calling/SKILL.md`
- **A2A 协议**: https://github.com/google/A2A
- **A2A Python SDK**: https://pypi.org/project/a2a-sdk/

---

## 🎯 Roadmap

### Phase 3 (当前状态)

- [x] Circuit Breaker
- [x] Health Check
- [x] Task Recovery
- [x] Observability / audit log
- [x] Native A2A v1 runtime on `a2a-sdk 1.0.3`
- [x] Built-in v0.3 compatibility on the same server endpoint
- [ ] Routing 模块深化
- [ ] Metrics 仪表盘

### Phase 4 (计划)

- [ ] 负载均衡
- [ ] 故障转移
- [ ] 分布式追踪
- [ ] Metrics 仪表盘

---

## 📝 故障排查

### 问题 1: Peer 未找到

```
Error: Peer 'xxx' not found
```

**解决**:
```bash
# 查看配置的 Peers
hermes a2a peers

# 添加 Peer
hermes a2a add-peer <name> <url> [token_env]
```

### 问题 2: Server 未启动

```
❌ Hermes A2A Server (port 18802): not reachable
```

**解决**:
```bash
# 手动启动
hermes a2a server start

# 检查状态
hermes a2a server status
```

### 问题 3: Token 未设置

```
Token: A2A_DEFAULT_TOKEN = (not set)
```

**解决**:
```bash
# 编辑 ~/.hermes/.env
echo "A2A_DEFAULT_TOKEN=your-token" >> ~/.hermes/.env

# 重启 Gateway
hermes gateway restart
```

---

## 📄 许可证

MIT License

---

**维护者**: A2A Plugin contributors
**最后更新**: 2026-04-17
