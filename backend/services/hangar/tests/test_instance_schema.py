"""Responsibility cardinality covers custom groups and ended instances keep their bindings."""

import asyncio
from uuid import uuid4

import psycopg
import pytest
from hangar.agent_registry.catalog import Catalog
from hangar.agent_registry.nodes import NodeDirectory
from hangar.agent_registry.seed import seed_catalog
from hangar.agent_registry.spawning import SpawnRequest, reserve
from hangar.conversation.record import EntryDraft, append, create, link_task_result
from wingman_wire.errors import ApiError
from wingman_wire.settings import Settings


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


async def test_conversation_preserves_repeated_text_and_one_input_per_dispatch(
    instance_schema, database
):
    at = "2026-12-06T00:00:00Z"
    dispatch_id = uuid4()
    with psycopg.connect(database) as connection:
        instance_id = insert_instance(connection, instance_schema, 4)
        conversation_id = connection.execute(
            "INSERT INTO hangar.conversation (instance_id) VALUES (%s) RETURNING id",
            (instance_id,),
        ).fetchone()[0]
        entries = []
        for sequence in (1, 2):
            entries.append(
                connection.execute(
                    "INSERT INTO hangar.conversation_entry "
                    "(conversation_id,sequence,kind_id,actor_kind_id,text,at,dispatch_id) "
                    "VALUES (%s,%s,1,3,'Repeat exactly',%s,%s) RETURNING id",
                    (conversation_id, sequence, at, dispatch_id if sequence == 1 else None),
                ).fetchone()[0]
            )
        connection.execute(
            "UPDATE hangar.conversation SET latest_sequence=2,latest_at=%s WHERE id=%s",
            (at, conversation_id),
        )
        connection.execute(
            "UPDATE hangar.agent_instance SET status_id=6,ended_at=now(),"
            "end_reason='thread_lost' WHERE id=%s",
            (instance_id,),
        )
    with pytest.raises(psycopg.errors.UniqueViolation), psycopg.connect(database) as connection:
        connection.execute(
            "INSERT INTO hangar.conversation_entry "
            "(conversation_id,sequence,kind_id,actor_kind_id,text,dispatch_id) "
            "VALUES (%s,3,1,3,'Duplicate dispatch',%s)",
            (conversation_id, dispatch_id),
        )
    for query in [
        "UPDATE hangar.conversation_entry SET text='rewrite' WHERE id=%s",
        "DELETE FROM hangar.conversation_entry WHERE id=%s",
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(query, (entries[0],))
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT sequence,text FROM hangar.conversation_entry "
            "WHERE conversation_id=%s ORDER BY sequence",
            (conversation_id,),
        ).fetchall() == [(1, "Repeat exactly"), (2, "Repeat exactly")]


async def test_directory_usage_counts_only_non_ended_instances(
    instance_schema, database, hangar_db
):
    with psycopg.connect(database) as connection:
        first = insert_instance(connection, instance_schema, 4)
        insert_instance(connection, instance_schema, 4)
        coordinator = insert_instance(connection, instance_schema, 2)
    settings = Settings(
        service="hangar",
        deployment_id=uuid4(),
        deployment_label="Main",
        node_id=instance_schema[1],
        cluster_id=instance_schema[0],
        node_role="main",
        ssh_user="owner",
        ssh_host="main",
        database={"dsn_env": "WINGMAN_HANGAR_TEST_DSN"},
    )
    directory = NodeDirectory(hangar_db, settings)
    async with hangar_db.transaction() as connection:
        groups = await Catalog().read(connection, "groups")
        profiles = await Catalog().read(connection, "harnesses")
        assert next(group for group in groups if group["base_group"] == "drone")["live_usage"] == 2
        assert sum(profile["live_usage"] for profile in profiles) == 3
        member = (await directory.read(connection))[0]
        assert member["instance_count"] == 3
        assert member["coordinator"]["id"] == str(coordinator)
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.agent_instance SET status_id=6,ended_at=now(),"
            "end_reason='thread_lost' WHERE id=%s",
            (first,),
        )
    async with hangar_db.transaction() as connection:
        groups = await Catalog().read(connection, "groups")
        profiles = await Catalog().read(connection, "harnesses")
        assert next(group for group in groups if group["base_group"] == "drone")["live_usage"] == 1
        assert sum(profile["live_usage"] for profile in profiles) == 2
        assert (await directory.read(connection))[0]["instance_count"] == 2


