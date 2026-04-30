# A2A 熔断器快速参考

## 🚀 快速开始

```python
from resilience import get_circuit_breaker_manager

# 获取全局管理器
cb_manager = get_circuit_breaker_manager()

# 检查 Peer 可用性
if cb_manager.is_available("example-agent"):
    # 调用 Peer
    response = call_peer("example-agent")
    cb_manager.record_success("example-agent")
else:
    # 熔断器打开，跳过或降级
    print("Circuit breaker open!")
```

## 📊 状态说明

| 状态 | 流量 | 含义 |
|------|------|------|
| CLOSED | 100% | 正常 |
| DESENSITIZED | 50% | 软阈值，部分拒绝 |
| OPEN | 0% | 硬阈值，完全拒绝 |
| RECOVERING | 0%→100% | 指数恢复 |

## ⚙️ 配置 (config.yaml)

```yaml
resilience:
  circuit_breaker:
    enabled: true
    failure_threshold: 5        # 失败次数 → OPEN
    reset_timeout_ms: 60000     # 冷却时间 (60 秒)
    soft_threshold: 3           # 失败次数 → DESENSITIZED
    desensitized_capacity: 0.5  # DESENSITIZED 状态流量比例
    recovery_rate_constant: 0.1 # 恢复速率
```

## 🌍 环境变量

```bash
A2A_CIRCUIT_BREAKER_ENABLED=true
A2A_CB_FAILURE_THRESHOLD=5
A2A_CB_RESET_TIMEOUT_MS=60000
A2A_CB_SOFT_THRESHOLD=3
A2A_CB_DESENSITIZED_CAPACITY=0.5
A2A_CB_RECOVERY_RATE=0.1
```

## 🔍 监控

```python
from resilience import get_circuit_breaker_manager

manager = get_circuit_breaker_manager()

# 单个 Peer 状态
breaker = manager.get_breaker("example-agent")
state = breaker.get_state()

# 所有 Peer 汇总
summary = manager.get_summary()
# {
#   "enabled": True,
#   "total_peers": 2,
#   "closed": 1,
#   "open": 0,
#   "desensitized": 1,
#   "recovering": 0
# }
```

## 🧪 测试

```bash
cd ~/.hermes/plugins/a2a
python3 tests/test_circuit_breaker.py
```

## 📚 完整文档

- **实现文档**: `analysis/a2a-circuit-breaker-implementation.md`
- **实现指南**: `analysis/a2a-p1-features-implementation-guide.md`

---

*快速参考 | 2026-04-17*
