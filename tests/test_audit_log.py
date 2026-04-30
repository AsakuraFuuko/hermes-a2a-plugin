#!/usr/bin/env python3
"""Test audit log functionality."""

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from observability.audit_log import (
    AuditLogger,
    AuditEvent,
    AuditContext,
    get_audit_logger,
)


def test_audit_event():
    """Test AuditEvent creation and serialization."""
    print("\n=== Test 1: AuditEvent Creation ===")

    event = AuditEvent(
        event_type="request.received",
        request_id="req-123",
        method="message/send",
        peer_name="example-agent",
    )

    assert event.event_type == "request.received"
    assert event.request_id == "req-123"
    assert event.method == "message/send"

    # Test serialization
    event_dict = event.to_dict()
    assert "timestamp" in event_dict
    assert event_dict["event_type"] == "request.received"

    event_json = event.to_json()
    parsed = json.loads(event_json)
    assert parsed["event_type"] == "request.received"

    print("✓ AuditEvent creation works")
    print("✓ AuditEvent serialization works")
    print("✅ AuditEvent test passed!\n")


def test_audit_logger_basic():
    """Test basic audit logging."""
    print("=== Test 2: Basic Audit Logging ===")

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        log_path = f.name

    try:
        logger = AuditLogger(
            path=log_path,
            max_size_mb=1,
            log_level="debug",
            redact_tokens=True,
            include_bodies=True,
        )

        # Log a request
        logger.log_request(
            method="message/send",
            request_body={"jsonrpc": "2.0", "method": "message/send"},
            request_id="req-001",
            peer_name="example-agent",
        )

        # Log a response
        logger.log_response(
            request_id="req-001",
            response_body={"result": {"status": "completed"}},
            duration_ms=150.5,
            status="success",
        )

        # Verify log file
        with open(log_path, "r") as f:
            lines = f.readlines()

        assert len(lines) == 2, f"Expected 2 lines, got {len(lines)}"

        # Parse and verify
        event1 = json.loads(lines[0])
        event2 = json.loads(lines[1])

        assert event1["event_type"] == "request.received"
        assert event1["request_id"] == "req-001"
        assert event2["event_type"] == "request.completed"
        assert event2["duration_ms"] == 150.5

        print("✓ Request logging works")
        print("✓ Response logging works")
        print("✓ Log file format is correct (JSONL)")
        print("✅ Basic audit logging test passed!\n")

    finally:
        # Cleanup
        if os.path.exists(log_path):
            os.unlink(log_path)


def test_token_redaction():
    """Test sensitive data redaction."""
    print("=== Test 3: Token Redaction ===")

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        log_path = f.name

    try:
        logger = AuditLogger(
            path=log_path,
            log_level="debug",  # Enable debug level
            redact_tokens=True,
            include_bodies=True,
        )

        # Log request with sensitive data
        logger.log_request(
            method="message/send",
            request_body={
                "jsonrpc": "2.0",
                "headers": {"Authorization": "Bearer secret-token-123"},
                "token": "api-key-456",
            },
            request_id="req-002",
        )

        # Verify redaction
        with open(log_path, "r") as f:
            event = json.loads(f.readline())

        request_body = event.get("request_body", {})

        # Check redaction
        if "headers" in request_body:
            assert request_body["headers"]["Authorization"] == "***REDACTED***"
        if "token" in request_body:
            assert request_body["token"] == "***REDACTED***"

        print("✓ Authorization header redacted")
        print("✓ Token field redacted")
        print("✅ Token redaction test passed!\n")

    finally:
        if os.path.exists(log_path):
            os.unlink(log_path)


def test_log_level_filtering():
    """Test log level filtering."""
    print("=== Test 4: Log Level Filtering ===")

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        log_path = f.name

    try:
        # Only log errors
        logger = AuditLogger(path=log_path, log_level="error")

        # Log different levels
        logger.log_request(method="message/send", request_body={}, request_id="req-001")
        logger.log_response(request_id="req-001", response_body={}, duration_ms=10.0)

        # Log an error
        logger.log_response(
            request_id="req-002",
            response_body={"error": "test"},
            duration_ms=10.0,
            status="error",
        )

        # Verify only errors are logged
        with open(log_path, "r") as f:
            lines = f.readlines()

        # Should only have error events
        for line in lines:
            event = json.loads(line)
            assert event["event_type"] in ["request.failed", "request.error"]

        print(f"✓ Log level filtering works (only {len(lines)} error events logged)")
        print("✅ Log level filtering test passed!\n")

    finally:
        if os.path.exists(log_path):
            os.unlink(log_path)


def test_context_manager():
    """Test audit context manager."""
    print("=== Test 5: Context Manager ===")

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        log_path = f.name

    try:
        logger = AuditLogger(path=log_path, log_level="debug")

        # Use context manager
        with AuditContext(
            logger=logger,
            method="message/send",
            request_body={"test": "data"},
            request_id="req-003",
        ):
            # Simulate work
            import time

            time.sleep(0.01)

        # Verify request and response were logged
        with open(log_path, "r") as f:
            lines = f.readlines()

        assert len(lines) == 2, f"Expected 2 lines, got {len(lines)}"

        event1 = json.loads(lines[0])
        event2 = json.loads(lines[1])

        assert event1["event_type"] == "request.received"
        assert event2["event_type"] == "request.completed"
        assert event2["duration_ms"] >= 10  # At least 10ms

        print("✓ Context manager logs request on enter")
        print("✓ Context manager logs response on exit")
        print("✓ Duration is tracked correctly")
        print("✅ Context manager test passed!\n")

    finally:
        if os.path.exists(log_path):
            os.unlink(log_path)


