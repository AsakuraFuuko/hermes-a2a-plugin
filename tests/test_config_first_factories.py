"""Tests for config-first health/recovery/audit factories."""

from pathlib import Path
import logging
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.core.types import HealthCheckConfig as PluginHealthCheckConfig
from a2a.core.types import AuditLogConfig
from a2a.core.types import TaskRecoveryPolicyConfig
from resilience.health_check import create_health_checker, create_health_checker_from_env
from resilience.task_recovery import create_recovery_manager, create_recovery_manager_from_env
from observability import audit_log as audit_log_module


def test_create_health_checker_prefers_plugin_config(monkeypatch):
    """传入 plugin config 时，应优先使用配置而不是环境变量。"""
    monkeypatch.setenv("A2A_HEALTH_CHECK_ENABLED", "true")
    monkeypatch.setenv("A2A_HEALTH_CHECK_INTERVAL", "999")

    checker = create_health_checker(
        PluginHealthCheckConfig(enabled=False, interval_ms=12345, timeout_ms=6789)
    )

    assert checker is None


def test_create_health_checker_env_fallback(monkeypatch):
    """未传 config 时，仍兼容旧的环境变量路径。"""
    monkeypatch.setenv("A2A_HEALTH_CHECK_ENABLED", "true")
    monkeypatch.setenv("A2A_HEALTH_CHECK_INTERVAL", "45")
    monkeypatch.setenv("A2A_HEALTH_CHECK_TIMEOUT", "7")

    checker = create_health_checker_from_env()

    assert checker is not None
    assert checker.config.interval_seconds == 45
    assert checker.config.timeout_seconds == 7


def test_create_recovery_manager_prefers_plugin_config(monkeypatch, tmp_path):
    """task recovery 应优先使用 plugin config。"""
    monkeypatch.setenv("A2A_TASK_RECOVERY_ENABLED", "false")

    manager = create_recovery_manager(
        TaskRecoveryPolicyConfig(
            enabled=True,
            recovery_dir=str(tmp_path / "recovery"),
            save_interval_seconds=3.0,
            max_age_hours=12.0,
            auto_recovery=False,
        )
    )

    assert manager is not None
    assert manager.config.recovery_dir == str(tmp_path / "recovery")
    assert manager.config.save_interval_seconds == 3.0
    assert manager.config.auto_recovery is False


def test_create_recovery_manager_env_fallback(monkeypatch, tmp_path):
    """未传 config 时，task recovery 仍支持环境变量 fallback。"""
    monkeypatch.setenv("A2A_TASK_RECOVERY_ENABLED", "true")
    monkeypatch.setenv("A2A_TASK_RECOVERY_DIR", str(tmp_path / "env-recovery"))
    monkeypatch.setenv("A2A_TASK_RECOVERY_SAVE_INTERVAL", "17")

    manager = create_recovery_manager_from_env()

    assert manager is not None
    assert manager.config.recovery_dir == str(tmp_path / "env-recovery")
    assert manager.config.save_interval_seconds == 17.0


def test_recovery_manager_start_does_not_duplicate_started_log(caplog, tmp_path):
    """manager.start() 不应重复打印 started，server 负责那条总括日志。"""
    manager = create_recovery_manager(
        TaskRecoveryPolicyConfig(
            enabled=True,
            recovery_dir=str(tmp_path / "recovery"),
            save_interval_seconds=3.0,
            max_age_hours=12.0,
            auto_recovery=False,
        )
    )

    assert manager is not None

    with caplog.at_level(logging.INFO, logger="a2a-plugin.resilience.task-recovery"):
        import asyncio

        async def _run():
            manager.start()
            await asyncio.sleep(0)
            manager.stop()
            await asyncio.sleep(0)

        asyncio.run(_run())

    messages = [record.getMessage() for record in caplog.records]
    assert "Task recovery manager started" not in messages
    assert "Task recovery save loop started (interval=3s)" in messages


def test_get_audit_logger_prefers_plugin_config(monkeypatch, tmp_path):
    """audit logger 传入 config 时应优先于环境变量。"""
    monkeypatch.setenv("A2A_AUDIT_LOG_ENABLED", "false")
    audit_log_module._audit_logger = None

    logger = audit_log_module.get_audit_logger(
        config=AuditLogConfig(
            enabled=True,
            path=str(tmp_path / "a2a-audit.jsonl"),
            max_size_mb=5,
        ),
        force_recreate=True,
    )

    assert logger is not None
    assert str(logger.path) == str(tmp_path / "a2a-audit.jsonl")
    assert logger.max_size_bytes == 5 * 1024 * 1024


def test_get_audit_logger_env_fallback(monkeypatch, tmp_path):
    """未传 config 时，audit logger 仍兼容旧环境变量路径。"""
    monkeypatch.setenv("A2A_AUDIT_LOG_ENABLED", "true")
    monkeypatch.setenv("A2A_AUDIT_LOG_PATH", str(tmp_path / "env-audit.jsonl"))
    audit_log_module._audit_logger = None

    logger = audit_log_module.get_audit_logger(force_recreate=True)

    assert logger is not None
    assert str(logger.path) == str(tmp_path / "env-audit.jsonl")
