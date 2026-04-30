"""Tests for storage.peers module."""

import pytest
from pathlib import Path
import sys


# 必须在导入 a2a 模块前设置 HERMES_HOME
@pytest.fixture(autouse=True)
def setup_hermes_home(tmp_path, monkeypatch):
    """自动设置 HERMES_HOME 环境变量."""
    hermes_home = tmp_path / ".hermes"
    hermes_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    yield hermes_home


sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.storage.peers import (
    get_config_path,
    load_peers_config,
    save_peers_config,
    get_peer_by_name,
    add_peer,
    remove_peer,
)


class TestPeersConfigPath:
    """配置路径测试."""

    def test_config_path_format(self, setup_hermes_home):
        """测试配置路径格式."""
        path = get_config_path()
        assert str(path).endswith(".hermes/plugins/a2a/config.yaml")


class TestLoadPeersConfig:
    """加载配置测试."""

    def test_load_empty_config(self, setup_hermes_home):
        """测试加载空配置."""
        config = load_peers_config()
        assert "peers" in config
        assert len(config["peers"]) == 0

    def test_load_existing_config(self, setup_hermes_home):
        """测试加载已有配置."""
        config_file = setup_hermes_home / "plugins" / "a2a" / "config.yaml"
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text(
            """
peers:
  - name: test1
    url: http://test1.com
  - name: test2
    url: http://test2.com
""".strip()
        )

        config = load_peers_config()
        assert len(config["peers"]) == 2
        assert config["peers"][0]["name"] == "test1"


class TestSavePeersConfig:
    """保存配置测试."""

    def test_save_config(self, setup_hermes_home):
        """测试保存配置."""
        config = {"peers": [{"name": "test", "url": "http://test.com"}]}
        save_peers_config(config)

        config_file = setup_hermes_home / "plugins" / "a2a" / "config.yaml"
        assert config_file.exists()

        loaded = load_peers_config()
        assert len(loaded["peers"]) == 1


class TestGetPeerByName:
    """查询 Peer 测试."""

    def test_get_existing_peer(self, setup_hermes_home):
        """测试查询存在的 Peer."""
        save_peers_config(
            {
                "peers": [
                    {"name": "example-agent", "url": "http://127.0.0.1:18800"},
                    {"name": "hermes", "url": "http://127.0.0.1:18802"},
                ]
            }
        )

        peer = get_peer_by_name("example-agent")
        assert peer is not None
        assert peer["url"] == "http://127.0.0.1:18800"

    def test_get_case_insensitive(self, setup_hermes_home):
        """测试大小写不敏感查询."""
        save_peers_config({"peers": [{"name": "Example-Agent", "url": "http://test.com"}]})

        peer = get_peer_by_name("example-agent")
        assert peer is not None

    def test_get_nonexistent_peer(self, setup_hermes_home):
        """测试查询不存在的 Peer."""
        peer = get_peer_by_name("nonexistent")
        assert peer is None


class TestAddPeer:
    """添加 Peer 测试."""

    def test_add_new_peer(self, setup_hermes_home):
        """测试添加新 Peer."""
        peer = {"name": "test", "url": "http://test.com"}
        result = add_peer(peer)

        assert result is True

        peers = load_peers_config()["peers"]
        assert len(peers) == 1
        assert peers[0]["name"] == "test"

    def test_add_duplicate_peer(self, setup_hermes_home):
        """测试添加重复 Peer."""
        add_peer({"name": "test", "url": "http://test1.com"})

        result = add_peer({"name": "test", "url": "http://test2.com"})

        assert result is False

        peers = load_peers_config()["peers"]
        assert len(peers) == 1


class TestRemovePeer:
    """移除 Peer 测试."""

    def test_remove_existing_peer(self, setup_hermes_home):
        """测试移除存在的 Peer."""
        add_peer({"name": "test", "url": "http://test.com"})

        result = remove_peer("test")

        assert result is True

        peers = load_peers_config()["peers"]
        assert len(peers) == 0

    def test_remove_nonexistent_peer(self, setup_hermes_home):
        """测试移除不存在的 Peer."""
        result = remove_peer("nonexistent")
        assert result is False

    def test_remove_case_insensitive(self, setup_hermes_home):
        """测试大小写不敏感移除."""
        add_peer({"name": "Test", "url": "http://test.com"})
        result = remove_peer("test")
        assert result is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
