# A2A Server 配置快速参考

**版本**: v2.4.0
**更新日期**: 2026-04-17

---

## 🚀 快速启动

### 基础启动

```bash
python3 server.py --port 18802 --host 0.0.0.0
```

### 生产环境启动

```bash
export HERMES_A2A_TOKEN=your-secret-token
export A2A_SERVER_LOG_LEVEL=WARNING
export A2A_SERVER_RATE_LIMIT_ENABLED=true
export A2A_SERVER_CIRCUIT_BREAKER_ENABLED=true
export A2A_SERVER_CONCURRENT_LIMIT_ENABLED=true

python3 server.py --port 18802 --host 0.0.0.0 --token $HERMES_A2A_TOKEN
```

---

## 📋 环境变量总览

### 基础配置

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `HERMES_A2A_PORT` | `18802` | Server 端口 |
| `HERMES_A2A_HOST` | `0.0.0.0` | Server 地址 |
| `HERMES_A2A_TOKEN` | - | Bearer Token |
| `HERMES_A2A_TIMEOUT` | `120` | 请求超时（秒） |

### 日志配置

| 变量名 | 默认值 | 选项 |
|--------|--------|------|
| `A2A_SERVER_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |

### 速率限制

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `A2A_SERVER_RATE_LIMIT_ENABLED` | `false` | 是否启用 |
| `A2A_SERVER_RATE_LIMIT_RPM` | `60` | 每分钟请求数 |

### Circuit Breaker

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `A2A_SERVER_CIRCUIT_BREAKER_ENABLED` | `false` | 是否启用 |
| `A2A_SERVER_CIRCUIT_BREAKER_FAILURE_THRESHOLD` | `5` | 失败次数阈值 |
| `A2A_SERVER_CIRCUIT_BREAKER_RECOVERY_TIMEOUT` | `60` | 恢复超时（秒） |

### 并发限制

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `A2A_SERVER_CONCURRENT_LIMIT_ENABLED` | `true` | 是否启用 |
| `A2A_SERVER_CONCURRENT_LIMIT_MAX` | `10` | 最大并发数 |

---

## 🔍 监控端点

### 健康检查

```bash
curl http://127.0.0.1:18802/health | jq
```

**响应**:
```json
{
  "status": "ok",
  "version": "2.4.0",
  "uptime_seconds": 3600.5,
  "metrics": {...},
  "circuit_breaker": {...},
  "concurrent_limiter": {...},
  "rate_limiter": {...}
}
```

### Prometheus 指标

```bash
curl http://127.0.0.1:18802/metrics
```

---

## 🎯 推荐配置

### 开发环境

```bash
export A2A_SERVER_LOG_LEVEL=DEBUG
export A2A_SERVER_RATE_LIMIT_ENABLED=false
export A2A_SERVER_CIRCUIT_BREAKER_ENABLED=false
```

### 生产环境

```bash
export A2A_SERVER_LOG_LEVEL=WARNING
export A2A_SERVER_RATE_LIMIT_ENABLED=true
export A2A_SERVER_RATE_LIMIT_RPM=100
export A2A_SERVER_CIRCUIT_BREAKER_ENABLED=true
export A2A_SERVER_CIRCUIT_BREAKER_FAILURE_THRESHOLD=5
export A2A_SERVER_CONCURRENT_LIMIT_ENABLED=true
export A2A_SERVER_CONCURRENT_LIMIT_MAX=10
```

### 高负载环境

```bash
export A2A_SERVER_RATE_LIMIT_RPM=200
export A2A_SERVER_CIRCUIT_BREAKER_FAILURE_THRESHOLD=10
export A2A_SERVER_CONCURRENT_LIMIT_MAX=20
export HERMES_A2A_TIMEOUT=300
```

---

## 🧪 测试命令

### 测试健康检查

```bash
curl http://127.0.0.1:18802/health
```

### 测试指标导出

```bash
curl http://127.0.0.1:18802/metrics
```

### 测试速率限制

```bash
# 快速发送 10 个请求
for i in {1..10}; do
  curl -s -w "Request $i: %{http_code}\n" http://127.0.0.1:18802/health
done
```

### 测试 Circuit Breaker

```bash
# 发送无效请求触发失败
for i in {1..10}; do
  curl -X POST http://127.0.0.1:18802/a2a/jsonrpc \
    -H "Content-Type: application/json" \
    -d '{"invalid": "request"}'
done

# 检查熔断器状态
curl http://127.0.0.1:18802/health | jq .circuit_breaker
```

---

## 🔧 故障排查

### 问题 1: Server 无法启动

**检查**:
```bash
# 检查端口是否被占用
netstat -tlnp | grep 18802

# 检查日志
tail -f ~/.hermes/logs/a2a-server.log
```

**解决**:
```bash
# 更换端口
python3 server.py --port 18803
```

### 问题 2: 请求被拒绝

**检查**:
```bash
# 查看 Circuit Breaker 状态
curl http://127.0.0.1:18802/health | jq .circuit_breaker.state

# 查看速率限制状态
curl http://127.0.0.1:18802/health | jq .rate_limiter
```

**解决**:
```bash
# 临时禁用保护机制
export A2A_SERVER_CIRCUIT_BREAKER_ENABLED=false
export A2A_SERVER_RATE_LIMIT_ENABLED=false

# 重启 Server
# ... restart ...
```

### 问题 3: 日志过多

**解决**:
```bash
# 调整日志级别
export A2A_SERVER_LOG_LEVEL=WARNING
```

---

## 📊 Prometheus 配置示例

```yaml
# prometheus.yml
scrape_configs:
  - job_name: 'hermes-a2a'
    static_configs:
      - targets: ['127.0.0.1:18802']
    metrics_path: '/metrics'
    scrape_interval: 15s

# alerting.yml
alerting:
  alertmanagers:
    - static_configs:
        - targets: ['alertmanager:9093']

rule_files:
  - 'a2a-alerts.yml'
```

---

## 🚨 Grafana 告警

```yaml
# a2a-alerts.yml
groups:
  - name: A2A Server Alerts
    rules:
      - alert: A2AHighErrorRate
        expr: rate(a2a_requests_total{status="failed"}[5m]) > 0.1
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "A2A Server high error rate"

      - alert: A2ACircuitBreakerOpen
        expr: a2a_circuit_breaker_state{state="open"} == 1
        for: 1m
        labels:
          severity: critical
        annotations:
          summary: "A2A Server circuit breaker is OPEN"

      - alert: A2AHighConcurrency
        expr: a2a_concurrent_current / a2a_concurrent_max > 0.8
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "A2A Server concurrency above 80%"
```

---

## 📚 相关文档

- **完整改进报告**: `a2a-server-complete-improvements.md`
- **配置说明**: `SERVER_CONFIG.md`
- **Wiki**: `concepts/a2a-server-improvements.md`

---

**维护者**: A2A Plugin contributors
**最后更新**: 2026-04-17
