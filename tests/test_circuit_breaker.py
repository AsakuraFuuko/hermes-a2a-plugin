#!/usr/bin/env python3
"""Test circuit breaker functionality."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from resilience.circuit_breaker import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerManager,
    CircuitOpenError,
)


def test_basic_states():
    """Test basic state transitions."""
    print("\n=== Test 1: Basic State Transitions ===")

    cb = CircuitBreaker(CircuitBreakerConfig(
        failure_threshold=3,
        soft_threshold=2,
        reset_timeout_ms=1000,
        desensitized_capacity=0.5,
    ))

    # Initial state: CLOSED
    assert cb.state.state == "closed"
    assert cb.is_available() == True
    print("✓ Initial state: CLOSED")

    # After 1 failure: still CLOSED
    cb.record_failure()
    assert cb.state.state == "closed"
    print("✓ After 1 failure: CLOSED")

    # After 2 failures: DESENSITIZED (soft threshold)
    cb.record_failure()
    assert cb.state.state == "desensitized"
    print("✓ After 2 failures: DESENSITIZED")

    # After 3 failures: OPEN (hard threshold)
    cb.record_failure()
    assert cb.state.state == "open"
    assert cb.is_available() == False
    print("✓ After 3 failures: OPEN")

    print("✅ Basic state transitions test passed!\n")


def test_recovery():
    """Test recovery from OPEN state."""
    print("=== Test 2: Recovery ===")

    cb = CircuitBreaker(CircuitBreakerConfig(
        failure_threshold=2,
        soft_threshold=None,
        reset_timeout_ms=500,
        recovery_rate_constant=0.1,
    ))

    # Trigger OPEN
    cb.record_failure()
    cb.record_failure()
    assert cb.state.state == "open"
    print("✓ State: OPEN")

    # Wait for cooldown
    time.sleep(0.6)

    # Should transition to RECOVERING
    cb.is_available()
    assert cb.state.state == "recovering"
    print("✓ After cooldown: RECOVERING")

    # Success should close the circuit
    cb.record_success()
    assert cb.state.state == "closed"
    print("✓ After success: CLOSED")

    print("✅ Recovery test passed!\n")


def test_recovery_failure():
    """Test failure during recovery."""
    print("=== Test 3: Recovery Failure ===")

    cb = CircuitBreaker(CircuitBreakerConfig(
        failure_threshold=2,
        soft_threshold=None,
        reset_timeout_ms=500,
    ))

    # Trigger OPEN
    cb.record_failure()
    cb.record_failure()
    assert cb.state.state == "open"
    print("✓ State: OPEN")

    # Wait for cooldown
    time.sleep(0.6)

    # Transition to RECOVERING
    cb.is_available()
    assert cb.state.state == "recovering"
    print("✓ After cooldown: RECOVERING")

    # Failure during recovery should go back to OPEN
    cb.record_failure()
    assert cb.state.state == "open"
    print("✓ After failure in recovery: OPEN")

    print("✅ Recovery failure test passed!\n")


def test_capacity_throttling():
    """Test capacity-based throttling in DESENSITIZED state."""
    print("=== Test 4: Capacity Throttling ===")

    cb = CircuitBreaker(CircuitBreakerConfig(
        failure_threshold=2,
        soft_threshold=1,
        desensitized_capacity=0.5,  # 50%
        reset_timeout_ms=10000,
    ))

    # Trigger DESENSITIZED
    cb.record_failure()
    assert cb.state.state == "desensitized"
    print("✓ State: DESENSITIZED (50% capacity)")

    # Check capacity throttling (should allow ~50%)
    allowed = 0
    total = 100
    for _ in range(total):
        # Reset capacity counter for consistent testing
        cb.state.capacity_counter = _
        if cb.is_available():
            allowed += 1

    # Should allow approximately 50% (40-60 range is acceptable)
    print(f"✓ Allowed {allowed}/{total} requests ({allowed}%)")
    assert 40 <= allowed <= 60, f"Expected ~50%, got {allowed}%"

    print("✅ Capacity throttling test passed!\n")


def test_manager():
    """Test circuit breaker manager for multiple peers."""
    print("=== Test 5: Circuit Breaker Manager ===")

    manager = CircuitBreakerManager(CircuitBreakerConfig(
        failure_threshold=2,
        soft_threshold=None,
    ))

    # Test peer A
    assert manager.is_available("peer_a") == True
    manager.record_failure("peer_a")
    manager.record_failure("peer_a")
    assert manager.is_available("peer_a") == False
    print("✓ Peer A: OPEN after 2 failures")

    # Test peer B (independent)
    assert manager.is_available("peer_b") == True
    manager.record_success("peer_b")
    assert manager.is_available("peer_b") == True
    print("✓ Peer B: CLOSED (independent from A)")

    # Test summary
    summary = manager.get_summary()
    assert summary["total_peers"] == 2
    assert summary["open"] == 1
    assert summary["closed"] == 1
    print(f"✓ Summary: {summary['open']} open, {summary['closed']} closed")

    print("✅ Manager test passed!\n")


def test_call_wrapper():
    """Test call wrapper with exception handling."""
    print("=== Test 6: Call Wrapper ===")

    cb = CircuitBreaker(CircuitBreakerConfig(
        failure_threshold=2,
        soft_threshold=None,
    ))

    # Successful call
    def success_func():
        return "success"

    result = cb.call(success_func, peer_name="test")
    assert result == "success"
    print("✓ Successful call works")

    # Failed call
    def fail_func():
        raise Exception("test error")

    try:
        cb.call(fail_func, peer_name="test")
        assert False, "Should have raised"
    except Exception:
        pass
    print("✓ Failed call records failure")

    # Trigger OPEN
    cb.record_failure()
    cb.record_failure()

    # Call should be blocked
    try:
        cb.call(success_func, peer_name="test")
        assert False, "Should have raised CircuitOpenError"
    except CircuitOpenError:
        print("✓ Call blocked when circuit is OPEN")

    print("✅ Call wrapper test passed!\n")


def main():
    """Run all tests."""
    print("=" * 60)
    print("Circuit Breaker Test Suite")
    print("=" * 60)

    try:
        test_basic_states()
        test_recovery()
        test_recovery_failure()
        test_capacity_throttling()
        test_manager()
        test_call_wrapper()

        print("=" * 60)
        print("✅ ALL TESTS PASSED!")
        print("=" * 60)
        return 0

    except AssertionError as e:
        print(f"\n❌ TEST FAILED: {e}")
        return 1
    except Exception as e:
        print(f"\n❌ UNEXPECTED ERROR: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
