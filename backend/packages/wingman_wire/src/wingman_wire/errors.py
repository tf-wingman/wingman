"""Stable HTTP errors shared by the independently deployed APIs."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from wingman_wire.models import ErrorBody


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **details):
        self.status = status
        self.body = ErrorBody(code=code, message=message, **details)


def install_errors(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError):
        return JSONResponse(error.body.model_dump(mode="json"), status_code=error.status)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError):
        # Validation errors can contain rejected inputs, including credentials.
        body = ErrorBody(
            code="invalid_fields",
            message="The request contains invalid fields",
            fields=[
                {"path": ".".join(map(str, item["loc"])), "reason": item["msg"]}
                for item in error.errors()
            ],
        )
        return JSONResponse(body.model_dump(mode="json"), status_code=422)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException):
        body = ErrorBody(code="http_error", message=str(error.detail))
        return JSONResponse(body.model_dump(mode="json"), status_code=error.status_code)
