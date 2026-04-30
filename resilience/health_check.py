#!/usr/bin/env python3
"""A2A Peer Health Check — Periodic health probing of configured peers."""

import asyncio
import logging
import os
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Any
from datetime import datetime

import httpx

logger = logging.getLogger("a2a-plugin.resilience.health-check")


@dataclass
class PeerHealthStatus:
    """Health status of a single peer."""

    name: str
    url: str
    endpoint: str
    is_healthy: bool = True
    last_check: float = 0.0
    response_time_ms: float = 0.0
    consecutive_failures: int = 0
    total_checks: int = 0
    successful_checks: int = 0
    last_error: Optional[str] = None
    last_success: Optional[float] = None

    @property
    def success_rate(self) -> float:
        """Calculate success rate as percentage."""
        if self.total_checks == 0:
            return 100.0
        return (self.successful_checks / self.total_checks) * 100

    @property
    def status(self) -> str:
        """Get human-readable status."""
        if self.is_healthy:
            return "healthy"
        elif self.consecutive_failures >= 3:
            return "unhealthy"
        else:
            return "degraded"

    def to_dict(self) -> dict:
        """Convert to dictionary for API responses."""
        return {
            "name": self.name,
            "url": self.url,
            "endpoint": self.endpoint,
            "is_healthy": self.is_healthy,
            "status": self.status,
            "last_check": datetime.fromtimestamp(self.last_check).isoformat()
            if self.last_check
            else None,
            "last_success": datetime.fromtimestamp(self.last_success).isoformat()
            if self.last_success
            else None,
            "response_time_ms": round(self.response_time_ms, 2),
            "consecutive_failures": self.consecutive_failures,
            "success_rate": round(self.success_rate, 2),
            "total_checks": self.total_checks,
            "last_error": self.last_error,
        }


@dataclass
class HealthCheckConfig:
    """Configuration for health checking."""

    enabled: bool = True
    interval_seconds: float = 30.0
    timeout_seconds: float = 5.0
    failure_threshold: int = 3
    recovery_threshold: int = 2
    agent_card_path: str = "/.well-known/agent-card.json"


class PeerHealthChecker:
    """
    Periodic health checker for A2A peers.

    Probes each peer's Agent Card endpoint at regular intervals
    and tracks health metrics.
    """

    def __init__(self, config: HealthCheckConfig):
        self.config = config
        self._peers: Dict[str, PeerHealthStatus] = {}
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._http_client: Optional[httpx.AsyncClient] = None
        logger.info(
            "PeerHealthChecker initialized (interval=%ds, timeout=%ds)",
            config.interval_seconds,
            config.timeout_seconds,
        )

    def register_peer(self, name: str, url: str) -> None:
        """Register a peer for health checking."""
        endpoint = f"{url.rstrip('/')}{self.config.agent_card_path}"
        self._peers[name] = PeerHealthStatus(
            name=name,
            url=url,
            endpoint=endpoint,
        )
        logger.debug("Registered peer for health check: %s → %s", name, endpoint)

    def unregister_peer(self, name: str) -> None:
        """Unregister a peer from health checking."""
        if name in self._peers:
            del self._peers[name]
            logger.debug("Unregistered peer from health check: %s", name)

    def get_peer_status(self, name: str) -> Optional[PeerHealthStatus]:
        """Get health status of a specific peer."""
        return self._peers.get(name)

    def get_all_statuses(self) -> Dict[str, PeerHealthStatus]:
        """Get health status of all peers."""
        return self._peers.copy()

    def get_healthy_peers(self) -> List[str]:
        """Get list of healthy peer names."""
        return [name for name, status in self._peers.items() if status.is_healthy]

    def get_unhealthy_peers(self) -> List[str]:
        """Get list of unhealthy peer names."""
        return [name for name, status in self._peers.items() if not status.is_healthy]

    async def _check_peer(self, status: PeerHealthStatus) -> None:
        """Check health of a single peer."""
        if not self._http_client:
            return

        status.total_checks += 1
        start_time = time.time()

        try:
            response = await self._http_client.get(
                status.endpoint,
                timeout=self.config.timeout_seconds,
            )

            elapsed_ms = (time.time() - start_time) * 1000
            status.response_time_ms = elapsed_ms
            status.last_check = time.time()

            if response.status_code == 200:
                # Success
                status.is_healthy = True
                status.consecutive_failures = 0
                status.successful_checks += 1
                status.last_success = time.time()
                status.last_error = None

                # Log only on recovery
                if status.total_checks > 1 and status.consecutive_failures == 0:
                    logger.debug(
                        "Peer %s is healthy (response_time=%.1fms)",
                        status.name,
                        elapsed_ms,
                    )
            else:
                # HTTP error
                self._record_failure(status, f"HTTP {response.status_code}")

        except httpx.TimeoutException:
            self._record_failure(status, f"Timeout ({self.config.timeout_seconds}s)")

        except httpx.ConnectError as e:
            self._record_failure(status, f"Connection failed: {str(e)[:50]}")

        except Exception as e:
            self._record_failure(status, f"Error: {str(e)[:50]}")

    def _record_failure(self, status: PeerHealthStatus, error: str) -> None:
        """Record a failed health check."""
        status.last_check = time.time()
        status.consecutive_failures += 1
        status.last_error = error
        status.is_healthy = False

        logger.warning(
            "Peer %s health check failed (%s) - failures=%d/%d",
            status.name,
            error,
            status.consecutive_failures,
            self.config.failure_threshold,
        )

    async def _run_loop(self) -> None:
        """Main health check loop."""
        self._http_client = httpx.AsyncClient(
            timeout=self.config.timeout_seconds,
            follow_redirects=True,
        )

        logger.info(
            "Peer health checker started (interval=%ds)", self.config.interval_seconds
        )

        while self._running:
            try:
                # Check all peers
                tasks = [self._check_peer(status) for status in self._peers.values()]

                if tasks:
                    await asyncio.gather(*tasks, return_exceptions=True)

                # Wait for next interval
                await asyncio.sleep(self.config.interval_seconds)

            except asyncio.CancelledError:
                logger.info("Peer health checker stopped")
                break

            except Exception as e:
                logger.exception("Error in health check loop: %s", e)
                await asyncio.sleep(self.config.interval_seconds)

        # Cleanup
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None

    def start(self) -> None:
        """Start the health checker."""
        if self._running:
            logger.warning("Peer health checker already running")
            return

        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info("Peer health checker starting...")

    def stop(self) -> None:
        """Stop the health checker."""
        if not self._running:
            return

        self._running = False
        if self._task:
            self._task.cancel()
            logger.info("Peer health checker stopping...")

    def get_summary(self) -> dict:
        """Get health check summary for API responses."""
        total = len(self._peers)
        healthy = len(self.get_healthy_peers())
        unhealthy = len(self.get_unhealthy_peers())

        return {
            "enabled": self.config.enabled,
            "total_peers": total,
            "healthy_peers": healthy,
            "unhealthy_peers": unhealthy,
            "health_rate": round((healthy / total * 100) if total > 0 else 100, 2),
            "check_interval_seconds": self.config.interval_seconds,
            "peers": {name: status.to_dict() for name, status in self._peers.items()},
        }


