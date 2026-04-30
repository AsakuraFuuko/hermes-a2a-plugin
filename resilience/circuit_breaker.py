#!/usr/bin/env python3
"""A2A Circuit Breaker — Bio-inspired four-state circuit breaker.

Implements a bio-inspired circuit breaker pattern based on receptor
desensitization theory (Bhalla & Bhatt, 2007).

States:
  CLOSED → DESENSITIZED → OPEN → RECOVERING → CLOSED

Reference:
  Bhalla, U.S. & Bhatt, D.K. (2007) "Receptor desensitization produces
  complex dose-response" BMC Syst Biol 1:54.
"""

import logging
import math
import time
from dataclasses import dataclass
from typing import Callable, Generic, Literal, Optional, TypeVar

logger = logging.getLogger("a2a-plugin.resilience.circuit-breaker")

# Type aliases
CircuitState = Literal["closed", "desensitized", "open", "recovering"]

T = TypeVar("T")


@dataclass
class CircuitBreakerConfig:
    """Circuit breaker configuration (bio-inspired)."""

    enabled: bool = True
    failure_threshold: int = 5  # Hard threshold → OPEN
    reset_timeout_ms: int = 60000  # 60 seconds
    soft_threshold: Optional[int] = 3  # Soft threshold → DESENSITIZED
    desensitized_capacity: float = 0.5  # 50% traffic in DESENSITIZED
    recovery_rate_constant: Optional[float] = 0.1  # Exponential recovery rate k


@dataclass
class CircuitBreakerState:
    """Circuit breaker runtime state."""

    state: CircuitState = "closed"
    consecutive_failures: int = 0
    last_failure_at: Optional[float] = None  # milliseconds
    recovering_since: Optional[float] = None  # milliseconds
    capacity_counter: int = 0  # For deterministic capacity-based throttling


class CircuitOpenError(Exception):
    """Raised when circuit breaker is open and request is rejected."""

    pass


