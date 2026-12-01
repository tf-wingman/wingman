"""Resolved process settings; adapters never read organizational definitions."""
from dataclasses import dataclass
import os
from pathlib import Path

from wingman.private_config import read_secrets


@dataclass(frozen=True)
class Settings:
    command: str
    home: Path
    tmp: Path
    cwd: Path
    env: dict[str, str]

    @classmethod
    def resolve(cls, config, identity, runtime, profile):
        private = {**os.environ, **read_secrets(config.secret_file)}
        env = {name: private[key] for name, key in profile.env.items() if key in private}
        home = config.runtime_dir / identity / runtime
        for directory in [home, config.tmp, config.files]:
            directory.mkdir(parents=True, exist_ok=True)
        return cls(profile.command, home, config.tmp, config.files, env)
