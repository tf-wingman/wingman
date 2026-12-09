"""Explicit database deployment, independently of service startup."""

import argparse
import hashlib
import os
from importlib.resources import files
from pathlib import Path

import psycopg
from psycopg import sql

SCHEMAS = ("hangar", "formation", "file_store")
MIGRATION_LOCK = 744931600


def sql_directory() -> Path:
    packaged = Path(str(files("wingman_db"))) / "db"
    if packaged.exists():
        return packaged
    return Path(__file__).resolve().parents[2]


def migrate(dsn: str, *, install: bool = False) -> list[str]:
    applied = []
    with psycopg.connect(dsn) as connection:
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
        connection.execute("""
            CREATE TABLE IF NOT EXISTS public.wingman_migration (
                revision text PRIMARY KEY,
                checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        history = dict(connection.execute("SELECT revision, checksum FROM wingman_migration"))
        directory = sql_directory()
        migrations = sorted((directory / "migrations").glob("*.sql"))
        if not migrations:
            raise RuntimeError("No packaged database migrations found")
        known = {path.name for path in migrations}
        if history.keys() - known:
            raise RuntimeError("Database contains an unknown newer migration")
        if install:
            if history:
                raise RuntimeError("Canonical installation requires an empty database")
            connection.execute((directory / "wingman.sql").read_text())
        for path in migrations:
            checksum = hashlib.sha256(path.read_bytes()).hexdigest()
            if path.name in history:
                if history[path.name] != checksum:
                    raise RuntimeError(f"Released migration changed: {path.name}")
                continue
            if not install:
                connection.execute(path.read_text())
            connection.execute(
                "INSERT INTO wingman_migration (revision, checksum) VALUES (%s, %s)",
                (path.name, checksum),
            )
            applied.append(path.name)
    return applied


def grant_service_role(dsn: str, schema: str, role: str) -> None:
    if schema not in SCHEMAS:
        raise ValueError("Unknown service schema")
    with psycopg.connect(dsn) as connection:
        connection.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
        connection.execute(
            sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                sql.Identifier(schema), sql.Identifier(role)
            )
        )
        connection.execute(
            sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(
                sql.Identifier(schema), sql.Identifier(role)
            )
        )
        connection.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES IN SCHEMA {} "
                "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}"
            ).format(sql.Identifier(schema), sql.Identifier(role))
        )
        projections = {
            "file_store": [
                ("hangar", "attachment_reference"),
                ("formation", "attachment_reference"),
            ],
            "formation": [
                ("hangar", "formation_instance"),
                ("hangar", "formation_node"),
                ("hangar", "project_request_turn"),
            ],
            "hangar": [
                ("formation", "worker_assignment"),
                ("formation", "worker_stop"),
                ("formation", "worker_dispatch"),
                ("formation", "follower_notice"),
                ("formation", "manager_request"),
                ("formation", "coding_project_launch"),
            ],
        }
        for owner, name in projections.get(schema, []):
            connection.execute(
                sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                    sql.Identifier(owner), sql.Identifier(role)
                )
            )
            projection = connection.execute(
                "SELECT to_regclass(%s)", (f"{owner}.{name}",)
            ).fetchone()[0]
            if projection is not None:
                connection.execute(
                    sql.SQL("GRANT SELECT ON {} TO {}").format(
                        sql.Identifier(owner, name), sql.Identifier(role)
                    )
                )


def main() -> None:
    parser = argparse.ArgumentParser(description="Deploy the Wingman database and service grants")
    parser.add_argument("operation", choices=("install", "migrate", "grant"))
    parser.add_argument("--dsn-env", default="WINGMAN_DATABASE_URL")
    parser.add_argument("--schema", choices=SCHEMAS)
    parser.add_argument("--role")
    args = parser.parse_args()
    if args.operation == "grant" and (not args.schema or not args.role):
        parser.error("grant requires --schema and --role for an existing runtime role")
    if args.operation != "grant" and (args.schema or args.role):
        parser.error("--schema and --role apply only to grant")
    dsn = os.environ.get(args.dsn_env)
    if not dsn:
        parser.error(f"Environment variable {args.dsn_env} is unset")
    if args.operation == "grant":
        grant_service_role(dsn, args.schema, args.role)
        print(f"Applied {args.schema} runtime grants")
        return
    for revision in migrate(dsn, install=args.operation == "install"):
        print(revision)


if __name__ == "__main__":
    main()