class CircuitBreaker(Generic[T]):
    """
    Four-state circuit breaker inspired by biological receptor desensitization.

    State Transitions:
        CLOSED ──(soft_threshold failures)──> DESENSITIZED
        DESENSITIZED ──(failure_threshold failures)──> OPEN
        OPEN ──(reset_timeout)──> RECOVERING
        RECOVERING ──(success)──> CLOSED
        RECOVERING ──(failure)──> OPEN

    In DESENSITIZED state, only a fraction of requests are allowed through
    (controlled by desensitized_capacity).

    In RECOVERING state, the capacity gradually increases following an
    exponential curve: capacity(t) = 1 - exp(-k * t)

    Attributes:
        config: Circuit breaker configuration
        state: Current circuit breaker state
    """

    def __init__(self, config: Optional[CircuitBreakerConfig] = None):
        """Initialize circuit breaker.

        Args:
            config: Configuration. Uses defaults if not provided.
        """
        self.config = config or CircuitBreakerConfig()
        self.state = CircuitBreakerState()
        logger.debug(
            "CircuitBreaker initialized (threshold=%d, soft=%s, timeout=%dms)",
            self.config.failure_threshold,
            self.config.soft_threshold,
            self.config.reset_timeout_ms,
        )

    def call(self, func: Callable[[], T], peer_name: str = "") -> T:
        """Execute a protected function call.

        Args:
            func: Function to execute
            peer_name: Peer name for logging

        Returns:
            Result of the function

        Raises:
            CircuitOpenError: If circuit is not available
            Exception: Any exception from the function
        """
        if not self.is_available():
            raise CircuitOpenError(
                f"Circuit breaker {self.state.state} for peer '{peer_name}'"
            )

        try:
            result = func()
            self.record_success()
            return result
        except Exception as e:
            self.record_failure()
            raise

    def is_available(self) -> bool:
        """Check if circuit breaker allows requests.

        Returns:
            True if requests are allowed, False otherwise
        """
        state = self.state.state

        if state == "closed":
            return True

        if state == "desensitized":
            return self._check_capacity(self.config.desensitized_capacity)

        if state == "open":
            # Check if cooldown period has passed → transition to RECOVERING
            if self._time_since_failure() >= self.config.reset_timeout_ms:
                self._transition_to_recovering()
                return True
            return False

        # recovering state
        if self.config.recovery_rate_constant is not None:
            elapsed = self._time_in_recovering()
            capacity = self._compute_recovery_capacity(elapsed)

            if capacity >= 0.99:  # Recovery complete
                self._close_circuit("recovery complete")
                return True

            return self._check_capacity(capacity)
        else:
            # Single-probe mode (traditional half-open)
            if self.state.recovering_since is None:
                self.state.recovering_since = time.time() * 1000
                return True
            return False

    def record_success(self):
        """Record a successful call."""
        prev_state = self.state.state
        self.state.consecutive_failures = 0
        self.state.recovering_since = None

        if self.state.state != "closed":
            self.state.state = "closed"
            logger.info("Circuit closed (was %s)", prev_state)

    def record_failure(self):
        """Record a failed call."""
        self.state.consecutive_failures += 1
        self.state.last_failure_at = time.time() * 1000

        # RECOVERING state failure → back to OPEN
        if self.state.state == "recovering":
            self.state.state = "open"
            self.state.recovering_since = None
            logger.warning(
                "Circuit opened (recovery failed, failures=%d)",
                self.state.consecutive_failures,
            )
            return

        # DESENSITIZED state → check hard threshold
        if self.state.state == "desensitized":
            if self.state.consecutive_failures >= self.config.failure_threshold:
                self.state.state = "open"
                logger.warning(
                    "Circuit opened (threshold reached from desensitized)"
                )
            return

        # CLOSED state → check soft threshold, then hard threshold
        if self.state.state == "closed":
            soft = self.config.soft_threshold
            if (
                soft is not None
                and soft < self.config.failure_threshold
                and soft <= self.state.consecutive_failures
                < self.config.failure_threshold
            ):
                self.state.state = "desensitized"
                self.state.capacity_counter = 0
                logger.warning(
                    "Circuit desensitized (failures=%d)",
                    self.state.consecutive_failures,
                )
                return

            if self.state.consecutive_failures >= self.config.failure_threshold:
                self.state.state = "open"
                logger.warning(
                    "Circuit opened (threshold reached, failures=%d)",
                    self.state.consecutive_failures,
                )

    def _check_capacity(self, capacity: float) -> bool:
        """Deterministic capacity check (round-robin).

        Args:
            capacity: Fraction of requests to allow (0.0 to 1.0)

        Returns:
            True if this request should be allowed
        """
        if capacity >= 1:
            return True
        if capacity <= 0:
            return False

        self.state.capacity_counter += 1
        allow_count = round(capacity * 10)
        return (self.state.capacity_counter % 10) < allow_count

    def _time_since_failure(self) -> float:
        """Get time since last failure in milliseconds.

        Returns:
            Time in milliseconds, or infinity if no failures
        """
        if self.state.last_failure_at is None:
            return float("inf")
        return (time.time() * 1000) - self.state.last_failure_at

    def _time_in_recovering(self) -> float:
        """Get time spent in RECOVERING state in milliseconds.

        Returns:
            Time in milliseconds
        """
        if self.state.recovering_since is None:
            return 0
        return (time.time() * 1000) - self.state.recovering_since

    def _compute_recovery_capacity(self, elapsed_ms: float) -> float:
        """Compute recovery capacity using exponential curve.

        Formula: capacity(t) = 1 - exp(-k * t)

        Args:
            elapsed_ms: Time elapsed in recovery (milliseconds)

        Returns:
            Capacity fraction (0.0 to 1.0)
        """
        if elapsed_ms <= 0:
            return 0
        k = self.config.recovery_rate_constant or 0.1
        return 1 - math.exp(-k * (elapsed_ms / 1000))

    def _transition_to_recovering(self):
        """Transition to RECOVERING state."""
        self.state.state = "recovering"
        self.state.recovering_since = time.time() * 1000
        self.state.capacity_counter = 0
        logger.info("Circuit recovering")

    def _close_circuit(self, reason: str):
        """Close the circuit (return to CLOSED state).

        Args:
            reason: Reason for closing (for logging)
        """
        prev_state = self.state.state
        self.state.state = "closed"
        self.state.consecutive_failures = 0
        self.state.recovering_since = None
        logger.info("Circuit closed (%s, was %s)", reason, prev_state)

    def get_state(self) -> dict:
        """Get current state as dictionary.

        Returns:
            Dictionary with state information
        """
        return {
            "state": self.state.state,
            "consecutive_failures": self.state.consecutive_failures,
            "last_failure_at": self.state.last_failure_at,
            "recovering_since": self.state.recovering_since,
            "enabled": self.config.enabled,
            "failure_threshold": self.config.failure_threshold,
            "soft_threshold": self.config.soft_threshold,
            "reset_timeout_ms": self.config.reset_timeout_ms,
        }

    def reset(self):
        """Manually reset the circuit breaker to CLOSED state."""
        prev_state = self.state.state
        self.state.state = "closed"
        self.state.consecutive_failures = 0
        self.state.last_failure_at = None
        self.state.recovering_since = None
        self.state.capacity_counter = 0
        logger.info("Circuit breaker manually reset (was %s)", prev_state)


# -------------------------------------------------------------------------
# Circuit Breaker Manager for multiple peers
# -------------------------------------------------------------------------


