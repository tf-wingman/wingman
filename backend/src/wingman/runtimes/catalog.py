"""Named runtime profiles, separate from organizational roles."""
from pathlib import Path

from pydantic import Field, model_validator

from wingman.definitions import Definition, Name, load_catalog
from wingman.runtimes import RUNTIMES


class Profile(Definition):
    backend: str
    command: str = Field(min_length=1)
    model: str = Field(min_length=1)
    effort: str = Field(min_length=1)
    env: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode='after')
    def supported(self):
        if self.backend not in RUNTIMES:
            raise ValueError(f'Unsupported runtime adapter: {self.backend}')
        return self


class Catalog(Definition):
    profiles: dict[Name, Profile]

    @classmethod
    def load(cls, directory=None):
        return load_catalog(cls, directory, 'runtimes.json', Path(__file__).with_name('defaults.json'))