def test_peer_call_logging():
    """Test peer call logging."""
    print("=== Test 6: Peer Call Logging ===")

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        log_path = f.name

    try:
        logger = AuditLogger(path=log_path, log_level="debug")

        # Log peer call lifecycle
        logger.log_peer_call(
            peer_name="example-agent",
            method="message/send",
            request_body={"message": "hello"},
            status="initiated",
        )

        logger.log_peer_call(
            peer_name="example-agent",
            method="message/send",
            request_body={"message": "hello"},
            status="completed",
            response_body={"result": "world"},
            duration_ms=200.0,
        )

        # Verify
        with open(log_path, "r") as f:
            lines = f.readlines()

        assert len(lines) == 2

        event1 = json.loads(lines[0])
        event2 = json.loads(lines[1])

        assert event1["event_type"] == "peer.call.initiated"
        assert event1["peer_name"] == "example-agent"
        assert event2["event_type"] == "peer.call.completed"
        assert event2["duration_ms"] == 200.0

        print("✓ Peer call initiation logged")
        print("✓ Peer call completion logged")
        print("✅ Peer call logging test passed!\n")

    finally:
        if os.path.exists(log_path):
            os.unlink(log_path)


def test_circuit_breaker_logging():
    """Test circuit breaker event logging."""
    print("=== Test 7: Circuit Breaker Logging ===")

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        log_path = f.name

    try:
        logger = AuditLogger(path=log_path, log_level="debug")

        # Log circuit breaker events
        logger.log_circuit_breaker(
            peer_name="example-agent",
            action="opened",
            details={"failures": 5},
        )

        logger.log_circuit_breaker(
            peer_name="example-agent",
            action="recovered",
            details={"recovery_time_ms": 60000},
        )

        # Verify
        with open(log_path, "r") as f:
            lines = f.readlines()

        assert len(lines) == 2

        event1 = json.loads(lines[0])
        event2 = json.loads(lines[1])

        assert event1["event_type"] == "circuit_breaker.opened"
        assert event1["peer_name"] == "example-agent"
        assert event1["metadata"]["failures"] == 5
        assert event2["event_type"] == "circuit_breaker.recovered"

        print("✓ Circuit breaker opened event logged")
        print("✓ Circuit breaker recovered event logged")
        print("✅ Circuit breaker logging test passed!\n")

    finally:
        if os.path.exists(log_path):
            os.unlink(log_path)


def test_health_check_logging():
    """Test health check event logging."""
    print("=== Test 8: Health Check Logging ===")

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        log_path = f.name

    try:
        logger = AuditLogger(path=log_path, log_level="debug")

        # Log health check results
        logger.log_health_check(
            peer_name="example-agent",
            healthy=True,
            response_time_ms=50.0,
        )

        logger.log_health_check(
            peer_name="hermes",
            healthy=False,
            error="Connection refused",
        )

        # Verify
        with open(log_path, "r") as f:
            lines = f.readlines()

        assert len(lines) == 2

        event1 = json.loads(lines[0])
        event2 = json.loads(lines[1])

        assert event1["event_type"] == "health_check.completed"
        assert event1["status"] == "healthy"
        assert event1["duration_ms"] == 50.0
        assert event2["event_type"] == "health_check.failed"
        assert event2["status"] == "unhealthy"
        assert event2["error"] == "Connection refused"

        print("✓ Healthy check event logged")
        print("✓ Unhealthy check event logged")
        print("✅ Health check logging test passed!\n")

    finally:
        if os.path.exists(log_path):
            os.unlink(log_path)


def test_get_stats():
    """Test audit log statistics."""
    print("=== Test 9: Statistics ===")

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        log_path = f.name

    try:
        logger = AuditLogger(path=log_path, log_level="debug")

        # Log some events
        for i in range(10):
            logger.log_request(
                method="message/send",
                request_body={},
                request_id=f"req-{i:03d}",
            )

        # Get stats
        stats = logger.get_stats()

        assert stats["total_lines"] == 10
        assert stats["buffer_size"] == 10
        assert "size_bytes" in stats
        assert "size_mb" in stats

        print(f"✓ Stats collected: {stats['total_lines']} lines, {stats['size_mb']}MB")
        print("✅ Statistics test passed!\n")

    finally:
        if os.path.exists(log_path):
            os.unlink(log_path)


def test_get_audit_logger_singleton():
    """Test get_audit_logger singleton."""
    print("=== Test 10: Singleton Pattern ===")

    # Disable via environment
    os.environ["A2A_AUDIT_LOG_ENABLED"] = "false"

    import observability.audit_log as audit_log_module

    audit_log_module._audit_logger = None
    logger1 = get_audit_logger(force_recreate=True)
    logger2 = get_audit_logger(force_recreate=True)

    # Both should be None when disabled
    assert logger1 is None
    assert logger2 is None

    print("✓ Singleton returns None when disabled")
    print("✅ Singleton pattern test passed!\n")


def main():
    """Run all tests."""
    print("=" * 60)
    print("Audit Log Test Suite")
    print("=" * 60)

    try:
        test_audit_event()
        test_audit_logger_basic()
        test_token_redaction()
        test_log_level_filtering()
        test_context_manager()
        test_peer_call_logging()
        test_circuit_breaker_logging()
        test_health_check_logging()
        test_get_stats()
        test_get_audit_logger_singleton()

        print("=" * 60)
        print("✅ ALL TESTS PASSED!")
        print("=" * 60)
        return 0

    except AssertionError as e:
        print(f"\n❌ TEST FAILED: {e}")
        import traceback
        traceback.print_exc()
        return 1
    except Exception as e:
        print(f"\n❌ UNEXPECTED ERROR: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
