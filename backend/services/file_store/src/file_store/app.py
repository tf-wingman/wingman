"""Independent file_store HTTP entry point."""

import uvicorn
from fastapi import FastAPI


def create_app() -> FastAPI:
    return FastAPI(title="Wingman file_store", version="0.1.0")


def main() -> None:
    uvicorn.run(create_app(), host="127.0.0.1", port=57412)
