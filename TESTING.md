# A2A Plugin 测试套件

**版本**: v2.3.0
**日期**: 2026-04-30
**状态**: ✅ 当前单测与 live protocol 回归已更新到 `a2a-sdk 1.0.3`

---

## 📊 测试概览

| 类别 | 测试文件 | 测试数 | 状态 |
|------|----------|--------|------|
| **Core Types** | `test_core_types.py` | 11 | ✅ |
| **Core Utils** | `test_core_utils.py` | 12 | ✅ |
| **Storage Peers** | `test_storage_peers.py` | 13 | ✅ |
| **Config / Runtime** | `test_config_*.py`, `test_server_runtime.py` | 6 | ✅ |
| **Resilience / Observability** | `test_circuit_breaker.py`, `test_audit_*.py`, `test_streaming_cleanup.py` | 23 | ✅ |
| **Integration** | `test_integration.py` | 10 (2 skipped) | ✅ |
| **Live / Protocol** | `test_e2e.py`, `test_protocol_regression_integration.py` | 需要显式运行 | 可选 |
| **总计** | **14 文件** | **以当前测试结果为准** | ✅ |

---

## 🏃 运行测试

### 运行所有测试

```bash
cd ~/.hermes/plugins/a2a
./run_tests.sh
```

### 运行特定测试

```bash
# 单元测试
python3 -m pytest tests/test_core_*.py tests/test_storage_*.py -v

# 集成测试
python3 -m pytest tests/test_integration.py -v

# 端到端测试，需要真实 server/peer
./run_tests.sh --e2e

# 协议回归测试，需要真实 server
./run_tests.sh --protocol
```

### 当前协议回归基线

```bash
source ~/.hermes/hermes-agent/.venv/bin/activate
HERMES_A2A_TEST_BASE_URL=http://127.0.0.1:18912 \
HERMES_A2A_TOKEN=test-token \
PYTHONPATH=/root/.hermes/plugins \
pytest tests/test_protocol_regression_integration.py -q -m integration
```

当前基线覆盖：
- 原生 A2A v1: `SendMessage`, `GetTask`, `ListTasks`, `GetExtendedAgentCard`
- 内置 v0.3 兼容: `message/send`, `agent/getAuthenticatedExtendedCard`
- 公开 Agent Card 同时声明 `1.0.0` 和 `0.3.0`

### 使用测试脚本

```bash
# 所有测试
./run_tests.sh

# 单元测试
./run_tests.sh --unit

# 集成测试
./run_tests.sh --integration

# E2E 测试
./run_tests.sh --e2e

# 带覆盖率
./run_tests.sh --coverage
```

---

## 📁 测试文件结构

```
tests/
├── __init__.py
├── test_audit_log.py
├── test_audit_middleware.py
├── test_circuit_breaker.py
├── test_config_first_factories.py
├── test_config_parser.py
├── test_core_types.py      # Core 类型测试 (11 tests)
├── test_core_utils.py      # Core 工具测试 (12 tests)
├── test_adapter.py         # Platform bootstrap 测试
├── test_integration.py     # 集成测试 (10 tests)
├── test_protocol_regression_integration.py
├── test_server_runtime.py
├── test_storage_peers.py   # Storage 测试 (13 tests)
├── test_streaming_cleanup.py
└── test_e2e.py             # Live E2E 测试
```

---

## ✅ 测试覆盖

### Core Types (test_core_types.py)

| 测试类 | 测试项 | 状态 |
|--------|--------|------|
| `TestPeerConfig` | `test_create_peer_minimal` | ✅ |
| | `test_create_peer_full` | ✅ |
| | `test_peer_to_dict` | ✅ |
| `TestServerConfig` | `test_create_server_default` | ✅ |
| | `test_create_server_custom` | ✅ |
| `TestResilienceConfig` | `test_create_resilience_default` | ✅ |
| | `test_create_resilience_full` | ✅ |
| `TestA2APluginConfig` | `test_create_config_empty` | ✅ |
| | `test_create_config_with_peers` | ✅ |
| `TestCreateDefaultConfig` | `test_default_config_structure` | ✅ |
| | `test_default_config_server_port` | ✅ |

### Core Utils (test_core_utils.py)

| 测试类 | 测试项 | 状态 |
|--------|--------|------|
| `TestGetLogger` | `test_logger_creation` | ✅ |
| | `test_logger_handlers` | ✅ |
| `TestMaskToken` | `test_mask_short_token` | ✅ |
| | `test_mask_normal_token` | ✅ |
| | `test_mask_empty_token` | ✅ |
| `TestGetTokenFromEnv` | `test_get_existing_token` | ✅ |
| | `test_get_missing_token` | ✅ |
| `TestCheckPortInUse` | `test_port_not_in_use` | ✅ |
| | `test_port_in_use` | ✅ |
| `TestYamlFile` | `test_load_nonexistent_file` | ✅ |
| | `test_save_and_load` | ✅ |
| | `test_load_simple_yaml` | ✅ |

### Storage Peers (test_storage_peers.py)

