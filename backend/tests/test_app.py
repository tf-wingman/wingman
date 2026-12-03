import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wingman.app import create_app
from wingman.config import Settings


def test_health_uses_storage_relative_to_configuration(tmp_path: Path) -> None:
    config = tmp_path / "wingman.toml"
    config.write_text('database = "data/wingman.sqlite3"\n')
    settings = Settings.load(config)
    app = create_app(settings)

    assert settings.database == tmp_path / "data/wingman.sqlite3"
    assert not settings.database.exists()
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert settings.database.is_file()


def test_startup_rejects_unreadable_sqlite_state(tmp_path: Path) -> None:
    database = tmp_path / "wingman.sqlite3"
    database.write_bytes(b"not a SQLite database")

    with pytest.raises(sqlite3.DatabaseError, match="file is not a database"):
        with TestClient(create_app(Settings(database=database))):
            pytest.fail("The service started with an invalid database.")
