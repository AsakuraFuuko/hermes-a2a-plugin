# A2A 审计日志快速参考

## 🚀 快速启用

```bash
# 设置环境变量
export A2A_AUDIT_LOG_ENABLED=true
export A2A_AUDIT_LOG_PATH=~/.hermes/logs/a2a-audit.jsonl
export A2A_AUDIT_LOG_LEVEL=info

# 重启 Gateway
hermes gateway restart
```

## 📊 事件类型

| 类别 | 事件 |
|------|------|
| **请求** | `request.received`, `request.completed`, `request.failed`, `request.timeout` |
| **Peer** | `peer.call.initiated`, `peer.call.completed`, `peer.call.failed` |
| **熔断器** | `circuit_breaker.opened`, `circuit_breaker.closed`, `circuit_breaker.recovered` |
| **健康** | `health_check.completed`, `health_check.failed` |
| **任务** | `task.created`, `task.updated`, `task.completed`, `task.cancelled` |

## 🔍 常用查询

```bash
# 查看最近 10 个事件
tail -10 ~/.hermes/logs/a2a-audit.jsonl | jq .

# 统计事件类型
cat ~/.hermes/logs/a2a-audit.jsonl | jq -r .event_type | sort | uniq -c

# 查找失败请求
cat ~/.hermes/logs/a2a-audit.jsonl | jq 'select(.status == "error")'

# 平均响应时间
cat ~/.hermes/logs/a2a-audit.jsonl | jq -s '[.[] | .duration_ms] | add / length'

# 熔断器事件
cat ~/.hermes/logs/a2a-audit.jsonl | jq 'select(.event_type | startswith("circuit_breaker"))'
```

## ⚙️ 配置

```yaml
observability:
  audit_log:
    enabled: true
    path: ~/.hermes/logs/a2a-audit.jsonl
    max_size_mb: 10
```

## 🛡️ 隐私保护

```bash
# 脱敏敏感数据 (默认启用)
A2A_AUDIT_LOG_REDACT=true

# 不包含请求/响应体 (默认)
A2A_AUDIT_LOG_BODIES=false

# 只记录 warning 以上
A2A_AUDIT_LOG_LEVEL=warning
```

## 💻 代码使用

```python
from observability import get_audit_logger, AuditContext

logger = get_audit_logger()

# 方式 1: 手动记录
logger.log_request(method="message/send", request_body=data, request_id="req-123")
logger.log_response(request_id="req-123", response_body=result, duration_ms=150.5)

# 方式 2: 上下文管理器 (推荐)
with AuditContext(logger, method="message/send", request_body=data, request_id="req-123"):
    response = process(data)
```

## 📚 完整文档

- **实现模块**: `observability/audit_log.py`
- **Server 配置**: `SERVER_CONFIG.md`

---

*快速参考 | 2026-04-30*