# -------------------------------------------------------------------------
# Factory functions
# -------------------------------------------------------------------------


def _coerce_health_check_config(config: Any) -> HealthCheckConfig:
    """Normalize plugin config objects into runtime HealthCheckConfig."""
    if isinstance(config, HealthCheckConfig):
        return config

    return HealthCheckConfig(
        enabled=bool(getattr(config, "enabled", True)),
        interval_seconds=float(getattr(config, "interval_ms", 30000)) / 1000.0,
        timeout_seconds=float(getattr(config, "timeout_ms", 5000)) / 1000.0,
        failure_threshold=int(getattr(config, "failure_threshold", 3)),
    )



def create_health_checker(config: Any = None) -> Optional[PeerHealthChecker]:
    """Create health checker preferring plugin config over environment variables."""
    if config is not None:
        normalized = _coerce_health_check_config(config)
        if not normalized.enabled:
            logger.info("Peer health check disabled via plugin config")
            return None
        logger.info(
            "Peer health check enabled from plugin config (interval=%ss, timeout=%ss)",
            normalized.interval_seconds,
            normalized.timeout_seconds,
        )
        return PeerHealthChecker(normalized)

    return create_health_checker_from_env()



def create_health_checker_from_env() -> Optional[PeerHealthChecker]:
    """Create health checker from environment variables."""
    enabled = os.environ.get("A2A_HEALTH_CHECK_ENABLED", "true").lower() == "true"

    if not enabled:
        logger.info("Peer health check disabled via A2A_HEALTH_CHECK_ENABLED=false")
        return None

    interval = float(os.environ.get("A2A_HEALTH_CHECK_INTERVAL", "30"))
    timeout = float(os.environ.get("A2A_HEALTH_CHECK_TIMEOUT", "5"))
    failure_threshold = int(os.environ.get("A2A_HEALTH_CHECK_FAILURE_THRESHOLD", "3"))

    config = HealthCheckConfig(
        enabled=enabled,
        interval_seconds=interval,
        timeout_seconds=timeout,
        failure_threshold=failure_threshold,
    )

    logger.info(
        "Peer health check enabled (interval=%ds, timeout=%ds, threshold=%d)",
        interval,
        timeout,
        failure_threshold,
    )

    return PeerHealthChecker(config)