async def test_conversation_append_serializes_concurrent_inputs_and_rolls_back_head(
    instance_schema, database, hangar_db
):
    with psycopg.connect(database) as connection:
        instance_id = insert_instance(connection, instance_schema, 4)
    async with hangar_db.transaction() as connection:
        conversation_id = await create(connection, instance_id)

    async def write(index):
        async with hangar_db.transaction() as connection:
            return await append(
                connection,
                conversation_id,
                EntryDraft(
                    kind="input",
                    actor={"kind": "system"},
                    text=f"input {index}",
                    attachments=[],
                ),
            )

    entries = await asyncio.gather(*(write(index) for index in range(20)))
    assert sorted(entry["sequence"] for entry in entries) == list(range(1, 21))
    with pytest.raises(RuntimeError):
        async with hangar_db.transaction() as connection:
            await append(
                connection,
                conversation_id,
                EntryDraft(
                    kind="error",
                    actor={"kind": "system"},
                    text="Not committed",
                    attachments=[],
                ),
            )
            raise RuntimeError("Simulated failure before the atomic delivery commit")
    result = await write(21)
    assert result["sequence"] == 21
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM hangar.conversation_entry WHERE conversation_id=%s",
            (conversation_id,),
        ).fetchone() == (21,)


async def test_outgoing_task_link_replays_and_rejects_different_task(
    instance_schema, database, hangar_db
):
    with psycopg.connect(database) as connection:
        instance_id = insert_instance(connection, instance_schema, 4)
    task_id, task_entry_id = uuid4(), uuid4()
    async with hangar_db.transaction() as connection:
        conversation_id = await create(connection, instance_id)
        outcome = await append(
            connection,
            conversation_id,
            EntryDraft(
                kind="result",
                actor={"kind": "agent", "id": instance_id},
                text="Done",
                attachments=[],
                task_id=task_id,
            ),
        )
        await link_task_result(connection, outcome["id"], task_id, task_entry_id)
        await link_task_result(connection, outcome["id"], task_id, task_entry_id)
    for changed_task, changed_entry in [(uuid4(), task_entry_id), (task_id, uuid4())]:
        with pytest.raises(ApiError) as caught:
            async with hangar_db.transaction() as connection:
                await link_task_result(connection, outcome["id"], changed_task, changed_entry)
        assert caught.value.body.code == "task_link_conflict"


async def spawn_fixture(hangar_db, scope, tmp_path, base=4):
    settings = Settings(
        service="hangar",
        deployment_id=uuid4(),
        deployment_label="Main",
        node_id=scope[1],
        cluster_id=scope[0],
        node_role="main",
        ssh_user="owner",
        ssh_host="main",
        database={"dsn_env": "WINGMAN_HANGAR_TEST_DSN"},
    )
    code = (
        "backend_developer"
        if base == 4
        else "project_manager"
        if base == 3
        else "hangar_administrator"
    )
    async with hangar_db.transaction() as connection:
        template = await (
            await connection.execute(
                "SELECT t.id,r.recommended_harness_id FROM hangar.agent_template t "
                "JOIN hangar.agent_template_revision r "
                "ON r.template_id=t.id AND r.revision=t.revision "
                "WHERE t.code=%s",
                (code,),
            )
        ).fetchone()
        group = await (
            await connection.execute(
                "SELECT group_id FROM hangar.agent_group_revision WHERE base_group_id=%s",
                (base,),
            )
        ).fetchone()
    return settings, SpawnRequest(
        actor={"kind": "commander"},
        node_id=scope[1],
        label="Reserved agent",
        group_id=group["group_id"],
        template_id=template["id"],
        harness_id=template["recommended_harness_id"],
        workspace=str(tmp_path),
        model="openai/gpt-6.1-terra",
        effort="low",
    )


async def test_spawn_reservation_commits_one_identity_and_conversation(
    instance_schema, hangar_db, tmp_path
):
    settings, request = await spawn_fixture(hangar_db, instance_schema, tmp_path)
    async with hangar_db.transaction() as connection:
        reserved = await reserve(connection, request, settings)
    async with hangar_db.transaction() as connection:
        instance = await (
            await connection.execute(
                "SELECT model,effort,status_id,workspace FROM hangar.agent_instance WHERE id=%s",
                (reserved["instance_id"],),
            )
        ).fetchone()
        assert instance == {
            "model": "openai/gpt-6.1-terra",
            "effort": "low",
            "status_id": 1,
            "workspace": str(tmp_path.resolve()),
        }
        conversation = await (
            await connection.execute(
                "SELECT instance_id,latest_sequence FROM hangar.conversation WHERE id=%s",
                (reserved["conversation_id"],),
            )
        ).fetchone()
        assert conversation == {"instance_id": reserved["instance_id"], "latest_sequence": 0}


