"""Tests for A2A runtime resolution helpers."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.core.runtime import resolve_runtime_settings, summarize_runtime_for_health
from a2a.core.types import A2ARuntimeConfig


def test_resolve_runtime_prefers_plugin_runtime_config():
    """插件 runtime 配置应优先于 Hermes 主模型配置。"""

    calls = {}

    def fake_resolver(*, requested, explicit_api_key, explicit_base_url):
        calls["requested"] = requested
        calls["explicit_api_key"] = explicit_api_key
        calls["explicit_base_url"] = explicit_base_url
        return {
            "provider": "openai-codex",
            "api_mode": "codex_responses",
            "base_url": "https://runtime.example/v1",
            "api_key": "secret",
            "source": "pool:openai-codex",
            "credential_pool": object(),
        }

    result = resolve_runtime_settings(
        main_model_cfg={"provider": "anthropic", "default": "claude-sonnet-4"},
        plugin_runtime_cfg=A2ARuntimeConfig(
            provider="openai-codex",
            model="gpt-5.4",
            base_url="https://runtime.example/v1",
            api_mode="codex_responses",
        ),
        resolver=fake_resolver,
        model_override="",
    )

    assert calls["requested"] == "openai-codex"
    assert calls["explicit_base_url"] == "https://runtime.example/v1"
    assert result["model"] == "openai-codex/gpt-5.4"
    assert result["config_source"] == "plugins.a2a.runtime"
    assert result["credential_source"] == "pool:openai-codex"
    assert result["credential_available"] is True


def test_resolve_runtime_prefers_env_override():
    """HERMES_A2A_MODEL override 应高于 plugin runtime 配置。"""

    def fake_resolver(*, requested, explicit_api_key, explicit_base_url):
        return {
            "provider": requested,
            "api_mode": "codex_responses",
            "base_url": explicit_base_url or "",
            "api_key": "secret",
            "source": "env",
            "credential_pool": None,
        }

    result = resolve_runtime_settings(
        main_model_cfg={"provider": "anthropic", "default": "claude-sonnet-4"},
        plugin_runtime_cfg=A2ARuntimeConfig(
            provider="openai-codex",
            model="gpt-5.4",
        ),
        resolver=fake_resolver,
        model_override="qwen-oauth/qwen3.5-plus",
    )

    assert result["provider"] == "qwen-oauth"
    assert result["model"] == "qwen-oauth/qwen3.5-plus"
    assert result["config_source"] == "env:HERMES_A2A_MODEL"


def test_summarize_runtime_for_health_exposes_debuggable_fields():
    """health 需要暴露真实 runtime 解析结果，便于排障。"""

    summary = summarize_runtime_for_health(
        {
            "provider": "openai-codex",
            "model": "openai-codex/gpt-5.4",
            "api_mode": "codex_responses",
            "base_url": "https://runtime.example/v1",
            "credential_source": "pool:openai-codex",
            "credential_available": True,
            "config_source": "plugins.a2a.runtime",
            "requested_provider": "openai-codex",
        }
    )

    assert summary == {
        "provider": "openai-codex",
        "model": "openai-codex/gpt-5.4",
        "api_mode": "codex_responses",
        "base_url": "https://runtime.example/v1",
        "credential_source": "pool:openai-codex",
        "credential_available": True,
        "config_source": "plugins.a2a.runtime",
        "requested_provider": "openai-codex",
    }


def test_resolve_runtime_inherits_main_model_api_key_for_custom_runtime():
    """Bare custom runtime must preserve model.api_key from the main profile."""

    calls = {}

    def fake_resolver(*, requested, explicit_api_key, explicit_base_url):
        calls["requested"] = requested
        calls["explicit_api_key"] = explicit_api_key
        calls["explicit_base_url"] = explicit_base_url
        return {
            "provider": requested,
            "api_mode": "chat_completions",
            "base_url": explicit_base_url or "",
            "api_key": explicit_api_key or "",
            "source": "direct-alias",
            "credential_pool": None,
        }

    result = resolve_runtime_settings(
        main_model_cfg={
            "provider": "custom",
            "default": "deepseek-v4-flash",
            "base_url": "http://localhost:8081/v1",
            "api_key": "profile-key",
            "api_mode": "chat_completions",
        },
        plugin_runtime_cfg=A2ARuntimeConfig(),
        resolver=fake_resolver,
        model_override="",
    )

    assert calls == {
        "requested": "custom",
        "explicit_api_key": "profile-key",
        "explicit_base_url": "http://localhost:8081/v1",
    }
    assert result["api_key"] == "profile-key"
