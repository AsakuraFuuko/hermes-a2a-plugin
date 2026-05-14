#!/usr/bin/env python3
"""A2A Plugin — Configuration Validator.

Validates and loads plugin configuration with schema validation.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional
from dataclasses import asdict

import yaml

from .types import (
    A2APluginConfig,
    PeerConfig,
    PeerAuthConfig,
    ServerConfig,
    A2ARuntimeConfig,
    ResilienceConfig,
    CircuitBreakerConfig,
    HealthCheckConfig,
    RetryConfig,
    TaskRecoveryPolicyConfig,
    RoutingConfig,
    RoutingRule,
    RoutingMatch,
    RoutingTarget,
    StorageConfig,
    ObservabilityConfig,
    AuditLogConfig,
    MetricsConfig,
    create_default_config,
)


class ConfigError(Exception):
    """Configuration error."""

    pass


class ConfigValidator:
    """Validates and loads A2A plugin configuration."""

    def __init__(self, config_path: Optional[Path] = None):
        """Initialize validator.

        Args:
            config_path: Path to configuration file. If None, uses default.
        """
        self.config_path = config_path or self._get_default_config_path()

    def _get_default_config_path(self) -> Path:
        """Get default configuration path."""
        from .utils import get_hermes_home_path

        return get_hermes_home_path() / "plugins" / "a2a" / "config.yaml"

    def load_config(self) -> A2APluginConfig:
        """Load and validate configuration.

        Returns:
            Validated A2APluginConfig instance

        Raises:
            ConfigError: If configuration is invalid
        """
        if not self.config_path.exists():
            # Return default config if file doesn't exist
            return create_default_config()

        try:
            raw_config = yaml.safe_load(self.config_path.read_text())
        except yaml.YAMLError as e:
            raise ConfigError(f"YAML parse error: {e}")

        if raw_config is None:
            return create_default_config()

        return self._parse_config(raw_config)

    def _parse_config(self, raw: Dict[str, Any]) -> A2APluginConfig:
        """Parse raw configuration dict into A2APluginConfig.

        Args:
            raw: Raw configuration dictionary

        Returns:
            Validated A2APluginConfig instance
        """
        config = A2APluginConfig()

        # Parse enabled
        config.enabled = raw.get("enabled", True)

        # Parse peers
        if "peers" in raw:
            config.peers = self._parse_peers(raw["peers"])

        # Parse server
        if "server" in raw:
            config.server = self._parse_server(raw["server"])

        # Parse independent A2A runtime
        if "runtime" in raw:
            config.runtime = self._parse_runtime(raw["runtime"])

        # Parse resilience
        if "resilience" in raw:
            config.resilience = self._parse_resilience(raw["resilience"])

        # Parse routing
        if "routing" in raw:
            config.routing = self._parse_routing(raw["routing"])

        # Parse storage
        if "storage" in raw:
            config.storage = self._parse_storage(raw["storage"])

        # Parse observability
        if "observability" in raw:
            config.observability = self._parse_observability(raw["observability"])

        # Validate final config
        self._validate_config(config)

        return config

    def _parse_peers(self, raw: Any) -> List[PeerConfig]:
        """Parse peers configuration."""
        if not isinstance(raw, list):
            raise ConfigError("'peers' must be a list")

        peers = []
        for i, item in enumerate(raw):
            if not isinstance(item, dict):
                raise ConfigError(f"Peer {i}: must be a dictionary")

            # Validate required fields
            if "name" not in item:
                raise ConfigError(f"Peer {i}: missing required field 'name'")
            if "url" not in item:
                raise ConfigError(f"Peer {i}: missing required field 'url'")

            # Validate URL format
            url = item["url"]
            if not url.startswith(("http://", "https://")):
                raise ConfigError(f"Peer {i}: URL must start with http:// or https://")

            # Parse auth
            auth = None
            if "auth" in item:
                auth_raw = item["auth"]
                if isinstance(auth_raw, dict):
                    auth = PeerAuthConfig(
                        type=auth_raw.get("type", "bearer"),
                        token=auth_raw.get("token", ""),
                    )

            peer = PeerConfig(
                name=item["name"],
                url=url,
                auth=auth,
                token_env=item.get("token_env", "A2A_DEFAULT_TOKEN"),
                capabilities=item.get("capabilities", []),
            )
            peers.append(peer)

        return peers

    def _parse_server(self, raw: Dict[str, Any]) -> ServerConfig:
        """Parse server configuration."""
        port = raw.get("port", 18802)
        if not (1024 <= port <= 65535):
            raise ConfigError(f"Port must be between 1024 and 65535, got {port}")

        return ServerConfig(
            enabled=raw.get("enabled", True),
            port=port,
            host=raw.get("host", "0.0.0.0"),
            token_env=raw.get("token_env", "HERMES_A2A_TOKEN"),
            timeout=raw.get("timeout", 120),
        )

    def _parse_runtime(self, raw: Dict[str, Any]) -> A2ARuntimeConfig:
        """Parse independent A2A runtime configuration."""
        if not isinstance(raw, dict):
            raise ConfigError("'runtime' must be a dictionary")

        return A2ARuntimeConfig(
            provider=raw.get("provider"),
            model=raw.get("model"),
            api_key_env=raw.get("api_key_env"),
            base_url=raw.get("base_url"),
            api_mode=raw.get("api_mode"),
        )

    def _parse_resilience(self, raw: Dict[str, Any]) -> ResilienceConfig:
        """Parse resilience configuration."""
        cb_raw = raw.get("circuit_breaker", {})
        hc_raw = raw.get("health_check", {})
        retry_raw = raw.get("retry", {})
        recovery_raw = raw.get("task_recovery", {})

        return ResilienceConfig(
            circuit_breaker=CircuitBreakerConfig(
                enabled=cb_raw.get("enabled", True),
                failure_threshold=cb_raw.get("failure_threshold", 5),
                reset_timeout_ms=cb_raw.get("reset_timeout_ms", 60000),
                soft_threshold=cb_raw.get("soft_threshold", 3),
                desensitized_capacity=cb_raw.get("desensitized_capacity", 0.5),
                recovery_rate_constant=cb_raw.get("recovery_rate_constant", 0.1),
            ),
            health_check=HealthCheckConfig(
                enabled=hc_raw.get("enabled", True),
                interval_ms=hc_raw.get("interval_ms", 30000),
                timeout_ms=hc_raw.get("timeout_ms", 5000),
            ),
            retry=RetryConfig(
                enabled=retry_raw.get("enabled", True),
                max_retries=retry_raw.get("max_retries", 3),
                base_delay_ms=retry_raw.get("base_delay_ms", 1000),
                max_delay_ms=retry_raw.get("max_delay_ms", 10000),
            ),
            task_recovery=TaskRecoveryPolicyConfig(
                enabled=recovery_raw.get("enabled", True),
                recovery_dir=recovery_raw.get("recovery_dir", "~/.hermes/plugins/a2a/recovery"),
                save_interval_seconds=recovery_raw.get("save_interval_seconds", 10.0),
                max_age_hours=recovery_raw.get("max_age_hours", 24.0),
                auto_recovery=recovery_raw.get("auto_recovery", True),
            ),
        )

    def _parse_routing(self, raw: Dict[str, Any]) -> RoutingConfig:
        """Parse routing configuration."""
        rules = []
        if "rules" in raw:
            rules = self._parse_routing_rules(raw["rules"])

        affinity = None
        if "affinity" in raw and isinstance(raw["affinity"], dict):
            affinity_raw = raw["affinity"]
            affinity = {
                "hill_coefficient": affinity_raw.get("hill_coefficient", 1.0),
                "kd": affinity_raw.get("kd", 0.5),
                "weights": affinity_raw.get("weights", {}),
            }

        return RoutingConfig(
            default_peer=raw.get("default_peer", ""),
            rules=rules,
            affinity=affinity,
        )

    def _parse_routing_rules(self, raw: List[Any]) -> List[RoutingRule]:
        """Parse routing rules."""
        rules = []
        for i, item in enumerate(raw):
            if not isinstance(item, dict):
                raise ConfigError(f"Routing rule {i}: must be a dictionary")

            if "name" not in item:
                raise ConfigError(f"Routing rule {i}: missing required field 'name'")

            match_raw = item.get("match", {})
            target_raw = item.get("target", {})

            if "peer" not in target_raw:
                raise ConfigError(
                    f"Routing rule {i}: target missing required field 'peer'"
                )

            rule = RoutingRule(
                name=item["name"],
                match=RoutingMatch(
                    pattern=match_raw.get("pattern"),
                    tags=match_raw.get("tags", []),
                    skills=match_raw.get("skills", []),
                ),
                target=RoutingTarget(
                    peer=target_raw["peer"],
                    agent_id=target_raw.get("agent_id"),
                ),
                priority=item.get("priority", 0),
            )
            rules.append(rule)

        return rules

    def _parse_storage(self, raw: Dict[str, Any]) -> StorageConfig:
        """Parse storage configuration."""
        return StorageConfig(
            tasks_dir=raw.get("tasks_dir", "~/.hermes/a2a-tasks"),
            task_ttl_hours=raw.get("task_ttl_hours", 24),
            cleanup_interval_minutes=raw.get("cleanup_interval_minutes", 60),
        )

    def _parse_observability(self, raw: Dict[str, Any]) -> ObservabilityConfig:
        """Parse observability configuration."""
        audit_raw = raw.get("audit_log", {})
        metrics_raw = raw.get("metrics", {})

        return ObservabilityConfig(
            audit_log=AuditLogConfig(
                enabled=audit_raw.get("enabled", False),
                path=audit_raw.get("path", "~/.hermes/logs/a2a-audit.jsonl"),
                max_size_mb=audit_raw.get("max_size_mb", 10),
            ),
            metrics=MetricsConfig(
                enabled=metrics_raw.get("enabled", False),
                path=metrics_raw.get("path", "/a2a/metrics"),
                auth=metrics_raw.get("auth", "none"),
            ),
        )

    def _validate_config(self, config: A2APluginConfig) -> None:
        """Validate final configuration.

        Args:
            config: A2APluginConfig instance to validate

        Raises:
            ConfigError: If configuration is invalid
        """
        # Check for duplicate peer names
        peer_names = [p.name for p in config.peers]
        duplicates = {name for name in peer_names if peer_names.count(name) > 1}
        if duplicates:
            raise ConfigError(f"Duplicate peer names: {duplicates}")

        # Validate routing rules reference existing peers
        if config.routing:
            peer_names_set = set(peer_names)
            for rule in config.routing.rules:
                if rule.target.peer and rule.target.peer not in peer_names_set:
                    raise ConfigError(
                        f"Routing rule '{rule.name}' references unknown peer: {rule.target.peer}"
                    )

        # Validate resilience config
        if config.resilience.circuit_breaker.enabled:
            cb = config.resilience.circuit_breaker
            if (
                cb.soft_threshold is not None
                and cb.soft_threshold >= cb.failure_threshold
            ):
                raise ConfigError(
                    f"soft_threshold ({cb.soft_threshold}) must be < failure_threshold ({cb.failure_threshold})"
                )


def load_config(config_path: Optional[Path] = None) -> A2APluginConfig:
    """Load and validate A2A plugin configuration.

    Args:
        config_path: Optional path to configuration file

    Returns:
        Validated A2APluginConfig instance

    Raises:
        ConfigError: If configuration is invalid
    """
    validator = ConfigValidator(config_path)
    return validator.load_config()


def save_config(config: A2APluginConfig, config_path: Optional[Path] = None) -> None:
    """Save configuration to YAML file.

    Args:
        config: A2APluginConfig instance to save
        config_path: Optional path to save to. If None, uses default.
    """
    if config_path is None:
        from .utils import get_hermes_home_path

        config_path = get_hermes_home_path() / "plugins" / "a2a" / "config.yaml"

    # Convert dataclass to dict
    config_dict = asdict(config)

    # Write YAML
    config_path.parent.mkdir(parents=True, exist_ok=True)
    with open(config_path, "w") as f:
        yaml.safe_dump(
            config_dict,
            f,
            default_flow_style=False,
            sort_keys=False,
            allow_unicode=True,
        )
