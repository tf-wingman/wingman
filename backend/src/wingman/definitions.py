"""Small, strict JSON catalogs with paths relative to their owning file."""
from pathlib import Path

from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field

Name = Annotated[str, Field(pattern=r'^[a-zA-Z][a-zA-Z0-9_-]{0,63}$')]


class Definition(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)


def load_catalog(model, directory, name, default):
    path = Path(directory) / name if directory is not None else default
    try:
        return model.model_validate_json(path.read_text()), path.parent
    except (OSError, ValueError) as exc:
        raise ValueError(f'Cannot load {name}: {exc}') from exc


def read_document(base, name):
    path = (base / name).resolve()
    if not path.is_file():
        raise ValueError(f'Instruction or skill file is missing: {path}')
    return path.read_text(), path
