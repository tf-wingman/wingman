import re
import subprocess
from uuid import uuid4

import psycopg
import pytest
from wingman_db.migrate import grant_service_role, migrate


def schema_dump(dsn):
    output = subprocess.check_output(
        [
            "pg_dump",
            dsn,
            "--schema-only",
            "--no-owner",
            "--no-privileges",
            "-n",
            "hangar",
            "-n",
            "formation",
            "-n",
            "file_store",
        ],
        text=True,
    )
    return "\n".join(
        line
        for line in output.splitlines()
        if line and not line.startswith(("--", "\\restrict", "\\unrestrict"))
    )


def test_canonical_matches_migrations(empty_database):
    # Reuse the empty database after dropping only the three application schemas
    # and migration ledger, which were created by this test.
    dsn = empty_database
    assert migrate(dsn, install=True) == ["0001_baseline.sql", "0002_file_storage.sql"]
    canonical = schema_dump(dsn)
    with psycopg.connect(dsn) as connection:
        connection.execute("DROP SCHEMA hangar, formation, file_store CASCADE")
        connection.execute("DROP TABLE wingman_migration")
    assert migrate(dsn) == ["0001_baseline.sql", "0002_file_storage.sql"]
    assert schema_dump(dsn) == canonical
    assert migrate(dsn) == []
    with psycopg.connect(dsn) as connection:
        assert connection.execute("SELECT uuid_extract_version(uuidv7())").fetchone()[0] == 7


def test_service_role_cannot_write_another_service(database):
    role = "wingman_test_role_" + uuid4().hex
    assert re.fullmatch(r"[a-z0-9_]+", role)
    with psycopg.connect(database, autocommit=True) as connection:
        connection.execute(f"CREATE ROLE {role}")
    try:
        grant_service_role(database, "hangar", role)
        with psycopg.connect(database) as connection:
            connection.execute(f"SET ROLE {role}")
            connection.execute("INSERT INTO hangar.config_target DEFAULT VALUES")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute("INSERT INTO formation.config_target DEFAULT VALUES")
    finally:
        with psycopg.connect(database, autocommit=True) as connection:
            connection.execute(f"DROP OWNED BY {role}")
            connection.execute(f"DROP ROLE {role}")


def test_file_store_role_reads_only_named_projections(database):
    role = "wingman_test_role_" + uuid4().hex
    with psycopg.connect(database, autocommit=True) as connection:
        connection.execute(f"CREATE ROLE {role}")
        connection.execute("CREATE VIEW hangar.attachment_reference AS SELECT uuidv7() AS id")
    try:
        grant_service_role(database, "file_store", role)
        with psycopg.connect(database) as connection:
            connection.execute(f"SET ROLE {role}")
            assert connection.execute(
                "SELECT to_regclass('formation.attachment_reference')"
            ).fetchone() == (None,)
            assert connection.execute(
                "SELECT count(*) FROM hangar.attachment_reference"
            ).fetchone() == (1,)
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute("SELECT * FROM hangar.config_target")
    finally:
        with psycopg.connect(database, autocommit=True) as connection:
            connection.execute(f"DROP OWNED BY {role}")
            connection.execute(f"DROP ROLE {role}")
