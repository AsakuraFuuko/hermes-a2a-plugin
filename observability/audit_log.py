#!/usr/bin/env python3
"""A2A Audit Log — Structured JSONL logging for A2A requests.

Provides structured audit logging for all A2A requests and responses,
useful for debugging, compliance, and usage analysis.

Format: JSONL (JSON Lines) - one JSON object per line
"""

import json
import logging
import os
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Literal
from threading import Lock
from collections import deque

logger = logging.getLogger("a2a-plugin.observability.audit-log")


# ---------------------------------------------------------------------------
# Event Types
# ---------------------------------------------------------------------------


EventType = Literal[
    "request.received",
    "request.completed",
    "request.failed",
    "request.timeout",
    "peer.call.initiated",
    "peer.call.completed",
    "peer.call.failed",
    "circuit_breaker.opened",
    "circuit_breaker.closed",
    "circuit_breaker.recovered",
    "health_check.completed",
    "health_check.failed",
    "task.created",
    "task.updated",
    "task.completed",
    "task.cancelled",
]


@dataclass
class AuditEvent:
    """Base audit event structure."""

    event_type: EventType
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    request_id: Optional[str] = None
    peer_name: Optional[str] = None
    method: Optional[str] = None
    status: Optional[str] = None
    duration_ms: Optional[float] = None
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    # Connection info
    client_ip: Optional[str] = None
    user_agent: Optional[str] = None

    # Request/Response (optional, can be disabled for privacy)
    request_body: Optional[Dict[str, Any]] = None
    response_body: Optional[Dict[str, Any]] = None

    # Token usage (if available)
    tokens_input: Optional[int] = None
    tokens_output: Optional[int] = None

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return asdict(self)

    def to_json(self) -> str:
        """Convert to JSON string."""
        return json.dumps(self.to_dict(), separators=(",", ":"))


# ---------------------------------------------------------------------------
# Audit Logger
# ---------------------------------------------------------------------------