class CircuitBreakerManager:
    """Manages circuit breakers for multiple peers."""

    def __init__(self, config: Optional[CircuitBreakerConfig] = None):
        """Initialize manager.

        Args:
            config: Default configuration for all circuit breakers
        """
        self.config = config or CircuitBreakerConfig()
        self._breakers: dict[str, CircuitBreaker] = {}

    def get_breaker(self, peer_name: str) -> CircuitBreaker:
        """Get or create circuit breaker for a peer.

        Args:
            peer_name: Peer identifier

        Returns:
            Circuit breaker instance for the peer
        """
        if peer_name not in self._breakers:
            self._breakers[peer_name] = CircuitBreaker(self.config)
            logger.debug("Created circuit breaker for peer: %s", peer_name)
        return self._breakers[peer_name]

    def is_available(self, peer_name: str) -> bool:
        """Check if a peer is available (circuit allows requests).

        Args:
            peer_name: Peer identifier

        Returns:
            True if requests are allowed
        """
        if not self.config.enabled:
            return True
        breaker = self.get_breaker(peer_name)
        return breaker.is_available()

    def record_success(self, peer_name: str):
        """Record successful call for a peer.

        Args:
            peer_name: Peer identifier
        """
        if not self.config.enabled:
            return
        breaker = self.get_breaker(peer_name)
        breaker.record_success()

    def record_failure(self, peer_name: str):
        """Record failed call for a peer.

        Args:
            peer_name: Peer identifier
        """
        if not self.config.enabled:
            return
        breaker = self.get_breaker(peer_name)
        breaker.record_failure()

    def get_all_states(self) -> dict[str, dict]:
        """Get states of all circuit breakers.

        Returns:
            Dictionary mapping peer names to state dictionaries
        """
        return {name: breaker.get_state() for name, breaker in self._breakers.items()}

    def reset(self, peer_name: Optional[str] = None):
        """Reset circuit breaker(s).

        Args:
            peer_name: Specific peer to reset, or None for all
        """
        if peer_name:
            if peer_name in self._breakers:
                self._breakers[peer_name].reset()
        else:
            for breaker in self._breakers.values():
                breaker.reset()

    def get_summary(self) -> dict:
        """Get circuit breaker summary.

        Returns:
            Summary dictionary
        """
        total = len(self._breakers)
        closed = sum(
            1 for b in self._breakers.values() if b.state.state == "closed"
        )
        open_count = sum(
            1 for b in self._breakers.values() if b.state.state == "open"
        )
        desensitized = sum(
            1 for b in self._breakers.values() if b.state.state == "desensitized"
        )
        recovering = sum(
            1 for b in self._breakers.values() if b.state.state == "recovering"
        )

        return {
            "enabled": self.config.enabled,
            "total_peers": total,
            "closed": closed,
            "open": open_count,
            "desensitized": desensitized,
            "recovering": recovering,
            "peers": self.get_all_states(),
        }


# -------------------------------------------------------------------------
# Factory functions
# -------------------------------------------------------------------------


def create_circuit_breaker_manager_from_env() -> Optional[CircuitBreakerManager]:
    """Create circuit breaker manager from environment variables.

    Returns:
        CircuitBreakerManager or None if disabled
    """
    import os

    enabled = (
        os.environ.get("A2A_CIRCUIT_BREAKER_ENABLED", "true").lower() == "true"
    )

    if not enabled:
        logger.info("Circuit breaker disabled via A2A_CIRCUIT_BREAKER_ENABLED=false")
        return None

    failure_threshold = int(os.environ.get("A2A_CB_FAILURE_THRESHOLD", "5"))
    reset_timeout_ms = int(os.environ.get("A2A_CB_RESET_TIMEOUT_MS", "60000"))
    soft_threshold_raw = os.environ.get("A2A_CB_SOFT_THRESHOLD", "3")
    soft_threshold = int(soft_threshold_raw) if soft_threshold_raw else None
    desensitized_capacity = float(
        os.environ.get("A2A_CB_DESENSITIZED_CAPACITY", "0.5")
    )
    recovery_rate = float(os.environ.get("A2A_CB_RECOVERY_RATE", "0.1"))

    config = CircuitBreakerConfig(
        enabled=enabled,
        failure_threshold=failure_threshold,
        reset_timeout_ms=reset_timeout_ms,
        soft_threshold=soft_threshold,
        desensitized_capacity=desensitized_capacity,
        recovery_rate_constant=recovery_rate,
    )

    logger.info(
        "Circuit breaker enabled (threshold=%d, soft=%s, timeout=%dms)",
        failure_threshold,
        soft_threshold,
        reset_timeout_ms,
    )

    return CircuitBreakerManager(config)
