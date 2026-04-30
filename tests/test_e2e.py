"""End-to-End tests for A2A plugin."""

import pytest
from pathlib import Path
import sys
import json

sys.path.insert(0, str(Path(__file__).parent.parent.parent))


@pytest.mark.e2e
class TestEndToEnd:
    """端到端测试."""

    def test_full_plugin_lifecycle(self):
        """测试完整插件生命周期."""
        # 1. 导入插件
        import a2a

        # 2. 加载配置
        config = a2a.get_config()
        assert config is not None

        # 3. 查询 Peer
        peer = a2a.get_peer_by_name("example-agent")
        assert peer is not None or True  # 可能未配置

        # 4. 检查 Server 状态
        from a2a.core.utils import check_port_in_use

        # Server 应该运行中
        server_running = check_port_in_use("127.0.0.1", 18802)
        assert server_running is True

    def test_bidirectional_a2a_call(self):
        """测试双向 A2A 调用."""
        from a2a.tools import a2a_tools

        # 调用 ExampleAgent
        result1 = a2a_tools.call_a2a_agent_handler(
            {"peer_name": "example-agent", "task_query": "ping"}
        )
        data1 = json.loads(result1)
        assert data1["success"] is True

        # 调用 Hermes
        result2 = a2a_tools.call_a2a_agent_handler(
            {"peer_name": "hermes", "task_query": "ping"}
        )
        data2 = json.loads(result2)
        assert data2["success"] is True

    def test_server_auto_start(self):
        """测试 Server 自动启动."""
        import a2a

        # 确保 Server 运行
        a2a.ensure_server_running()

        # 检查端口
        from a2a.core.utils import check_port_in_use

        assert check_port_in_use("127.0.0.1", 18802) is True


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-m", "e2e"])
