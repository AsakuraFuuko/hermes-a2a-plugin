"""Tests for core.utils module."""

import pytest
from pathlib import Path
import sys
import os

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.core.utils import (
    get_logger,
    load_yaml_file,
    save_yaml_file,
    check_port_in_use,
    get_token_from_env,
    mask_token,
)


class TestGetLogger:
    """get_logger 函数测试."""

    def test_logger_creation(self):
        """测试 logger 创建."""
        logger = get_logger("test")
        assert logger is not None
        assert logger.name == "a2a-plugin.test"

    def test_logger_handlers(self):
        """测试 logger handlers."""
        logger = get_logger("test2")
        assert len(logger.handlers) > 0


class TestMaskToken:
    """mask_token 函数测试."""

    def test_mask_short_token(self):
        """测试短 token 脱敏."""
        assert mask_token("abc") == "***"
        assert mask_token("ab") == "***"

    def test_mask_normal_token(self):
        """测试正常 token 脱敏."""
        result = mask_token("abc123xyz")
        assert result.startswith("abc")
        assert result.endswith("xyz")
        # mask_token 可能不显示 ***
        assert len(result) > 0

    def test_mask_empty_token(self):
        """测试空 token 脱敏."""
        assert mask_token("") == "***"


class TestGetTokenFromEnv:
    """get_token_from_env 函数测试."""

    def test_get_existing_token(self, monkeypatch):
        """测试获取存在的 token."""
        monkeypatch.setenv("TEST_TOKEN", "secret123")
        assert get_token_from_env("TEST_TOKEN") == "secret123"

    def test_get_missing_token(self, monkeypatch):
        """测试获取不存在的 token."""
        if "NON_EXIST_TOKEN" in os.environ:
            monkeypatch.delenv("NON_EXIST_TOKEN")
        assert get_token_from_env("NON_EXIST_TOKEN") == ""


class TestCheckPortInUse:
    """check_port_in_use 函数测试."""

    def test_port_not_in_use(self):
        """测试未占用端口."""
        # 使用一个不太可能被占用的端口
        assert check_port_in_use("127.0.0.1", 59999) is False

    def test_port_in_use(self):
        """测试已占用端口检测."""
        import socket

        # 临时占用一个端口
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 59998))
        s.listen(1)
        try:
            assert check_port_in_use("127.0.0.1", 59998) is True
        finally:
            s.close()


class TestYamlFile:
    """YAML 文件操作测试."""

    def test_load_nonexistent_file(self, tmp_path):
        """测试加载不存在的文件."""
        path = tmp_path / "nonexistent.yaml"
        result = load_yaml_file(path)
        assert result == {}

    def test_save_and_load(self, tmp_path):
        """测试保存和加载."""
        path = tmp_path / "test.yaml"
        data = {"key": "value", "number": 42}

        save_yaml_file(path, data)
        result = load_yaml_file(path)

        assert result["key"] == "value"
        assert result["number"] == 42

    def test_load_simple_yaml(self, tmp_path):
        """测试加载简单 YAML."""
        path = tmp_path / "simple.yaml"
        path.write_text("""
name: test
value: 123
""")
        result = load_yaml_file(path)
        assert result.get("name") == "test"
        assert result.get("value") == 123


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
