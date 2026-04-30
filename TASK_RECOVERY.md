# 任务恢复 (Task Recovery) 配置说明

**版本**: v2.4.2
**日期**: 2026-04-17

---

## 🎯 功能说明

任务恢复功能会在 Server 运行时定期保存进行中的任务，并在重启后自动恢复。

**适用场景**:
- ✅ Server 崩溃后重启
- ✅ 网络中断恢复
- ✅ Peer 临时不可用
- ✅ 计划内维护重启

**特点**:
- ✅ 定期保存（默认 10 秒）
- ✅ 自动恢复（可选）
- ✅ 自动清理旧任务（默认 24 小时）
- ✅ 在 `/recovery` 端点查看状态

---

## 🔧 配置选项

### 环境变量

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `A2A_TASK_RECOVERY_ENABLED` | `true` | 是否启用任务恢复 |
| `A2A_TASK_RECOVERY_DIR` | `~/.hermes/plugins/a2a/recovery` | 恢复文件目录 |
| `A2A_TASK_RECOVERY_SAVE_INTERVAL` | `10` | 保存间隔（秒） |
| `A2A_TASK_RECOVERY_MAX_AGE` | `24` | 任务最大保存时间（小时） |
| `A2A_TASK_RECOVERY_AUTO_RECOVERY` | `true` | 是否自动恢复任务 |

### 示例配置

```bash
# 启用任务恢复
export A2A_TASK_RECOVERY_ENABLED=true

# 自定义恢复目录
export A2A_TASK_RECOVERY_DIR=~/.hermes/plugins/a2a/recovery

# 每 5 秒保存一次
export A2A_TASK_RECOVERY_SAVE_INTERVAL=5

# 任务保留 48 小时
export A2A_TASK_RECOVERY_MAX_AGE=48

# 禁用自动恢复（手动恢复）
export A2A_TASK_RECOVERY_AUTO_RECOVERY=false
```

---

## 📊 任务状态

### 任务状态

| 状态 | 说明 |
|------|------|
| `working` | 进行中 |
| `completed` | 已完成 |
| `failed` | 失败 |

### 任务指标

| 指标 | 说明 |
|------|------|
| `task_id` | 任务 ID |
| `context_id` | 上下文 ID（会话 ID） |
| `session_id` | 会话 ID |
| `created_at` | 创建时间 |
| `updated_at` | 更新时间 |
| `status` | 状态 |
| `user_message` | 用户消息 |
| `accumulated_response` | 累积响应 |
| `api_calls` | API 调用次数 |
| `error` | 错误信息 |

---

## 🔍 查看恢复状态

### 通过 /recovery 端点

```bash
curl http://127.0.0.1:18802/recovery | jq
```

**响应示例**:
```json
{
  "enabled": true,
  "stats": {
    "enabled": true,
    "recovery_dir": "~/.hermes/plugins/a2a/recovery",
    "active_checkpoints": 2,
    "persisted_checkpoints": 1,
    "incomplete_tasks": 1,
    "save_interval_seconds": 10,
    "max_age_hours": 24
  },
  "incomplete_tasks": [
    {
      "task_id": "abc123",
      "context_id": "xyz789",
      "session_id": "session_001",
      "created_at": 1713355200.0,
      "updated_at": 1713355260.0,
      "status": "working",
      "user_message": "请帮我分析这个代码...",
      "accumulated_response": "好的，让我来分析",
      "api_calls": 3,
      "error": null
    }
  ]
}
```

### 通过 /health 端点

```bash
curl http://127.0.0.1:18802/health | jq .task_recovery
```

---

## 🧪 测试场景

### 场景 1: 查看恢复状态

```bash
# 查看完整状态
curl http://127.0.0.1:18802/recovery | jq

# 只查看统计
curl http://127.0.0.1:18802/recovery | jq .stats

# 只查看未完成任务
curl http://127.0.0.1:18802/recovery | jq .incomplete_tasks
```

### 场景 2: 模拟 Server 崩溃

```bash
# 1. 发送一个长任务
curl -X POST http://127.0.0.1:18802/a2a/jsonrpc \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer test123" \
  -d '{
    "jsonrpc": "2.0",
    "id": 1,
    "method": "message/send",
    "params": {...}
  }'

# 2. 立即停止 Server（模拟崩溃）
kill -9 <pid>

# 3. 查看恢复文件
ls -la ~/.hermes/plugins/a2a/recovery/

# 4. 重启 Server
python3 server.py

# 5. 查看自动恢复日志
tail -f ~/.hermes/logs/a2a-server.log | grep "recover"
```

### 场景 3: 手动恢复任务

```bash
# 1. 禁用自动恢复
export A2A_TASK_RECOVERY_AUTO_RECOVERY=false

# 2. 重启 Server
# ... restart ...

# 3. 查看未完成任务
curl http://127.0.0.1:18802/recovery | jq .incomplete_tasks

# 4. 手动处理（通过日志或 API）
# ... custom logic ...
```

---

## 📝 日志示例

### 正常保存

