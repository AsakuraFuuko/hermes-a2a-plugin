#!/usr/bin/env python3
"""A2A Plugin — Type Definitions.

Unified type definitions for the A2A plugin.
"""

from dataclasses import dataclass, field
from typing import List, Optional, Literal, Dict


# ---------------------------------------------------------------------------
# Type Aliases
# ---------------------------------------------------------------------------

# Circuit breaker states (inspired by receptor desensitization)
CircuitState = Literal["closed", "desensitized", "open", "recovering"]

# Health check status
HealthStatus = Literal["healthy", "unhealthy", "unknown"]

# Authentication type
AuthType = Literal["bearer", "apiKey"]


# ---------------------------------------------------------------------------
# Peer Configuration
# ---------------------------------------------------------------------------


@dataclass
class PeerAuthConfig:
    """Peer authentication configuration."""

    type: AuthType = "bearer"
    token: str = ""


@dataclass
class PeerConfig:
    """A2A Peer configuration."""

    name: str = ""
    url: str = ""
    auth: Optional[PeerAuthConfig] = None
    token_env: str = "A2A_DEFAULT_TOKEN"
    capabilities: List[str] = field(default_factory=list)

    def __post_init__(self):
        if self.auth is None and self.token_env:
            self.auth = PeerAuthConfig(type="bearer", token="")


# ---------------------------------------------------------------------------
# Server Configuration
# ---------------------------------------------------------------------------


@dataclass
class ServerConfig:
    """A2A Server configuration."""

    enabled: bool = True
    port: int = 18802
    host: str = "0.0.0.0"
    token_env: str = "HERMES_A2A_TOKEN"
    timeout: int = 120

    def __post_init__(self):
        # Validate port range
        if not (1024 <= self.port <= 65535):
            raise ValueError(f"Port must be between 1024 and 65535, got {self.port}")


# ---------------------------------------------------------------------------
# Resilience Configuration
# ---------------------------------------------------------------------------


@dataclass
class CircuitBreakerConfig:
    """Circuit breaker configuration (bio-inspired)."""

    enabled: bool = True
    failure_threshold: int = 5
    reset_timeout_ms: int = 60000
    soft_threshold: Optional[int] = 3  # Triggers DESENSITIZED state
    desensitized_capacity: float = 0.5  # Traffic fraction in DESENSITIZED
    recovery_rate_constant: Optional[float] = 0.1  # Exponential recovery rate k


@dataclass
class HealthCheckConfig:
    """Health check configuration."""

    enabled: bool = True
    interval_ms: int = 30000
    timeout_ms: int = 5000


@dataclass
class RetryConfig:
    """Retry configuration with exponential backoff."""

    enabled: bool = True
    max_retries: int = 3
    base_delay_ms: int = 1000
    max_delay_ms: int = 10000


@dataclass
class TaskRecoveryPolicyConfig:
    """Task recovery configuration used by the A2A server runtime."""

    enabled: bool = True
    recovery_dir: str = "~/.hermes/plugins/a2a/recovery"
    save_interval_seconds: float = 10.0
    max_age_hours: float = 24.0
    auto_recovery: bool = True


@dataclass
class ResilienceConfig:
    """Combined resilience configuration."""

    circuit_breaker: CircuitBreakerConfig = field(default_factory=CircuitBreakerConfig)
    health_check: HealthCheckConfig = field(default_factory=HealthCheckConfig)
    retry: RetryConfig = field(default_factory=RetryConfig)
    task_recovery: TaskRecoveryPolicyConfig = field(default_factory=TaskRecoveryPolicyConfig)


# ---------------------------------------------------------------------------
# Routing Configuration
# ---------------------------------------------------------------------------


@dataclass
class RoutingMatch:
    """Routing rule match criteria."""

    pattern: Optional[str] = None  # Regex pattern
    tags: List[str] = field(default_factory=list)
    skills: List[str] = field(default_factory=list)


@dataclass
class RoutingTarget:
    """Routing rule target."""

    peer: str = ""
    agent_id: Optional[str] = None


@dataclass
class RoutingRule:
    """Routing rule definition."""

    name: str = ""
    match: RoutingMatch = field(default_factory=RoutingMatch)
    target: RoutingTarget = field(default_factory=RoutingTarget)
    priority: int = 0  # Higher = checked first


@dataclass
class AffinityConfig:
    """Bio-inspired Hill equation affinity scoring."""

    hill_coefficient: float = 1.0  # n: 1=linear, >1=threshold, <1=dispersive
    kd: float = 0.5  # Half-saturation constant
    weights: Dict[str, float] = field(
        default_factory=lambda: {
            "skills": 0.4,
            "tags": 0.3,
            "pattern": 0.2,
            "success_rate": 0.1,
        }
    )


