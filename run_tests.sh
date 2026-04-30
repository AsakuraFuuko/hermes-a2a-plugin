#!/bin/bash
# A2A Plugin Test Runner

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Activate a Hermes virtual environment when one is available.
for VENV_PATH in \
    "$SCRIPT_DIR/.venv/bin/activate" \
    "$SCRIPT_DIR/venv/bin/activate" \
    "$HOME/.hermes/hermes-agent/.venv/bin/activate" \
    "$HOME/.hermes/hermes-agent/venv/bin/activate"; do
    if [ -f "$VENV_PATH" ]; then
        # shellcheck source=/dev/null
        source "$VENV_PATH"
        break
    fi
done

# Set PYTHONPATH
export PYTHONPATH="$(dirname "$SCRIPT_DIR"):$PYTHONPATH"

echo "========================================"
echo "A2A Plugin Test Suite"
echo "========================================"
echo ""

# Run tests
if [ "$1" == "--coverage" ]; then
    echo "Running tests with coverage..."
    python -m pytest tests/ -v --cov=a2a --cov-report=html --cov-report=term
    echo ""
    echo "Coverage report: file://$SCRIPT_DIR/htmlcov/index.html"
elif [ "$1" == "--e2e" ]; then
    echo "Running end-to-end tests..."
    python -m pytest tests/test_e2e.py -v -m e2e
elif [ "$1" == "--integration" ]; then
    echo "Running integration tests..."
    python -m pytest tests/test_integration.py -v
elif [ "$1" == "--protocol" ]; then
    echo "Running live protocol regression tests..."
    python -m pytest tests/test_protocol_regression_integration.py -v -m integration
elif [ "$1" == "--unit" ]; then
    echo "Running unit tests..."
    python -m pytest tests/test_core_*.py tests/test_storage_*.py -v
else
    echo "Running default tests (excluding live E2E/protocol tests)..."
    python -m pytest tests/ -v -m "not e2e" --ignore=tests/test_protocol_regression_integration.py
fi

echo ""
echo "========================================"
echo "Tests completed!"
echo "========================================"