```
2026-04-17 12:00:00 [INFO] a2a-plugin.resilience.task-recovery: TaskRecoveryManager initialized (dir=~/.hermes/plugins/a2a/recovery, interval=10s, max_age=24h)
2026-04-17 12:00:05 [INFO] a2a-plugin.resilience.task-recovery: Task recovery manager started
2026-04-17 12:00:10 [DEBUG] a2a-plugin.resilience.task-recovery: Created checkpoint for task abc123
2026-04-17 12:00:20 [DEBUG] a2a-plugin.resilience.task-recovery: Saved checkpoint: ~/.hermes/plugins/a2a/recovery/abc123.json
```

### 自动恢复

```
2026-04-17 12:05:00 [INFO] a2a-plugin.resilience.task-recovery: Auto-recovery enabled, checking for incomplete tasks...
2026-04-17 12:05:00 [INFO] a2a-plugin.resilience.task-recovery: Loaded 1 checkpoint(s) from filesystem
2026-04-17 12:05:00 [INFO] a2a-plugin.resilience.task-recovery: Recovering 1 incomplete task(s)...
2026-04-17 12:05:00 [INFO] a2a-plugin.resilience.task-recovery: Recovering task abc123 (session=session_001, age=5.2m)
2026-04-17 12:05:00 [INFO] a2a-plugin.resilience.task-recovery: Recovered task abc123: 请帮我分析这个代码... (age=5.2m, api_calls=3)
2026-04-17 12:05:00 [INFO] a2a-plugin.resilience.task-recovery: Task recovery complete: 1 tasks processed
```

### 清理旧任务

```
2026-04-17 12:10:00 [INFO] a2a-plugin.resilience.task-recovery: Cleaned up 3 old checkpoint(s)
```

---

## 🔧 故障排查

### 问题 1: 恢复目录不存在

**检查**:
```bash
ls -la ~/.hermes/plugins/a2a/recovery/
```

**解决**:
```bash
# 手动创建
mkdir -p ~/.hermes/plugins/a2a/recovery

# 检查权限
chmod 755 ~/.hermes/plugins/a2a/recovery
```

### 问题 2: 任务未保存

**检查**:
```bash
# 查看日志
grep "checkpoint" ~/.hermes/logs/a2a-server.log

# 检查配置
echo $A2A_TASK_RECOVERY_SAVE_INTERVAL
```

**解决**:
```bash
# 减少保存间隔
export A2A_TASK_RECOVERY_SAVE_INTERVAL=5

# 重启 Server
# ... restart ...
```

### 问题 3: 恢复目录占用过多空间

**检查**:
```bash
# 查看文件大小
du -sh ~/.hermes/plugins/a2a/recovery/

# 查看文件数量
ls ~/.hermes/plugins/a2a/recovery/ | wc -l
```

**解决**:
```bash
# 减少最大保存时间
export A2A_TASK_RECOVERY_MAX_AGE=12

# 手动清理旧文件
find ~/.hermes/plugins/a2a/recovery/ -name "*.json" -mtime +1 -delete

# 重启 Server
# ... restart ...
```

---

## 🎯 最佳实践

### 生产环境

```bash
# 较长的保存间隔（减少 IO）
export A2A_TASK_RECOVERY_SAVE_INTERVAL=30

# 较短的保存时间（减少磁盘占用）
export A2A_TASK_RECOVERY_MAX_AGE=12

# 启用自动恢复
export A2A_TASK_RECOVERY_AUTO_RECOVERY=true
```

### 开发环境

```bash
# 较短的保存间隔（快速测试）
export A2A_TASK_RECOVERY_SAVE_INTERVAL=5

# 详细的日志
export A2A_SERVER_LOG_LEVEL=DEBUG
```

### 高可用环境

```bash
# 共享存储目录
export A2A_TASK_RECOVERY_DIR=/shared/hermes/recovery

# 较短的保存间隔
export A2A_TASK_RECOVERY_SAVE_INTERVAL=5

# 较长的保存时间
export A2A_TASK_RECOVERY_MAX_AGE=48
```

---

## 📈 监控建议

### Grafana 仪表盘

导入以下面板：

1. **活跃任务数** - `task_recovery.active_checkpoints`
2. **持久化任务数** - `task_recovery.persisted_checkpoints`
3. **未完成任务数** - `task_recovery.incomplete_tasks`
4. **恢复目录大小** - `du -sh ~/.hermes/plugins/a2a/recovery/`

### 告警规则

```yaml
# alerting.yml
groups:
  - name: Task Recovery
    rules:
      - alert: HighIncompleteTasks
        expr: task_recovery.incomplete_tasks > 10
        for: 5m
        annotations:
          summary: "More than 10 incomplete tasks"

      - alert: RecoveryDirLarge
        expr: task_recovery_dir_size_bytes > 1073741824  # 1GB
        for: 1h
        annotations:
          summary: "Task recovery directory > 1GB"
```

---

## 🔗 相关文件

| 文件 | 说明 |
|------|------|
| `resilience/task_recovery.py` | 任务恢复核心逻辑 |
| `resilience/__init__.py` | 模块导出 |
| `TASK_RECOVERY.md` | 配置文档（本文件） |
| `~/.hermes/plugins/a2a/recovery/` | 恢复文件目录 |

---

## 📚 相关文档

- **健康检查**: `PEER_HEALTH_CHECK.md`
- **Server 配置**: `SERVER_CONFIG.md`
- **快速参考**: `QUICK_REFERENCE.md`
- **Wiki**: `concepts/a2a-task-recovery.md`

---

**维护者**: A2A Plugin contributors
**最后更新**: 2026-04-17
