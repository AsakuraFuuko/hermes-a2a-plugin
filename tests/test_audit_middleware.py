"""Tests for A2A server audit middleware wiring."""

from pathlib import Path
import sys

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from a2a.core.audit_middleware import A2AAuditMiddleware


class FakeAuditLogger:
    def __init__(self):
        self.requests = []
        self.responses = []

    def log_request(self, **kwargs):
        self.requests.append(kwargs)

    def log_response(self, **kwargs):
        self.responses.append(kwargs)


def test_a2a_audit_middleware_logs_jsonrpc_request_and_response():
    logger = FakeAuditLogger()
    app = FastAPI()
    app.add_middleware(A2AAuditMiddleware, audit_logger=logger)

    @app.post("/a2a/jsonrpc")
    async def jsonrpc_endpoint():
        return JSONResponse({"jsonrpc": "2.0", "id": "req-1", "result": {"ok": True}})

    client = TestClient(app)
    response = client.post(
        "/a2a/jsonrpc",
        json={
            "jsonrpc": "2.0",
            "id": "req-1",
            "method": "message/send",
            "params": {"message": {"parts": [{"kind": "text", "text": "ping"}]}}},
        headers={"user-agent": "pytest"},
    )

    assert response.status_code == 200
    assert len(logger.requests) == 1
    assert len(logger.responses) == 1
    assert logger.requests[0]["method"] == "message/send"
    assert logger.requests[0]["request_id"] == "req-1"
    assert logger.responses[0]["request_id"] == "req-1"
    assert logger.responses[0]["status"] == "success"


def test_a2a_audit_middleware_logs_failures():
    logger = FakeAuditLogger()
    app = FastAPI()
    app.add_middleware(A2AAuditMiddleware, audit_logger=logger)

    @app.post("/a2a/jsonrpc")
    async def broken_endpoint():
        raise HTTPException(status_code=500, detail="boom")

    client = TestClient(app)
    response = client.post(
        "/a2a/jsonrpc",
        json={"jsonrpc": "2.0", "id": "req-2", "method": "tasks/get", "params": {"id": "task-1"}},
    )

    assert response.status_code == 500
    assert len(logger.requests) == 1
    assert len(logger.responses) == 1
    assert logger.responses[0]["request_id"] == "req-2"
    assert logger.responses[0]["status"] == "error"


def test_a2a_audit_middleware_ignores_non_a2a_routes():
    logger = FakeAuditLogger()
    app = FastAPI()
    app.add_middleware(A2AAuditMiddleware, audit_logger=logger)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    client = TestClient(app)
    response = client.get("/health")

    assert response.status_code == 200
    assert logger.requests == []
    assert logger.responses == []
