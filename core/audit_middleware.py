"""Reusable audit middleware for A2A FastAPI apps."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, Optional

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from .protocol_compat import annotate_audit_metadata


def _parse_jsonrpc_payload(raw_body: bytes) -> Dict[str, Any]:
    if not raw_body:
        return {}
    try:
        payload = json.loads(raw_body.decode("utf-8"))
        return payload if isinstance(payload, dict) else {}
    except Exception:
        return {}


class A2AAuditMiddleware(BaseHTTPMiddleware):
    """Log request/response lifecycle for /a2a routes using AuditLogger."""

    def __init__(self, app, audit_logger: Optional[Any] = None):
        super().__init__(app)
        self.audit_logger = audit_logger

    async def dispatch(self, request: Request, call_next):
        if not self.audit_logger or not request.url.path.startswith("/a2a"):
            return await call_next(request)

        raw_body = await request.body()
        payload = _parse_jsonrpc_payload(raw_body)
        request_id = payload.get("id")
        method = payload.get("method") or f"{request.method} {request.url.path}"
        client_ip = request.client.host if request.client else None
        user_agent = request.headers.get("user-agent")
        metadata = annotate_audit_metadata(payload)

        self.audit_logger.log_request(
            method=method,
            request_body=payload,
            request_id=request_id,
            client_ip=client_ip,
            user_agent=user_agent,
            metadata=metadata,
        )

        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000

        status = "success" if response.status_code < 400 else "error"
        self.audit_logger.log_response(
            request_id=request_id,
            response_body={"status_code": response.status_code},
            duration_ms=duration_ms,
            status=status,
        )
        return response
