# Peer 健康检查配置说明

**版本**: v2.4.0
**日期**: 2026-04-17

---

## 🎯 功能说明

Peer 健康检查功能会定期探测配置的 Peer Agent 端点，监控其可用性。

**特点**:
- ✅ 定期探测（默认 30 秒）
- ✅ 记录响应时间
- ✅ 追踪成功率
- ✅ 自动标记不健康 Peer
- ✅ 在 `/health` 端点展示状态

---

## 🔧 配置选项

### 环境变量

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `A2A_HEALTH_CHECK_ENABLED` | `true` | 是否启用健康检查 |
| `A2A_HEALTH_CHECK_INTERVAL` | `30` | 检查间隔（秒） |
| `A2A_HEALTH_CHECK_TIMEOUT` | `5` | 请求超时（秒） |
| `A2A_HEALTH_CHECK_FAILURE_THRESHOLD` | `3` | 标记为不健康的失败次数 |
| `A2A_PEER_URL` | `http://127.0.0.1:18800` | ExampleAgent Peer URL |

### 示例配置

```bash
# 启用健康检查
export A2A_HEALTH_CHECK_ENABLED=true

# 每 60 秒检查一次
export A2A_HEALTH_CHECK_INTERVAL=60

# 超时时间 10 秒
export A2A_HEALTH_CHECK_TIMEOUT=10

# 连续失败 5 次标记为不健康
export A2A_HEALTH_CHECK_FAILURE_THRESHOLD=5

# 配置 Peer URL
export A2A_PEER_URL=http://192.168.1.100:18800
```

---

## 📊 健康状态说明

### Peer 状态

| 状态 | 说明 | 条件 |
|------|------|------|
| `healthy` | 健康 | 最近检查成功 |
| `degraded` | 降级 | 1-2 次连续失败 |
| `unhealthy` | 不健康 | ≥3 次连续失败 |

### 指标说明

| 指标 | 说明 |
|------|------|
| `last_check` | 最后检查时间 |
| `last_success` | 最后成功时间 |
| `response_time_ms` | 响应时间（毫秒） |
| `consecutive_failures` | 连续失败次数 |
| `success_rate` | 成功率（%） |
| `total_checks` | 总检查次数 |

---

## 🔍 查看健康状态

### 通过 /health 端点

```bash
curl http://127.0.0.1:18802/health | jq .peer_health
```

**响应示例**:
```json
{
  "peer_health": {
    "enabled": true,
    "total_peers": 1,
    "healthy_peers": 1,
    "unhealthy_peers": 0,
    "health_rate": 100.0,
    "check_interval_seconds": 30,
    "peers": {
      "example-agent": {
        "name": "example-agent",
        "url": "http://127.0.0.1:18800",
        "endpoint": "http://127.0.0.1:18800/.well-known/agent-card.json",
        "is_healthy": true,
        "status": "healthy",
        "last_check": "2026-04-17T11:30:00",
        "last_success": "2026-04-17T11:30:00",
        "response_time_ms": 15.23,
        "consecutive_failures": 0,
        "success_rate": 100.0,
        "total_checks": 10
      }
    }
  }
}
```

---

## 🧪 测试场景

### 场景 1: 查看健康状态

```bash
# 查看完整健康状态
curl http://127.0.0.1:18802/health | jq .peer_health

# 只查看 Peer 列表
curl http://127.0.0.1:18802/health | jq .peer_health.peers
```

### 场景 2: 模拟 Peer 故障

```bash
# 1. 停止 ExampleAgent Gateway
# ... stop example-agent ...

# 2. 等待健康检查
sleep 35

# 3. 查看状态
curl http://127.0.0.1:18802/health | jq '.peer_health.peers["example-agent"].status'
# 应显示："unhealthy"
```

### 场景 3: 调整检查频率

```bash
# 快速检查（每 5 秒）
export A2A_HEALTH_CHECK_INTERVAL=5

# 重启 Server
# ... restart ...

# 查看日志
tail -f ~/.hermes/logs/a2a-server.log | grep "health check"
```

---

