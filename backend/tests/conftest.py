"""Integration databases are created only on an explicitly selected test server."""

import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from wingman_db.migrate import migrate


@pytest.fixture
def empty_database():
    server = os.environ.get("WINGMAN_TEST_DATABASE_URL")
    if not server:
        pytest.skip("Set WINGMAN_TEST_DATABASE_URL to an isolated PostgreSQL 18+ server")
    name = "wingman_test_" + uuid4().hex
    with psycopg.connect(server, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    dsn = make_conninfo(**(conninfo_to_dict(server) | {"dbname": name}))
    try:
        yield dsn
    finally:
        with psycopg.connect(server, autocommit=True) as connection:
            connection.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
            )


@pytest.fixture
def database(empty_database):
    migrate(empty_database)
    return empty_database
