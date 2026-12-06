"""Bounded operational logs contain identifiers and categories, never payloads or raw URLs."""

import json
import logging
import re
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID

LOGGER = logging.getLogger("wingman.operation")
METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
BODY_CAP = 4096


def identifiers(values):
    result = {}
    for key, value in values.items():
        if key == "hash" and isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value):
            result[key] = value
        elif key == "id" or key.endswith("_id"):
            try:
                result[key] = str(UUID(str(value)))
            except ValueError, TypeError:
                pass
    return result


class OperationLog:
    def __init__(self, app, *, service):
        self.app, self.service = app, service

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started, status, failed, capture, body = perf_counter(), 500, False, False, bytearray()

        async def observed(message):
            nonlocal status, capture
            if message["type"] == "http.response.start":
                status = message["status"]
                capture = any(
                    key.lower() == b"content-type" and value.startswith(b"application/json")
                    for key, value in message.get("headers", [])
                )
            elif message["type"] == "http.response.body" and capture:
                chunk = message.get("body", b"")
                if len(body) + len(chunk) <= BODY_CAP:
                    body.extend(chunk)
                else:
                    body.clear()
                    capture = False
            await send(message)

        try:
            await self.app(scope, receive, observed)
        except BaseException:
            failed = True
            raise
        finally:
            data = {}
            if capture and body:
                try:
                    parsed = json.loads(body)
                    if isinstance(parsed, dict):
                        data = parsed
                except ValueError:
                    pass
            route = scope.get("route")
            error = "execution_failed" if failed else None
            if status >= 400 and not error:
                code = data.get("code")
                error = (
                    code
                    if isinstance(code, str) and re.fullmatch("[a-z][a-z0-9_]{0,79}", code)
                    else f"http_{status}"
                )
            method = scope.get("method")
            record = {
                "event": "http_operation",
                "service": self.service,
                "at": datetime.now(UTC).isoformat(),
                "operation": getattr(route, "path", "unmatched"),
                "method": method if method in METHODS else "OTHER",
                "ids": identifiers(scope.get("path_params", {})) | identifiers(data),
                "status": status,
                "duration_ms": round((perf_counter() - started) * 1000, 3),
                "retry_state": "uncertain"
                if failed
                else "pending"
                if status == 202
                else "retryable"
                if data.get("retryable") is True
                else "not_retryable",
                "error_category": error,
            }
            LOGGER.info(json.dumps(record, sort_keys=True, separators=(",", ":")))


def configure_logging():
    if not LOGGER.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        LOGGER.addHandler(handler)
    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False
