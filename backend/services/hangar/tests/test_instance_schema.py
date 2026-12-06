"""Responsibility cardinality covers custom groups and ended instances keep their bindings."""

from uuid import uuid4

import psycopg
import pytest
from hangar.agent_registry.seed import seed_catalog


@pytest.fixture
async def instance_schema(hangar_db, database):
    await seed_catalog(hangar_db)
    cluster_id, node_id = uuid4(), uuid4()
    with psycopg.connect(database) as connection:
        connection.execute("INSERT INTO hangar.cluster (id) VALUES (%s)", (cluster_id,))
        connection.execute(
            "INSERT INTO hangar.node "
            "(id,cluster_id,ssh_user,ssh_host,role_id,https_base,identity_host) "
            "VALUES (%s,%s,'owner','main',1,'https://main/api/v1','main')",
            (node_id, cluster_id),
        )
    return cluster_id, node_id


def insert_instance(connection, scope, base_group, *, project_id=None, group_revision_id=None):
    definitions = connection.execute(
        "SELECT g.id AS group_revision_id,t.id AS template_revision_id,"
        "h.id AS harness_revision_id FROM hangar.agent_group_revision g "
        "JOIN hangar.template_in_group_revision m ON m.group_revision_id=g.id "
        "JOIN hangar.agent_template t0 ON t0.id=m.template_id "
        "JOIN hangar.agent_template_revision t ON t.template_id=t0.id AND t.revision=t0.revision "
        "JOIN hangar.harness_profile h0 ON h0.id=t.recommended_harness_id "
        "JOIN hangar.harness_profile_revision h ON h.harness_id=h0.id AND h.revision=h0.revision "
        "WHERE g.base_group_id=%s ORDER BY t0.code LIMIT 1",
        (base_group,),
    ).fetchone()
    return connection.execute(
        "INSERT INTO hangar.agent_instance "
        "(cluster_id,node_id,label,group_revision_id,template_revision_id,harness_revision_id,"
        "base_group_id,project_id,workspace,model,effort) "
        "VALUES (%s,%s,'Agent',%s,%s,%s,%s,%s,'/tmp/workspace','model','low') RETURNING id",
        (
            *scope,
            group_revision_id or definitions[0],
            definitions[1],
            definitions[2],
            base_group,
            project_id,
        ),
    ).fetchone()[0]


async def test_singleton_scope_is_responsibility_not_custom_group(instance_schema, database):
    with psycopg.connect(database) as connection:
        insert_instance(connection, instance_schema, 1)
        insert_instance(connection, instance_schema, 2)
        project_id = uuid4()
        insert_instance(connection, instance_schema, 3, project_id=project_id)
        custom_id = connection.execute(
            "INSERT INTO hangar.agent_group (name,origin_id) VALUES ('Other admin',2) RETURNING id"
        ).fetchone()[0]
        custom_revision = connection.execute(
            "INSERT INTO hangar.agent_group_revision "
            "(group_id,revision,name,description,base_group_id) "
            "VALUES (%s,1,'Other admin','Same Wingman responsibility',1) RETURNING id",
            (custom_id,),
        ).fetchone()[0]
    for base, project, group in [
        (1, None, custom_revision),
        (2, None, None),
        (3, project_id, None),
    ]:
        with pytest.raises(psycopg.errors.UniqueViolation), psycopg.connect(database) as connection:
            insert_instance(
                connection, instance_schema, base, project_id=project, group_revision_id=group
            )
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
        insert_instance(connection, instance_schema, 3)


async def test_binding_is_fixed_but_model_can_change_and_ended_identity_cannot_resume(
    instance_schema, database
):
    with psycopg.connect(database) as connection:
        first = insert_instance(connection, instance_schema, 4)
        second = insert_instance(connection, instance_schema, 4)
        assert first != second
        connection.execute(
            "UPDATE hangar.agent_instance SET model='other-model' WHERE id=%s", (first,)
        )
        connection.execute(
            "UPDATE hangar.agent_instance SET status_id=6,ended_at=now(),"
            "end_reason='thread_lost' WHERE id=%s",
            (first,),
        )
    for statement in [
        "DELETE FROM hangar.agent_instance WHERE id=%s",
        "UPDATE hangar.agent_instance SET workspace='/different' WHERE id=%s",
        "UPDATE hangar.agent_instance SET status_id=2,ended_at=NULL,end_reason=NULL WHERE id=%s",
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(statement, (first,))
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT model,end_reason FROM hangar.agent_instance WHERE id=%s", (first,)
        ).fetchone() == ("other-model", "thread_lost")


async def test_provider_thread_cannot_move_or_belong_to_two_instances(instance_schema, database):
    with psycopg.connect(database) as connection:
        first = insert_instance(connection, instance_schema, 4)
        second = insert_instance(connection, instance_schema, 4)
        binding = connection.execute(
            "INSERT INTO hangar.thread_binding "
            "(instance_id,node_id,connector_id,provider_thread_ref) "
            "VALUES (%s,%s,1,'native-session-first') RETURNING id",
            (first, instance_schema[1]),
        ).fetchone()[0]
    with pytest.raises(psycopg.errors.UniqueViolation), psycopg.connect(database) as connection:
        connection.execute(
            "INSERT INTO hangar.thread_binding "
            "(instance_id,node_id,connector_id,provider_thread_ref) "
            "VALUES (%s,%s,1,'native-session-first')",
            (second, instance_schema[1]),
        )
    with pytest.raises(psycopg.errors.UniqueViolation), psycopg.connect(database) as connection:
        connection.execute(
            "INSERT INTO hangar.thread_binding "
            "(instance_id,node_id,connector_id,provider_thread_ref) "
            "VALUES (%s,%s,1,'different-native-session')",
            (first, instance_schema[1]),
        )
    for statement in [
        "UPDATE hangar.thread_binding SET instance_id=%s WHERE id=%s",
        "UPDATE hangar.thread_binding SET provider_thread_ref=%s WHERE id=%s",
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(statement, (second, binding))
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
        connection.execute("DELETE FROM hangar.thread_binding WHERE id=%s", (binding,))
