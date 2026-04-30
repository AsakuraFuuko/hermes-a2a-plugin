#!/usr/bin/env python3
"""Retired duplicate streaming implementation.

This module previously contained a second, partially implemented SSE path for
`message/stream` and `tasks/resubscribe`. The active A2A streaming path now
lives exclusively in `server.py`, which emits `TaskStatusUpdateEvent` and
`TaskArtifactUpdateEvent` via the SDK event queue.

We keep this tiny stub only to document the retirement and to prevent future
contributors from reviving the placeholder implementation by accident.
"""

RETIRED_STREAMING_IMPLEMENTATION = True
RETIRED_REASON = (
    "Duplicate placeholder streaming implementation retired. "
    "Canonical A2A streaming lives in server.py."
)


def get_retirement_notice() -> str:
    """Return the deprecation note for tooling/tests/docs."""
    return RETIRED_REASON