async def test_spawn_cardinality_race_rolls_back_loser_completely(
    instance_schema, hangar_db, tmp_path
):
    settings, request = await spawn_fixture(hangar_db, instance_schema, tmp_path, base=2)

    async def attempt():
        async with hangar_db.transaction() as connection:
            return await reserve(connection, request, settings)

    results = await asyncio.gather(attempt(), attempt(), return_exceptions=True)
    assert sum(isinstance(result, dict) for result in results) == 1
    failure = next(result for result in results if isinstance(result, ApiError))
    assert failure.body.code == "instance_cardinality"
    async with hangar_db.transaction() as connection:
        for table in ["agent_instance", "conversation"]:
            count = await (
                await connection.execute(f"SELECT count(*) AS count FROM hangar.{table}")
            ).fetchone()
            assert count["count"] == 1


@pytest.mark.parametrize(
    "problem", ["workspace", "incompatible", "retired", "fenced", "missing_project"]
)
async def test_invalid_spawn_leaves_no_identity_or_conversation(
    instance_schema, hangar_db, tmp_path, problem
):
    settings, request = await spawn_fixture(
        hangar_db, instance_schema, tmp_path, base=3 if problem == "missing_project" else 4
    )
    expected = {
        "workspace": "invalid_workspace",
        "incompatible": "incompatible_definition",
        "retired": "unavailable_definition",
        "fenced": "node_not_available",
        "missing_project": "invalid_project_binding",
    }[problem]
    if problem == "workspace":
        request = request.model_copy(update={"workspace": str(tmp_path / "missing")})
    elif problem == "incompatible":
        _, admin = await spawn_fixture(hangar_db, instance_schema, tmp_path, base=2)
        request = request.model_copy(
            update={"template_id": admin.template_id, "harness_id": admin.harness_id}
        )
    elif problem in ("retired", "fenced"):
        async with hangar_db.transaction() as connection:
            if problem == "retired":
                await connection.execute(
                    "UPDATE hangar.harness_profile SET deleted_at=now() WHERE id=%s",
                    (request.harness_id,),
                )
            else:
                await connection.execute(
                    "UPDATE hangar.node SET spawning_fenced=true WHERE id=%s", (request.node_id,)
                )
    with pytest.raises(ApiError) as caught:
        async with hangar_db.transaction() as connection:
            await reserve(connection, request, settings)
    assert caught.value.body.code == expected
    async with hangar_db.transaction() as connection:
        assert (
            await (await connection.execute("SELECT id FROM hangar.agent_instance")).fetchall()
            == []
        )
        assert (
            await (await connection.execute("SELECT id FROM hangar.conversation")).fetchall() == []
        )


async def test_provider_creation_attempt_cannot_be_reset_after_possible_send(
    instance_schema, database
):
    with psycopg.connect(database) as connection:
        instance_id = insert_instance(connection, instance_schema, 4)
        receipt_id = connection.execute(
            "INSERT INTO hangar.operation_receipt "
            "(actor_key,operation,idempotency_key,fingerprint) "
            "VALUES ('commander:','create_instance','stable-create-key','fingerprint') RETURNING id"
        ).fetchone()[0]
        creation_id = connection.execute(
            "INSERT INTO hangar.instance_creation (instance_id,operation_receipt_id) "
            "VALUES (%s,%s) RETURNING id",
            (instance_id, receipt_id),
        ).fetchone()[0]
        connection.execute(
            "UPDATE hangar.instance_creation SET attempted_at=now() WHERE id=%s", (creation_id,)
        )
    for query in [
        "UPDATE hangar.instance_creation SET attempted_at=NULL WHERE id=%s",
        "UPDATE hangar.instance_creation SET attempted_at=now() WHERE id=%s",
        "DELETE FROM hangar.instance_creation WHERE id=%s",
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(query, (creation_id,))
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.instance_creation SET confirmed_at=now() WHERE id=%s", (creation_id,)
        )


async def test_thread_loss_retains_evidence_and_one_immutable_formation_ack(
    instance_schema, database
):
    with psycopg.connect(database) as connection:
        instance_id = insert_instance(connection, instance_schema, 4)
        binding_id = connection.execute(
            "INSERT INTO hangar.thread_binding "
            "(instance_id,node_id,connector_id,provider_thread_ref) "
            "VALUES (%s,%s,1,'permanently-lost-thread') RETURNING id",
            (instance_id, instance_schema[1]),
        ).fetchone()[0]
        event_id = connection.execute(
            "INSERT INTO hangar.thread_loss (thread_binding_id,reason) "
            "VALUES (%s,'provider_confirmed') "
            "RETURNING id",
            (binding_id,),
        ).fetchone()[0]
        connection.execute(
            "UPDATE hangar.thread_loss SET reported_at=now(),response_body='{}' WHERE id=%s",
            (event_id,),
        )
    for statement in [
        "UPDATE hangar.thread_loss SET reason='rewrite' WHERE id=%s",
        "UPDATE hangar.thread_loss SET reported_at=NULL,response_body=NULL WHERE id=%s",
        "DELETE FROM hangar.thread_loss WHERE id=%s",
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(statement, (event_id,))
