"""Diagnostics correlate operations without retaining messages, credentials or file bytes."""

import json
import logging
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.testclient import TestClient
from wingman_wire.diagnostics import OperationLog
from wingman_wire.errors import ApiError, install_errors


def application():
    app = FastAPI()
    install_errors(app)
    app.add_middleware(OperationLog, service="formation")

    @app.post("/operations/{operation_id}")
    async def operation(operation_id: UUID, request: Request):
        return {"operation_id": str(operation_id), "result": (await request.json())["text"]}

    @app.get("/retry/{task_id}")
    async def retry(task_id: UUID):
        raise ApiError(503, "node_unreachable", "Private operator detail", retryable=True)

    @app.get("/file/{hash}")
    async def file(hash: str):
        return Response(b"private file bytes", media_type="application/octet-stream")

    return app


def records(caplog):
    return [json.loads(row.message) for row in caplog.records if row.name == "wingman.operation"]


def test_logs_correlate_operations_without_message_headers_or_query_values(caplog):
    caplog.set_level(logging.INFO, logger="wingman.operation")
    operation_id = uuid4()
    with TestClient(application()) as client:
        response = client.post(
            f"/operations/{operation_id}?token=private-query-secret",
            json={"text": "private message text"},
            headers={"Authorization": "private-header-secret", "Idempotency-Key": "private-key"},
        )
        assert response.status_code == 200 and response.json()["result"] == "private message text"
        assert client.get("/file/" + "a" * 64).content == b"private file bytes"
        assert (
            client.post("/operations/private-path-secret", json={"text": "private"}).status_code
            == 422
        )
    saved = records(caplog)
    assert len(saved) == 3
    assert saved[0]["operation"] == "/operations/{operation_id}"
    assert saved[0]["ids"] == {"operation_id": str(operation_id)}
    assert saved[0]["status"] == 200 and saved[0]["duration_ms"] >= 0
    assert saved[0]["error_category"] is None and saved[0]["service"] == "formation"
    assert saved[1]["ids"] == {"hash": "a" * 64}
    assert saved[2]["ids"] == {} and saved[2]["error_category"] == "invalid_fields"
    encoded = json.dumps(saved)
    assert "private" not in encoded and "Authorization" not in encoded and "token" not in encoded


def test_retryable_errors_and_unknown_routes_have_safe_categories(caplog):
    caplog.set_level(logging.INFO, logger="wingman.operation")
    task_id = uuid4()
    with TestClient(application()) as client:
        assert client.get(f"/retry/{task_id}").status_code == 503
        assert client.get("/private-unknown-route?secret=private").status_code == 404
    retry, unknown = records(caplog)
    assert retry["error_category"] == "node_unreachable" and retry["retry_state"] == "retryable"
    assert retry["ids"] == {"task_id": str(task_id)}
    assert unknown["operation"] == "unmatched" and unknown["error_category"] == "http_error"
    assert "private" not in json.dumps([retry, unknown])