| 测试类 | 测试项 | 状态 |
|--------|--------|------|
| `TestPeersConfigPath` | `test_config_path_format` | ✅ |
| `TestLoadPeersConfig` | `test_load_empty_config` | ✅ |
| | `test_load_existing_config` | ✅ |
| `TestSavePeersConfig` | `test_save_config` | ✅ |
| `TestGetPeerByName` | `test_get_existing_peer` | ✅ |
| | `test_get_case_insensitive` | ✅ |
| | `test_get_nonexistent_peer` | ✅ |
| `TestAddPeer` | `test_add_new_peer` | ✅ |
| | `test_add_duplicate_peer` | ✅ |
| `TestRemovePeer` | `test_remove_existing_peer` | ✅ |
| | `test_remove_nonexistent_peer` | ✅ |
| | `test_remove_case_insensitive` | ✅ |

### Integration (test_integration.py)

| 测试类 | 测试项 | 状态 |
|--------|--------|------|
| `TestA2ATools` | `test_schema_exists` | ✅ |
| | `test_call_a2a_agent_schema_structure` | ✅ |
| | `test_call_example_agent_ping` | ⏭️ Skipped |
| | `test_call_hermes_ping` | ⏭️ Skipped |
| `TestPluginLoading` | `test_plugin_import` | ✅ |
| | `test_config_loading` | ✅ |
| | `test_storage_imports` | ✅ |
| | `test_core_imports` | ✅ |
| `TestSlashCommands` | `test_config_command` | ✅ |
| | `test_list_peers_command` | ✅ |
| | `test_help_command` | ✅ |
| | `test_server_status_command` | ✅ |

### E2E (test_e2e.py)

| 测试类 | 测试项 | 状态 |
|--------|--------|------|
| `TestEndToEnd` | `test_full_plugin_lifecycle` | ✅ |
| | `test_bidirectional_a2a_call` | ✅ |
| | `test_server_auto_start` | ✅ |

---

## 🔧 测试配置

### pytest.ini

```ini
[pytest]
testpaths = tests
python_files = test_*.py
python_classes = Test*
python_functions = test_*
addopts = -v --tb=short
markers =
    e2e: End-to-End tests
    integration: Integration tests
    unit: Unit tests
```

### 测试 Fixture

```python
# 自动设置 HERMES_HOME 环境变量
@pytest.fixture(autouse=True)
def setup_hermes_home(tmp_path, monkeypatch):
    hermes_home = tmp_path / ".hermes"
    hermes_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    yield hermes_home
```

---

## 📈 测试覆盖率

### 覆盖率报告

```bash
./run_tests.sh --coverage
```

生成 HTML 报告：`htmlcov/index.html`

### 覆盖的模块

| 模块 | 文件数 | 覆盖率 |
|------|--------|--------|
| `core/types.py` | 1 | ~90% |
| `core/utils.py` | 1 | ~85% |
| `core/config.py` | 1 | ~80% |
| `storage/peers.py` | 1 | ~95% |
| `storage/server.py` | 1 | ~70% |
| `tools/a2a_tools.py` | 1 | ~75% |

---

## 🎯 测试策略

### 单元测试

- **目标**: 测试单个函数/类
- **范围**: Core types, utils, config
- **特点**: 快速、隔离、无外部依赖
- **运行时间**: < 1 秒

### 集成测试

- **目标**: 测试模块间交互
- **范围**: Plugin loading, slash commands
- **特点**: 需要实际环境、测试真实交互
- **运行时间**: < 5 秒

### 端到端测试

- **目标**: 测试完整流程
- **范围**: A2A call, bidirectional communication
- **特点**: 需要运行的 Server、真实网络调用
- **运行时间**: < 30 秒

---

## ⏭️ Skipped 测试

以下测试需要实际运行的 A2A Server：

```python
@pytest.mark.skip(reason="需要实际运行的 A2A Server")
def test_call_example_agent_ping(self):
    ...

@pytest.mark.skip(reason="需要实际运行的 A2A Server")
def test_call_hermes_ping(self):
    ...
```

**运行这些测试**:

```bash
# 确保 Server 运行
/a2a server start

# 运行集成测试（包括 skipped）
python3 -m pytest tests/test_integration.py -v --runxfail
```

---

## 🐛 故障排查

### 问题 1: HERMES_HOME 未设置

```
AssertionError: Config file not found
```

**解决**:
```bash
export HERMES_HOME=~/.hermes
```

### 问题 2: 模块导入失败

```
ModuleNotFoundError: No module named 'a2a'
```

**解决**:
```bash
export PYTHONPATH=~/.hermes/plugins
```

### 问题 3: 端口被占用

```
AssertionError: assert check_port_in_use(...) is False
```

**解决**:
```bash
# 检查端口
/a2a server status

# 停止 Server
/a2a server stop
```

---

## 📝 添加新测试

### 单元测试模板

```python
"""Tests for new_module module."""

import pytest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.new_module import new_function


class TestNewModule:
    """新模块测试."""

    def test_new_function(self, setup_hermes_home):
        """测试新函数."""
        result = new_function()
        assert result is not None
```

### 集成测试模板

```python
"""Integration tests for new feature."""

import pytest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))


class TestNewFeature:
    """新功能集成测试."""

    def test_feature_end_to_end(self):
        """测试功能端到端."""
        # 1. 设置
        # 2. 执行
        # 3. 验证
        assert True
```

---

## 🎉 测试结果

**最新运行**: 2026-04-30

```
================= 79 passed, 2 skipped, 3 deselected in 1.76s ==================
```

**状态**: ✅ 所有测试通过

---

**维护者**: A2A Plugin contributors
**最后更新**: 2026-04-30
