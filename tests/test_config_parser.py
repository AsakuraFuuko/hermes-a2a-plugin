"""Tests for config parser fields used by config-first runtime wiring."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.core.config import load_config


def test_load_config_parses_task_recovery_and_audit_log(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text(
        """
enabled: true
peers: []
server:
  enabled: true
  port: 18802
resilience:
  health_check:
    enabled: false
    interval_ms: 15000
    timeout_ms: 2500
  task_recovery:
    enabled: true
    recovery_dir: ~/.hermes/custom-recovery
    save_interval_seconds: 7
    max_age_hours: 48
    auto_recovery: false
observability:
  audit_log:
    enabled: true
    path: ~/.hermes/logs/custom-audit.jsonl
    max_size_mb: 42
""".strip()
    )

    config = load_config(config_file)

    assert config.resilience.health_check.enabled is False
    assert config.resilience.health_check.interval_ms == 15000
    assert config.resilience.task_recovery.enabled is True
    assert config.resilience.task_recovery.recovery_dir == "~/.hermes/custom-recovery"
    assert config.resilience.task_recovery.save_interval_seconds == 7
    assert config.resilience.task_recovery.max_age_hours == 48
    assert config.resilience.task_recovery.auto_recovery is False
    assert config.observability.audit_log.enabled is True
    assert config.observability.audit_log.path == "~/.hermes/logs/custom-audit.jsonl"
    assert config.observability.audit_log.max_size_mb == 42