## 📝 日志示例

### 正常检查

```
2026-04-17 11:30:00 [INFO] a2a-plugin.resilience.health-check: Peer health checker started (interval=30s)
2026-04-17 11:30:05 [DEBUG] a2a-plugin.resilience.health-check: Peer example-agent is healthy (response_time=15.2ms)
```

### 检查失败

```
2026-04-17 11:31:00 [WARNING] a2a-plugin.resilience.health-check: Peer example-agent health check failed (Connection failed) - failures=1/3
2026-04-17 11:31:30 [WARNING] a2a-plugin.resilience.health-check: Peer example-agent health check failed (Connection failed) - failures=2/3
2026-04-17 11:32:00 [WARNING] a2a-plugin.resilience.health-check: Peer example-agent health check failed (Connection failed) - failures=3/3
```

### 恢复

```
2026-04-17 11:33:00 [INFO] a2a-plugin.resilience.health-check: Peer example-agent is healthy (response_time=18.5ms)
```

---

## 🔧 故障排查

### 问题 1: 健康检查未启动

**检查**:
```bash
# 查看日志
grep "health check" ~/.hermes/logs/a2a-server.log

# 检查配置
echo $A2A_HEALTH_CHECK_ENABLED
```

**解决**:
```bash
# 启用健康检查
export A2A_HEALTH_CHECK_ENABLED=true

# 重启 Server
# ... restart ...
```

### 问题 2: Peer 一直显示不健康

**检查**:
```bash
# 查看 Peer 状态
curl http://127.0.0.1:18802/health | jq '.peer_health.peers["example-agent"]'

# 手动测试端点
curl -v http://127.0.0.1:18800/.well-known/agent-card.json
```

**解决**:
```bash
# 检查 Peer 是否运行
ps aux | grep example-agent

# 检查网络连通性
ping 127.0.0.1

# 检查端口
netstat -tlnp | grep 18800
```

### 问题 3: 检查频率太高

**解决**:
```bash
# 增加检查间隔
export A2A_HEALTH_CHECK_INTERVAL=60

# 重启 Server
# ... restart ...
```

---

## 🎯 最佳实践

### 生产环境

```bash
# 较长的检查间隔（减少负载）
export A2A_HEALTH_CHECK_INTERVAL=60

# 较短的超时（快速失败）
export A2A_HEALTH_CHECK_TIMEOUT=5

# 较高的失败阈值（避免误判）
export A2A_HEALTH_CHECK_FAILURE_THRESHOLD=5
```

### 开发环境

```bash
# 较短的检查间隔（快速反馈）
export A2A_HEALTH_CHECK_INTERVAL=10

# 详细的日志
export A2A_SERVER_LOG_LEVEL=DEBUG
```

---

## 📈 监控建议

### Grafana 仪表盘

导入以下面板：

1. **Peer 健康状态** - `peer_health.peers.*.status`
2. **响应时间** - `peer_health.peers.*.response_time_ms`
3. **成功率** - `peer_health.peers.*.success_rate`
4. **健康率** - `peer_health.health_rate`

### 告警规则

```yaml
# alerting.yml
groups:
  - name: Peer Health
    rules:
      - alert: PeerUnhealthy
        expr: peer_health.peers.*.status == "unhealthy"
        for: 2m
        annotations:
          summary: "Peer {{ $labels.peer }} is unhealthy"

      - alert: HighResponseTime
        expr: peer_health.peers.*.response_time_ms > 1000
        for: 5m
        annotations:
          summary: "Peer {{ $labels.peer }} response time > 1s"

      - alert: LowHealthRate
        expr: peer_health.health_rate < 50
        for: 5m
        annotations:
          summary: "Peer health rate below 50%"
```

---

## 🔗 相关文档

- **健康检查实现**: `resilience/health_check.py`
- **Server 配置**: `SERVER_CONFIG.md`
- **快速参考**: `QUICK_REFERENCE.md`
- **Wiki**: `concepts/a2a-peer-health-check.md`

---

**维护者**: A2A Plugin contributors
**最后更新**: 2026-04-17
