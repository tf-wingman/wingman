import re
import subprocess
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from wingman_db.migrate import grant_service_role, migrate
from wingman_wire.database import SCHEMA_REVISIONS, Database
from wingman_wire.settings import Settings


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


def lookup_seeds(dsn):
    with psycopg.connect(dsn) as connection:
        names = connection.execute("""
            SELECT c.table_schema, c.table_name FROM information_schema.columns c
            JOIN information_schema.columns i
                USING (table_schema, table_name)
            WHERE c.table_schema IN ('hangar','formation','file_store')
              AND c.column_name='code' AND i.column_name='id' AND i.data_type='smallint'
            ORDER BY c.table_schema, c.table_name
        """).fetchall()
        return {
            (schema, table): connection.execute(
                sql.SQL("SELECT * FROM {} ORDER BY id").format(sql.Identifier(schema, table))
            ).fetchall()
            for schema, table in names
        }


def test_canonical_matches_migrations(empty_database):
    # Reuse the empty database after dropping only the three application schemas
    # and migration ledger, which were created by this test.
    dsn = empty_database
    assert migrate(dsn, install=True) == [
        "0001_baseline.sql",
        "0002_file_storage.sql",
        "0003_hangar_vocabulary.sql",
        "0004_hangar_template.sql",
        "0005_hangar_group.sql",
        "0006_hangar_harness_profile.sql",
        "0007_hangar_recommended_harness.sql",
        "0008_hangar_node.sql",
        "0009_hangar_node_probe.sql",
        "0010_hangar_instance.sql",
        "0011_hangar_thread_binding.sql",
        "0012_hangar_conversation.sql",
        "0013_hangar_instance_creation.sql",
        "0014_hangar_thread_loss.sql",
        "0015_hangar_thread_turn.sql",
        "0016_formation_project.sql",
        "0017_formation_task.sql",
        "0018_runtime_assignment_projection.sql",
        "0019_formation_related_task.sql",
        "0020_formation_runtime_registry.sql",
        "0021_formation_registration_order.sql",
        "0022_hangar_task_delivery.sql",
        "0023_hangar_task_outbox.sql",
        "0024_formation_handoff.sql",
        "0025_formation_pause.sql",
        "0026_task_stop.sql",
        "0027_stop_confirmation_projection.sql",
        "0028_task_update.sql",
        "0029_worker_dispatch_projection.sql",
        "0030_task_replacement.sql",
        "0031_task_delivery_lookup.sql",
        "0032_formation_retirement_fence.sql",
        "0033_hangar_node_retirement.sql",
        "0034_formation_library.sql",
        "0035_attachment_reference_projection.sql",
        "0036_hangar_chat_inbox.sql",
        "0037_hangar_shared_memory.sql",
        "0038_hangar_chat_delivery.sql",
        "0039_formation_task_follower.sql",
        "0040_formation_task_notice.sql",
        "0041_hangar_antigravity.sql",
        "0042_hangar_shared_chat.sql",
        "0043_hangar_direct_group.sql",
        "0044_hangar_coding_input.sql",
        "0045_hangar_coding_request.sql",
        "0046_formation_project_request.sql",
        "0047_formation_coding_project_launch.sql",
        "0048_hangar_turn_work.sql",
    ]
    canonical = schema_dump(dsn)
    canonical_seeds = lookup_seeds(dsn)
    assert canonical_seeds[("file_store", "availability")] == [(1, "available"), (2, "unavailable")]
    with psycopg.connect(dsn) as connection:
        connection.execute("DROP SCHEMA hangar, formation, file_store CASCADE")
        connection.execute("DROP TABLE wingman_migration")
    assert migrate(dsn) == [
        "0001_baseline.sql",
        "0002_file_storage.sql",
        "0003_hangar_vocabulary.sql",
        "0004_hangar_template.sql",
        "0005_hangar_group.sql",
        "0006_hangar_harness_profile.sql",
        "0007_hangar_recommended_harness.sql",
        "0008_hangar_node.sql",
        "0009_hangar_node_probe.sql",
        "0010_hangar_instance.sql",
        "0011_hangar_thread_binding.sql",
        "0012_hangar_conversation.sql",
        "0013_hangar_instance_creation.sql",
        "0014_hangar_thread_loss.sql",
        "0015_hangar_thread_turn.sql",
        "0016_formation_project.sql",
        "0017_formation_task.sql",
        "0018_runtime_assignment_projection.sql",
        "0019_formation_related_task.sql",
        "0020_formation_runtime_registry.sql",
        "0021_formation_registration_order.sql",
        "0022_hangar_task_delivery.sql",
        "0023_hangar_task_outbox.sql",
        "0024_formation_handoff.sql",
        "0025_formation_pause.sql",
        "0026_task_stop.sql",
        "0027_stop_confirmation_projection.sql",
        "0028_task_update.sql",
        "0029_worker_dispatch_projection.sql",
        "0030_task_replacement.sql",
        "0031_task_delivery_lookup.sql",
        "0032_formation_retirement_fence.sql",
        "0033_hangar_node_retirement.sql",
        "0034_formation_library.sql",
        "0035_attachment_reference_projection.sql",
        "0036_hangar_chat_inbox.sql",
        "0037_hangar_shared_memory.sql",
        "0038_hangar_chat_delivery.sql",
        "0039_formation_task_follower.sql",
        "0040_formation_task_notice.sql",
        "0041_hangar_antigravity.sql",
        "0042_hangar_shared_chat.sql",
        "0043_hangar_direct_group.sql",
        "0044_hangar_coding_input.sql",
        "0045_hangar_coding_request.sql",
        "0046_formation_project_request.sql",
        "0047_formation_coding_project_launch.sql",
        "0048_hangar_turn_work.sql",
    ]
    assert schema_dump(dsn) == canonical
    assert lookup_seeds(dsn) == canonical_seeds
    assert migrate(dsn) == []
    with psycopg.connect(dsn) as connection:
        assert connection.execute("SELECT uuid_extract_version(uuidv7())").fetchone()[0] == 7


