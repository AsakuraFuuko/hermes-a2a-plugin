"""A2A Resilience Module — Health checks, circuit breakers, and recovery."""

from .circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerManager,
    CircuitOpenError,
    create_circuit_breaker_manager_from_env,
)

from .health_check import (
    PeerHealthChecker,
    PeerHealthStatus,
    HealthCheckConfig,
    create_health_checker_from_env,
)

from .task_recovery import (
    TaskRecoveryManager,
    TaskCheckpoint,
    TaskRecoveryConfig,
    create_recovery_manager_from_env,
)

__all__ = [
    # Circuit Breaker
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitBreakerManager",
    "CircuitOpenError",
    "create_circuit_breaker_manager_from_env",
    "get_circuit_breaker_manager",
    # Health Check
    "PeerHealthChecker",
    "PeerHealthStatus",
    "HealthCheckConfig",
    "create_health_checker_from_env",
    # Task Recovery
    "TaskRecoveryManager",
    "TaskCheckpoint",
    "TaskRecoveryConfig",
    "create_recovery_manager_from_env",
]

# -------------------------------------------------------------------------
# Global singleton instances
# -------------------------------------------------------------------------

_circuit_breaker_manager = None


def get_circuit_breaker_manager() -> CircuitBreakerManager:
    """Get or create the global circuit breaker manager.
    
    Returns:
        CircuitBreakerManager instance (creates from env if not exists)
    """
    global _circuit_breaker_manager
    if _circuit_breaker_manager is None:
        _circuit_breaker_manager = create_circuit_breaker_manager_from_env()
    return _circuit_breaker_manager
