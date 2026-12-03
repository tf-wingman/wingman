import tomllib
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    database: Path
    host: str = Field(default="127.0.0.1", min_length=1)
    port: int = Field(default=57261, ge=1, le=65535)

    @classmethod
    def load(cls, path: Path) -> Self:
        config = path.expanduser().resolve()
        with config.open("rb") as file:
            settings = cls.model_validate(tomllib.load(file))
        database = (config.parent / settings.database.expanduser()).resolve()
        return settings.model_copy(update={"database": database})