@pytest.mark.parametrize("service", ["hangar", "formation", "file_store"])
@pytest.mark.parametrize("offset", [-1, 1])
async def test_old_and_new_service_schemas_fail_before_serving(
    database, monkeypatch, service, offset
):
    with psycopg.connect(database) as connection:
        connection.execute(
            sql.SQL("DELETE FROM {}.schema_revision").format(sql.Identifier(service))
        )
        connection.execute(
            sql.SQL("INSERT INTO {}.schema_revision (revision) VALUES (%s)").format(
                sql.Identifier(service)
            ),
            (SCHEMA_REVISIONS[service] + offset,),
        )
    monkeypatch.setenv("WINGMAN_REVISION_TEST_DSN", database)
    settings = Settings(
        service=service,
        deployment_id=uuid4(),
        deployment_label="Schema qualification",
        database={"dsn_env": "WINGMAN_REVISION_TEST_DSN"},
        node_id=uuid4(),
        cluster_id=uuid4(),
        node_role="main",
        ssh_user="test",
        ssh_host="test",
    )
    db = Database(settings)
    with pytest.raises(RuntimeError, match="Incompatible service schema revision"):
        await db.open()
    assert db.pool.closed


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
            assert connection.execute(
                "SELECT count(*) FROM formation.worker_assignment"
            ).fetchone() == (0,)
            assert connection.execute(
                "SELECT count(state_id) FROM formation.worker_stop"
            ).fetchone() == (0,)
            assert connection.execute(
                "SELECT count(*) FROM formation.worker_dispatch"
            ).fetchone() == (0,)
            assert connection.execute(
                "SELECT count(*) FROM formation.follower_notice"
            ).fetchone() == (0,)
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
    try:
        grant_service_role(database, "file_store", role)
        with psycopg.connect(database) as connection:
            connection.execute(f"SET ROLE {role}")
            assert connection.execute(
                "SELECT count(*) FROM formation.attachment_reference"
            ).fetchone() == (0,)
            assert connection.execute(
                "SELECT count(*) FROM hangar.attachment_reference"
            ).fetchone() == (0,)
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute("SELECT * FROM hangar.config_target")
    finally:
        with psycopg.connect(database, autocommit=True) as connection:
            connection.execute(f"DROP OWNED BY {role}")
            connection.execute(f"DROP ROLE {role}")


def test_formation_reads_hosting_projection_without_hangar_write_access(database):
    role = "wingman_test_role_" + uuid4().hex
    with psycopg.connect(database, autocommit=True) as connection:
        connection.execute(f"CREATE ROLE {role}")
    try:
        grant_service_role(database, "formation", role)
        with psycopg.connect(database) as connection:
            connection.execute(f"SET ROLE {role}")
            assert connection.execute(
                "SELECT count(*) FROM hangar.formation_instance"
            ).fetchone() == (0,)
            assert connection.execute("SELECT count(*) FROM hangar.formation_node").fetchone() == (
                0,
            )
            connection.execute("INSERT INTO formation.config_target DEFAULT VALUES")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute("UPDATE hangar.agent_instance SET model=model")
    finally:
        with psycopg.connect(database, autocommit=True) as connection:
            connection.execute(f"DROP OWNED BY {role}")
            connection.execute(f"DROP ROLE {role}")