@dataclass
class RoutingConfig:
    """Routing configuration."""

    default_peer: str = ""
    rules: List[RoutingRule] = field(default_factory=list)
    affinity: Optional[AffinityConfig] = None


# ---------------------------------------------------------------------------
# Storage Configuration
# ---------------------------------------------------------------------------


@dataclass
class StorageConfig:
    """Task storage configuration."""

    tasks_dir: str = "~/.hermes/a2a-tasks"
    task_ttl_hours: int = 24
    cleanup_interval_minutes: int = 60


# ---------------------------------------------------------------------------
# Observability Configuration
# ---------------------------------------------------------------------------


@dataclass
class AuditLogConfig:
    """Audit log configuration."""

    enabled: bool = False
    path: str = "~/.hermes/logs/a2a-audit.jsonl"
    max_size_mb: int = 10


@dataclass
class MetricsConfig:
    """Metrics configuration."""

    enabled: bool = False
    path: str = "/a2a/metrics"
    auth: AuthType = "none"


@dataclass
class ObservabilityConfig:
    """Combined observability configuration."""

    audit_log: AuditLogConfig = field(default_factory=AuditLogConfig)
    metrics: MetricsConfig = field(default_factory=MetricsConfig)


# ---------------------------------------------------------------------------
# Runtime Configuration
# ---------------------------------------------------------------------------


@dataclass
class A2ARuntimeConfig:
    """Independent runtime model selection for the A2A server."""

    provider: Optional[str] = None
    model: Optional[str] = None
    api_key_env: Optional[str] = None
    base_url: Optional[str] = None
    api_mode: Optional[str] = None


# ---------------------------------------------------------------------------
# Plugin Configuration
# ---------------------------------------------------------------------------


@dataclass
class A2APluginConfig:
    """Main A2A plugin configuration."""

    enabled: bool = True
    peers: List[PeerConfig] = field(default_factory=list)
    server: Optional[ServerConfig] = None
    runtime: Optional[A2ARuntimeConfig] = None
    resilience: ResilienceConfig = field(default_factory=ResilienceConfig)
    routing: Optional[RoutingConfig] = None
    storage: StorageConfig = field(default_factory=StorageConfig)
    observability: ObservabilityConfig = field(default_factory=ObservabilityConfig)

    def __post_init__(self):
        if self.server is None:
            self.server = ServerConfig()
        if self.runtime is None:
            self.runtime = A2ARuntimeConfig()
        if self.routing is None:
            self.routing = RoutingConfig()


# ---------------------------------------------------------------------------
# Runtime State
# ---------------------------------------------------------------------------


@dataclass
class PeerState:
    """Runtime peer state."""

    health: HealthStatus = "unknown"
    circuit: CircuitState = "closed"
    consecutive_failures: int = 0
    last_failure_at: Optional[float] = None
    last_check_at: Optional[float] = None
    recovering_since: Optional[float] = None


@dataclass
class CircuitBreakerState:
    """Circuit breaker runtime state."""

    state: CircuitState = "closed"
    consecutive_failures: int = 0
    last_failure_at: Optional[float] = None
    recovering_since: Optional[float] = None
    capacity_counter: int = 0  # For deterministic capacity-based throttling


# ---------------------------------------------------------------------------
# Default Configurations
# ---------------------------------------------------------------------------


def create_default_config() -> A2APluginConfig:
    """Create default plugin configuration."""
    return A2APluginConfig(
        enabled=True,
        peers=[
            PeerConfig(
                name="example-agent",
                url="http://127.0.0.1:18800",
                token_env="A2A_DEFAULT_TOKEN",
                capabilities=["memory-core", "multi-agent-routing"],
            ),
        ],
        server=ServerConfig(
            enabled=True,
            port=18802,
            host="0.0.0.0",
            token_env="HERMES_A2A_TOKEN",
            timeout=120,
        ),
        resilience=ResilienceConfig(
            circuit_breaker=CircuitBreakerConfig(
                enabled=True,
                failure_threshold=5,
                reset_timeout_ms=60000,
                soft_threshold=3,
                desensitized_capacity=0.5,
                recovery_rate_constant=0.1,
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
                max_delay_ms=10000,
            ),
            task_recovery=TaskRecoveryPolicyConfig(
                enabled=True,
                recovery_dir="~/.hermes/plugins/a2a/recovery",
                save_interval_seconds=10.0,
                max_age_hours=24.0,
                auto_recovery=True,
            ),
        ),
        storage=StorageConfig(
            tasks_dir="~/.hermes/a2a-tasks",
            task_ttl_hours=24,
            cleanup_interval_minutes=60,
        ),
        observability=ObservabilityConfig(
            audit_log=AuditLogConfig(enabled=False),
            metrics=MetricsConfig(enabled=False),
        ),
        runtime=A2ARuntimeConfig(),
    )
