# A2A Server 配置说明

**版本**: v2.3.0
**日期**: 2026-04-30

> 推荐通过 `~/.hermes/plugins/a2a/config.yaml` 配置 server，并使用
> `/a2a server start|stop|restart|status` 或 gateway startup hook 管理进程。
> 下面的环境变量仍可作为运行时覆盖或直接运行 `server.py` 时使用。

---

## 🔧 环境变量配置

### 基础配置

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `HERMES_A2A_PORT` | `18802` | Server 监听端口 |
| `HERMES_A2A_HOST` | `0.0.0.0` | Server 监听地址 |
| `HERMES_A2A_TOKEN` | - | Bearer 认证 Token |
| `HERMES_A2A_TIMEOUT` | `120` | 请求超时（秒） |
| `HERMES_A2A_AGENT_NAME` | `Hermes` | Agent 名称 |
| `HERMES_A2A_AGENT_SKILLS` | - | 启用的技能列表（逗号分隔） |

### 日志配置

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `A2A_SERVER_LOG_LEVEL` | `INFO` | 日志级别 (DEBUG, INFO, WARNING, ERROR) |

**示例**:
```bash
# 启用 DEBUG 日志
export A2A_SERVER_LOG_LEVEL=DEBUG
```

### 速率限制

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `A2A_SERVER_RATE_LIMIT_ENABLED` | `false` | 是否启用速率限制 |
| `A2A_SERVER_RATE_LIMIT_RPM` | `60` | 每分钟请求数限制 |

**示例**:
```bash
# 启用速率限制，60 请求/分钟
export A2A_SERVER_RATE_LIMIT_ENABLED=true
export A2A_SERVER_RATE_LIMIT_RPM=60
```

---

## 📊 监控端点

### `/health` - 健康检查

**请求**:
```bash
curl http://127.0.0.1:18802/health
```

**响应**:
```json
{
  "status": "ok",
  "version": "2.3.0",
  "uptime_seconds": 3600.5,
  "requests_per_minute": 12.5,
  "metrics": {
    "total_requests": 1234,
    "successful_requests": 1200,
    "failed_requests": 5,
    "active_requests": 2,
    "tokens_streamed": 50000
  }
}
```

### `/metrics` - Prometheus 指标

**请求**:
```bash
curl http://127.0.0.1:18802/metrics
```

**响应** (Prometheus 格式):
```
# HELP a2a_requests_total Total number of requests
# TYPE a2a_requests_total counter
a2a_requests_total{status="success"} 1200
a2a_requests_total{status="failed"} 5

# HELP a2a_requests_active Current number of active requests
# TYPE a2a_requests_active gauge
a2a_requests_active 2

# HELP a2a_tokens_streamed Total number of tokens streamed
# TYPE a2a_tokens_streamed counter
a2a_tokens_streamed 50000

# HELP a2a_uptime_seconds Server uptime in seconds
# TYPE a2a_uptime_seconds gauge
a2a_uptime_seconds 3600.5

# HELP a2a_requests_per_minute Average requests per minute
# TYPE a2a_requests_per_minute gauge
a2a_requests_per_minute 12.5
```

---

## 🚦 速率限制

启用速率限制后，所有 A2A 请求都会受到限制。

**响应头**:
```
X-RateLimit-Remaining: 45
```

**超限响应** (429):
```json
{
  "detail": "Rate limit exceeded",
  "remaining": 0,
  "retry_after": 60
}
```

---

## 📝 日志示例

### 正常请求
```
2026-04-17 10:00:00 [INFO] a2a-server: A2A → Hermes (task=abc123, session=xyz789): 你好，请帮我...
2026-04-17 10:00:02 [INFO] a2a-server: A2A → Hermes completed (task=abc123, session=xyz789, api_calls=5, chars=256, time=2.15s) [metrics: 100 req, 98 ok, 2 fail]
```

### 错误请求
```
2026-04-17 10:00:05 [ERROR] a2a-server: Error in A2A execute for session xyz789
Traceback (most recent call last):
  ...
```

---

## 🎯 最佳实践

### 1. 生产环境配置

```bash
# 推荐先写入 ~/.hermes/plugins/a2a/config.yaml 和 ~/.hermes/.env，
# 然后通过 managed server 启动。
/a2a server restart

# 设置日志级别
export A2A_SERVER_LOG_LEVEL=WARNING

# 启用速率限制
export A2A_SERVER_RATE_LIMIT_ENABLED=true
export A2A_SERVER_RATE_LIMIT_RPM=100

# 设置超时
export HERMES_A2A_TIMEOUT=180
```

### 2. 开发环境配置

```bash
# 启用 DEBUG 日志
export A2A_SERVER_LOG_LEVEL=DEBUG

# 禁用速率限制
export A2A_SERVER_RATE_LIMIT_ENABLED=false
```

### 3. 监控配置

使用 Prometheus 抓取 `/metrics` 端点：

```yaml
# prometheus.yml
scrape_configs:
  - job_name: 'hermes-a2a'
    static_configs:
      - targets: ['127.0.0.1:18802']
    metrics_path: '/metrics'
```

---

## 🔍 故障排查

### 问题 1: 日志过多

**解决**: 调整日志级别
```bash
export A2A_SERVER_LOG_LEVEL=WARNING
```

### 问题 2: 请求被限流

**解决**: 增加限制或禁用
```bash
export A2A_SERVER_RATE_LIMIT_RPM=120
# 或
export A2A_SERVER_RATE_LIMIT_ENABLED=false
```

### 问题 3: 请求超时

**解决**: 增加超时时间
```bash
export HERMES_A2A_TIMEOUT=300
```

---

**维护者**: A2A Plugin contributors
**最后更新**: 2026-04-30
