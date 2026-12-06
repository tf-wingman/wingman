"""The operator command adds new projection grants to an already populated deployment."""

import shutil
import subprocess
from uuid import uuid4

import psycopg
from psycopg import sql
from wingman_db import migrate as deployment


def test_reapply_grants_after_projection_upgrade(empty_database, tmp_path, monkeypatch):
    directory = tmp_path / "revisions"
    migrations = directory / "migrations"
    migrations.mkdir(parents=True)
    original = deployment.sql_directory()
    for path in (original / "migrations").glob("*.sql"):
        if path.name < "0035":
            shutil.copy(path, migrations / path.name)
    monkeypatch.setattr(deployment, "sql_directory", lambda: directory)
    deployment.migrate(empty_database)
    role = "wingman_test_role_" + uuid4().hex
    with psycopg.connect(empty_database, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE ROLE {}").format(sql.Identifier(role)))
    try:
        deployment.grant_service_role(empty_database, "file_store", role)
        with psycopg.connect(empty_database) as connection:
            existing = connection.execute(
                "INSERT INTO file_store.config_target DEFAULT VALUES RETURNING id"
            ).fetchone()[0]
        shutil.copy(
            original / "migrations" / "0035_attachment_reference_projection.sql", migrations
        )
        assert deployment.migrate(empty_database) == ["0035_attachment_reference_projection.sql"]
        with psycopg.connect(empty_database) as connection:
            assert connection.execute(
                "SELECT has_table_privilege(%s,'formation.attachment_reference','SELECT')", (role,)
            ).fetchone() == (False,)
        monkeypatch.setenv("WINGMAN_GRANT_UPGRADE_DSN", empty_database)
        for _ in range(2):
            result = subprocess.run(
                [
                    "wingman-db",
                    "grant",
                    "--schema",
                    "file_store",
                    "--role",
                    role,
                    "--dsn-env",
                    "WINGMAN_GRANT_UPGRADE_DSN",
                ],
                text=True,
                capture_output=True,
                check=True,
            )
            assert result.stdout.strip() == "Applied file_store runtime grants"
            assert empty_database not in result.stdout + result.stderr
        with psycopg.connect(empty_database) as connection:
            connection.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))
            assert connection.execute(
                "SELECT id FROM file_store.config_target WHERE id=%s", (existing,)
            ).fetchone() == (existing,)
            assert connection.execute(
                "SELECT count(*) FROM hangar.attachment_reference"
            ).fetchone() == (0,)
            assert connection.execute(
                "SELECT count(*) FROM formation.attachment_reference"
            ).fetchone() == (0,)
            assert connection.execute(
                "SELECT has_table_privilege(current_user,'formation.config_target','SELECT')"
            ).fetchone() == (False,)
            assert connection.execute(
                "SELECT has_table_privilege(current_user,'formation.task','UPDATE')"
            ).fetchone() == (False,)
    finally:
        with psycopg.connect(empty_database, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
            connection.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


def test_grant_requires_explicit_service_and_role():
    for args in (
        ["grant"],
        ["grant", "--schema", "hangar"],
        ["migrate", "--schema", "hangar", "--role", "runtime"],
    ):
        result = subprocess.run(["wingman-db", *args], text=True, capture_output=True)
        assert result.returncode == 2 and "error:" in result.stderr
