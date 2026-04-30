"""Tests for core.types module."""

import pytest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.core.types import (
    PeerConfig,
    ServerConfig,
    A2ARuntimeConfig,
    A2APluginConfig,
    ResilienceConfig,
    CircuitBreakerConfig,
    HealthCheckConfig,
    RetryConfig,
    create_default_config,
)


class TestPeerConfig:
    """PeerConfig 类型测试."""

    def test_create_peer_minimal(self):
        """测试创建最小 Peer 配置."""
        peer = PeerConfig(
            name="test",
            url="http://127.0.0.1:8000",
        )
        assert peer.name == "test"
        assert peer.url == "http://127.0.0.1:8000"
        assert peer.token_env == "A2A_DEFAULT_TOKEN"
        assert peer.capabilities == []

    def test_create_peer_full(self):
        """测试创建完整 Peer 配置."""
        peer = PeerConfig(
            name="example-agent",
            url="http://127.0.0.1:18800",
            token_env="A2A_DEFAULT_TOKEN",
            capabilities=["memory-core", "multi-agent-routing"],
        )
        assert peer.name == "example-agent"
        assert peer.url == "http://127.0.0.1:18800"
        assert peer.token_env == "A2A_DEFAULT_TOKEN"
        assert len(peer.capabilities) == 2

    def test_peer_to_dict(self):
        """测试 Peer 转 dict."""
        peer = PeerConfig(name="test", url="http://test.com")
        from dataclasses import asdict

        d = asdict(peer)
        assert isinstance(d, dict)
        assert d["name"] == "test"
        assert d["url"] == "http://test.com"


class TestServerConfig:
    """ServerConfig 类型测试."""

    def test_create_server_default(self):
        """测试创建默认 Server 配置."""
        server = ServerConfig()
        assert server.enabled is True
        assert server.port == 18802
        assert server.host == "0.0.0.0"
        assert server.token_env == "HERMES_A2A_TOKEN"

    def test_create_server_custom(self):
        """测试创建自定义 Server 配置."""
        server = ServerConfig(
            enabled=False,
            port=18803,
            host="127.0.0.1",
        )
        assert server.enabled is False
        assert server.port == 18803


class TestA2ARuntimeConfig:
    """A2ARuntimeConfig 类型测试."""

    def test_create_runtime_default(self):
        runtime = A2ARuntimeConfig()
        assert runtime.provider is None
        assert runtime.model is None
        assert runtime.api_key_env is None
        assert runtime.base_url is None
        assert runtime.api_mode is None

    def test_create_runtime_custom(self):
        runtime = A2ARuntimeConfig(
            provider="openai-codex",
            model="gpt-5.4",
            api_key_env="OPENAI_API_KEY",
            base_url="https://chatgpt.com/backend-api/codex",
            api_mode="codex_responses",
        )
        assert runtime.provider == "openai-codex"
        assert runtime.model == "gpt-5.4"
        assert runtime.api_key_env == "OPENAI_API_KEY"
        assert runtime.base_url == "https://chatgpt.com/backend-api/codex"
        assert runtime.api_mode == "codex_responses"


class TestResilienceConfig:
    """ResilienceConfig 类型测试."""

    def test_create_resilience_default(self):
        """测试创建默认弹性配置."""
        resilience = ResilienceConfig()
        assert resilience.circuit_breaker is not None
        assert resilience.circuit_breaker.enabled is True

    def test_create_resilience_full(self):
        """测试创建完整弹性配置."""
        resilience = ResilienceConfig(
            circuit_breaker=CircuitBreakerConfig(
                enabled=True,
                failure_threshold=5,
                reset_timeout_ms=60000,
            ),
            health_check=HealthCheckConfig(
                enabled=True,
                interval_ms=30000,
                timeout_ms=5000,
            ),
            retry=RetryConfig(
                enabled=True,
                max_retries=3,
                base_delay_ms=1000,
            ),
        )
        assert resilience.circuit_breaker.enabled is True
        assert resilience.health_check.interval_ms == 30000
        assert resilience.retry.max_retries == 3


class TestA2APluginConfig:
    """A2APluginConfig 类型测试."""

    def test_create_config_empty(self):
        """测试创建空配置."""
        config = A2APluginConfig(
            peers=[],
            server=None,
            resilience=None,
            routing=None,
            storage=None,
            observability=None,
            runtime=None,
        )
        assert len(config.peers) == 0
        assert config.runtime is not None

    def test_create_config_with_peers(self):
        """测试创建带 Peer 的配置."""
        config = A2APluginConfig(
            peers=[
                PeerConfig(name="example-agent", url="http://127.0.0.1:18800"),
                PeerConfig(name="hermes", url="http://127.0.0.1:18802"),
            ],
            server=ServerConfig(),
        )
        assert len(config.peers) == 2
        assert config.server.port == 18802
        assert config.runtime is not None


class TestCreateDefaultConfig:
    """create_default_config 函数测试."""

    def test_default_config_structure(self):
        """测试默认配置结构."""
        config = create_default_config()
        assert isinstance(config, A2APluginConfig)
        assert len(config.peers) >= 0
        assert config.server is not None
        assert config.server.enabled is True

    def test_default_config_server_port(self):
        """测试默认 Server 端口."""
        config = create_default_config()
        assert config.server.port == 18802

    def test_default_config_has_runtime(self):
        """测试默认配置包含 runtime 配置块."""
        config = create_default_config()
        assert config.runtime is not None
        assert isinstance(config.runtime, A2ARuntimeConfig)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