class AuditLogger:
    """
    Structured audit logger for A2A requests.

    Writes events in JSONL format (one JSON object per line) for easy
    parsing and analysis.

    Features:
        - Thread-safe writes
        - Automatic file rotation
        - Configurable log level (what to log)
        - Privacy controls (redact sensitive data)

    Example:
        logger = AuditLogger("~/.hermes/logs/a2a-audit.jsonl")
        logger.log_request("message/send", {"message": {...}}, request_id="req-123")
        logger.log_response("req-123", {"result": {...}}, duration_ms=150.5)
    """

    def __init__(
        self,
        path: str,
        max_size_mb: int = 10,
        max_backups: int = 3,
        log_level: str = "info",
        redact_tokens: bool = True,
        include_bodies: bool = True,
    ):
        """Initialize audit logger.

        Args:
            path: Path to audit log file
            max_size_mb: Maximum file size before rotation
            max_backups: Number of backup files to keep
            log_level: Minimum event level to log (debug/info/warning/error)
            redact_tokens: Whether to redact bearer tokens from logs
            include_bodies: Whether to include request/response bodies
        """
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)

        self.max_size_bytes = max_size_mb * 1024 * 1024
        self.max_backups = max_backups
        self.log_level = log_level
        self.redact_tokens = redact_tokens
        self.include_bodies = include_bodies

        self._lock = Lock()
        self._buffer: deque = deque(maxlen=100)  # In-memory buffer for recent events

        logger.info(
            "AuditLogger initialized: path=%s, max_size=%dMB, redact=%s",
            self.path,
            max_size_mb,
            redact_tokens,
        )

    def _should_log(self, event_type: str) -> bool:
        """Check if event should be logged based on level."""
        # Map event types to levels
        level_map = {
            "debug": ["request.received", "request.completed"],
            "info": [
                "peer.call.initiated",
                "peer.call.completed",
                "task.created",
                "task.completed",
            ],
            "warning": [
                "request.timeout",
                "peer.call.failed",
                "circuit_breaker.opened",
                "health_check.failed",
            ],
            "error": [
                "request.failed",
                "request.error",
                "circuit_breaker.error",
                "task.cancelled",
            ],
        }

        # Get level for this event
        event_level = "info"
        for level, events in level_map.items():
            if event_type in events:
                event_level = level
                break

        # Compare with configured level
        level_order = {"debug": 0, "info": 1, "warning": 2, "error": 3}
        return level_order.get(event_level, 1) >= level_order.get(self.log_level, 1)

    def _rotate_if_needed(self):
        """Rotate log file if it exceeds max size."""
        if not self.path.exists():
            return

        try:
            size = self.path.stat().st_size
            if size >= self.max_size_bytes:
                self._rotate()
        except Exception as e:
            logger.warning("Failed to check log size: %s", e)

    def _rotate(self):
        """Rotate log files."""
        try:
            # Remove oldest backup
            oldest = Path(f"{self.path}.{self.max_backups}")
            if oldest.exists():
                oldest.unlink()

            # Shift existing backups
            for i in range(self.max_backups - 1, 0, -1):
                src = Path(f"{self.path}.{i}")
                dst = Path(f"{self.path}.{i + 1}")
                if src.exists():
                    src.rename(dst)

            # Move current to .1
            if self.path.exists():
                self.path.rename(Path(f"{self.path}.1"))

            logger.info("Rotated audit log")

        except Exception as e:
            logger.warning("Failed to rotate log: %s", e)

    def _redact_sensitive(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Redact sensitive information from data."""
        if not self.redact_tokens:
            return data

        # Create a copy to avoid modifying original
        data = json.loads(json.dumps(data))

        # Redact tokens
        if isinstance(data, dict):
            for key in ["Authorization", "authorization", "token", "api_key", "apikey"]:
                if key in data and data[key]:
                    data[key] = "***REDACTED***"

            # Redact in nested structures
            if "headers" in data:
                headers = data["headers"]
                if isinstance(headers, dict):
                    for key in ["Authorization", "authorization"]:
                        if key in headers:
                            headers[key] = "***REDACTED***"

        return data

    def log(self, event: AuditEvent):
        """Log an audit event.

        Args:
            event: Audit event to log
        """
        if not self._should_log(event.event_type):
            return

        with self._lock:
            try:
                # Rotate if needed
                self._rotate_if_needed()

                # Prepare event data
                event_dict = event.to_dict()

                # Redact sensitive data
                if self.redact_tokens:
                    if event_dict.get("request_body"):
                        event_dict["request_body"] = self._redact_sensitive(
                            event_dict["request_body"]
                        )
                    if event_dict.get("response_body"):
                        event_dict["response_body"] = self._redact_sensitive(
                            event_dict["response_body"]
                        )

                # Remove bodies if disabled
                if not self.include_bodies:
                    event_dict.pop("request_body", None)
                    event_dict.pop("response_body", None)

                # Write to file
                with self.path.open("a") as f:
                    f.write(json.dumps(event_dict, separators=(",", ":")) + "\n")

                # Add to buffer
                self._buffer.append(event_dict)

            except Exception as e:
                logger.error("Failed to write audit log: %s", e)

    def log_request(
        self,
        method: str,
        request_body: dict,
        request_id: str = None,
        peer_name: str = None,
        client_ip: str = None,
        user_agent: str = None,
    ):
        """Log incoming request.

        Args:
            method: A2A method name (e.g., "message/send")
            request_body: Request JSON-RPC body
            request_id: Request ID
            peer_name: Peer name if applicable
            client_ip: Client IP address
            user_agent: Client user agent
        """
        event = AuditEvent(
            event_type="request.received",
            request_id=request_id,
            peer_name=peer_name,
            method=method,
            client_ip=client_ip,
            user_agent=user_agent,
            request_body=request_body if self.include_bodies else None,
        )
        self.log(event)

    def log_response(
        self,
        request_id: str,
        response_body: dict,
        duration_ms: float,
        status: str = "success",
        tokens_input: int = None,
        tokens_output: int = None,
    ):
        """Log completed response.

        Args:
            request_id: Original request ID
            response_body: Response JSON-RPC body
            duration_ms: Request duration in milliseconds
            status: Response status (success/error/timeout)
            tokens_input: Input tokens used
            tokens_output: Output tokens generated
        """
        event_type = "request.completed" if status == "success" else "request.failed"

        event = AuditEvent(
            event_type=event_type,
            request_id=request_id,
            status=status,
            duration_ms=duration_ms,
            response_body=response_body if self.include_bodies else None,
            tokens_input=tokens_input,
            tokens_output=tokens_output,
        )
        self.log(event)

    def log_peer_call(
        self,
        peer_name: str,
        method: str,
        request_body: dict,
        status: str = "initiated",
        response_body: dict = None,
        duration_ms: float = None,
        error: str = None,
    ):
        """Log peer-to-peer call.

        Args:
            peer_name: Target peer name
            method: A2A method name
            request_body: Request body
            status: initiated/completed/failed
            response_body: Response body (if completed)
            duration_ms: Call duration
            error: Error message (if failed)
        """
        event_type_map = {
            "initiated": "peer.call.initiated",
            "completed": "peer.call.completed",
            "failed": "peer.call.failed",
        }

        event = AuditEvent(
            event_type=event_type_map.get(status, "peer.call.initiated"),
            peer_name=peer_name,
            method=method,
            status=status,
            duration_ms=duration_ms,
            error=error,
            request_body=request_body if self.include_bodies else None,
            response_body=response_body if self.include_bodies else None,
        )
        self.log(event)

    def log_circuit_breaker(
        self,
        peer_name: str,
        action: str,
        details: dict = None,
    ):
        """Log circuit breaker state change.

        Args:
            peer_name: Peer name
            action: opened/closed/recovered
            details: Additional details
        """
        event_type_map = {
            "opened": "circuit_breaker.opened",
            "closed": "circuit_breaker.closed",
            "recovered": "circuit_breaker.recovered",
        }

        event = AuditEvent(
            event_type=event_type_map.get(action, "circuit_breaker.opened"),
            peer_name=peer_name,
            status=action,
            metadata=details or {},
        )
        self.log(event)

    def log_health_check(
        self,
        peer_name: str,
        healthy: bool,
        response_time_ms: float = None,
        error: str = None,
    ):
        """Log health check result.

        Args:
            peer_name: Peer name
            healthy: Whether peer is healthy
            response_time_ms: Response time in milliseconds
            error: Error message (if unhealthy)
        """
        event = AuditEvent(
            event_type="health_check.completed" if healthy else "health_check.failed",
            peer_name=peer_name,
            status="healthy" if healthy else "unhealthy",
            duration_ms=response_time_ms,
            error=error,
        )
        self.log(event)

    def get_recent_events(self, limit: int = 10) -> List[dict]:
        """Get recent events from memory buffer.

        Args:
            limit: Number of events to return

        Returns:
            List of recent event dictionaries
        """
        return list(self._buffer)[-limit:]

    def get_stats(self) -> dict:
        """Get audit log statistics.

        Returns:
            Statistics dictionary
        """
        try:
            if not self.path.exists():
                return {"total_lines": 0, "size_bytes": 0}

            # Count lines
            with self.path.open("r") as f:
                total_lines = sum(1 for _ in f)

            return {
                "total_lines": total_lines,
                "size_bytes": self.path.stat().st_size,
                "size_mb": round(self.path.stat().st_size / 1024 / 1024, 2),
                "buffer_size": len(self._buffer),
            }
        except Exception as e:
            logger.warning("Failed to get audit log stats: %s", e)
            return {"error": str(e)}


# ---------------------------------------------------------------------------
# Global Singleton
# ---------------------------------------------------------------------------

_audit_logger: Optional[AuditLogger] = None


def _build_audit_logger_from_config(config: Any) -> Optional[AuditLogger]:
    """Build audit logger from plugin config-like object."""
    enabled = bool(getattr(config, "enabled", False))
    if not enabled:
        logger.info("Audit logging disabled via plugin config")
        return None

    path = getattr(config, "path", "~/.hermes/logs/a2a-audit.jsonl")
    max_size_mb = int(getattr(config, "max_size_mb", 10))
    log_level = str(getattr(config, "log_level", os.environ.get("A2A_AUDIT_LOG_LEVEL", "info")))
    redact_tokens = bool(
        getattr(
            config,
            "redact_tokens",
            os.environ.get("A2A_AUDIT_LOG_REDACT", "true").lower() == "true",
        )
    )
    include_bodies = bool(
        getattr(
            config,
            "include_bodies",
            os.environ.get("A2A_AUDIT_LOG_BODIES", "false").lower() == "true",
        )
    )

    return AuditLogger(
        path=path,
        max_size_mb=max_size_mb,
        log_level=log_level,
        redact_tokens=redact_tokens,
        include_bodies=include_bodies,
    )



def get_audit_logger(config: Any = None, force_recreate: bool = False) -> Optional[AuditLogger]:
    """Get or create the global audit logger.

    Returns:
        AuditLogger instance or None if disabled
    """
    global _audit_logger

    if force_recreate:
        _audit_logger = None

    if _audit_logger is not None:
        return _audit_logger

    if config is not None:
        _audit_logger = _build_audit_logger_from_config(config)
        return _audit_logger

    # Check if enabled via environment
    enabled = os.environ.get("A2A_AUDIT_LOG_ENABLED", "false").lower() == "true"

    if not enabled:
        logger.info("Audit logging disabled via A2A_AUDIT_LOG_ENABLED=false")
        return None

    # Get configuration from environment
    path = os.environ.get("A2A_AUDIT_LOG_PATH", "~/.hermes/logs/a2a-audit.jsonl")
    max_size_mb = int(os.environ.get("A2A_AUDIT_LOG_MAX_SIZE_MB", "10"))
    log_level = os.environ.get("A2A_AUDIT_LOG_LEVEL", "info")
    redact_tokens = os.environ.get("A2A_AUDIT_LOG_REDACT", "true").lower() == "true"
    include_bodies = os.environ.get("A2A_AUDIT_LOG_BODIES", "false").lower() == "true"

    _audit_logger = AuditLogger(
        path=path,
        max_size_mb=max_size_mb,
        log_level=log_level,
        redact_tokens=redact_tokens,
        include_bodies=include_bodies,
    )

    logger.info(
        "Audit logging enabled: path=%s, level=%s",
        _audit_logger.path,
        log_level,
    )

    return _audit_logger


# ---------------------------------------------------------------------------
# Context Manager for Request Timing
# ---------------------------------------------------------------------------


class AuditContext:
    """Context manager for auditing a request lifecycle."""

    def __init__(
        self,
        logger: AuditLogger,
        method: str,
        request_body: dict,
        request_id: str = None,
        peer_name: str = None,
    ):
        self.logger = logger
        self.method = method
        self.request_body = request_body
        self.request_id = request_id
        self.peer_name = peer_name
        self._start_time: Optional[float] = None

    def __enter__(self):
        self._start_time = time.time() * 1000
        self.logger.log_request(
            method=self.method,
            request_body=self.request_body,
            request_id=self.request_id,
            peer_name=self.peer_name,
        )
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        duration_ms = (time.time() * 1000) - self._start_time

        if exc_type is None:
            self.logger.log_response(
                request_id=self.request_id,
                response_body={"status": "success"},
                duration_ms=duration_ms,
                status="success",
            )
        else:
            self.logger.log_response(
                request_id=self.request_id,
                response_body={"error": str(exc_val)},
                duration_ms=duration_ms,
                status="error",
            )

        return False  # Don't suppress exceptions
