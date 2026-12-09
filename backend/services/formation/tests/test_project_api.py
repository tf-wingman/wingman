"""Project creation validates the reserved manager and commits its Library atomically."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
from hangar.agent_harness.turn import CommanderText, accept_commander_text, read
from hangar.task_delivery.project_request import accept
from wingman_wire.database import Database
from wingman_wire.protocol import ProjectRequest


async def test_coding_turn_shows_the_committed_project_and_its_own_delegation(
    formation_client, project_agents
):
    client, agents = formation_client, project_agents
    turn = uuid4()
    key = {"Idempotency-Key": f"coding:{turn}"}
    settings = agents.settings.model_copy(
        update={"formation_url": "https://formation.example/api/v1"}
    )
    db = Database(settings)
    await db.open()
    try:

        async def launch():
            async with db.transaction() as connection:
                row = await read(connection, turn, agents.settings.node_id)
                return row["project_launch"]

        saved = await accept_commander_text(
            db,
            settings,
            CommanderText(
                request_id=turn,
                instance_id=agents.creator,
                text="Create a project and ask its manager to plan the work.",
                coding_client=True,
            ),
        )
        creator = agents.payload["actor"]
        assert await launch() is None
        assert key["Idempotency-Key"] in saved["prompt"]
        created = client.post("/api/v1/projects", json=agents.payload, headers=key)
        assert created.status_code == 201, created.text
        assert client.post("/api/v1/projects", json=agents.payload, headers=key).json() == (
            created.json()
        )
        project = await launch()
        assert project == {
            "project_id": str(agents.project_id),
            "name": agents.payload["name"],
            "request_id": None,
            "delegation_state": None,
            "delegation_error": None,
        }
        path = f"/api/v1/projects/{agents.project_id}/requests"
        request = {"payload": {"comment": "Plan the work", "attachments": []}}
        unrelated = client.post(path, json=request | {"actor": {"kind": "commander"}}, headers=key)
        assert unrelated.status_code == 202, unrelated.text
        assert await launch() == project
        related = client.post(path, json=request | {"actor": creator}, headers=key)
        assert related.status_code == 202, related.text
        assert await launch() == project | {
            "request_id": related.json()["request_id"],
            "delegation_state": "queued",
        }
        async with db.transaction() as connection:
            command = await connection.execute(
                "SELECT body FROM formation.manager_request WHERE id=%s",
                (related.json()["request_id"],),
            )
            frame = ProjectRequest.model_validate((await command.fetchone())["body"])
        await accept(db, settings, frame)
        async with db.transaction() as connection:
            await connection.execute(
                "UPDATE hangar.thread_turn SET state_id=5, error_code='provider_thread_missing' "
                "WHERE request_id=%s",
                (frame.request_id,),
            )
        assert await launch() == project | {
            "request_id": related.json()["request_id"],
            "delegation_state": "rejected",
            "delegation_error": "provider_thread_missing",
        }
    finally:
        await db.pool.close()


def test_project_create_read_and_duplicate_request(formation_client, project_agents, database):
    client, agents = formation_client, project_agents

    def send():
        return client.post(
            "/api/v1/projects", json=agents.payload, headers={"Idempotency-Key": "project-create"}
        )

    with ThreadPoolExecutor(max_workers=5) as executor:
        responses = list(executor.map(lambda _: send(), range(5)))
    assert all(response.status_code == 201 for response in responses), [
        response.text for response in responses
    ]
    body = responses[0].json()
    assert all(response.json() == body for response in responses)
    assert body["id"] == str(agents.project_id)
    assert body["project_manager"] == {"id": str(agents.manager), "label": "manager"}
    assert body["resources"] == agents.payload["resources"] and body["task_count"] == 0
    read = client.get("/api/v1/projects/" + body["id"])
    assert read.json() == body
    assert (
        client.get(
            "/api/v1/projects/" + body["id"], headers={"If-None-Match": read.headers["etag"]}
        ).status_code
        == 304
    )
    assert client.get("/api/v1/projects", params={"q": "Balance"}).json()["items"] == [body]
    assert client.get("/api/v1/projects", params={"q": "other"}).json()["items"] == []
    conflict = client.post(
        "/api/v1/projects",
        json=agents.payload | {"name": "Changed"},
        headers={"Idempotency-Key": "project-create"},
    )
    assert conflict.status_code == 409 and conflict.json()["code"] == "idempotency_conflict"
    duplicate = client.post(
        "/api/v1/projects", json=agents.payload, headers={"Idempotency-Key": "another-create"}
    )
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "project_exists"
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT project_id FROM formation.library WHERE project_id IS NOT NULL"
        ).fetchall() == [(agents.project_id,)]
        assert connection.execute("SELECT count(*) FROM formation.project_resource").fetchone() == (
            1,
        )


def test_invalid_project_bindings_leave_no_records(formation_client, project_agents, database):
    client, agents = formation_client, project_agents
    for index, change in enumerate(
        [
            {"actor": {"kind": "agent", "id": str(agents.drone)}},
            {"project_manager_id": str(agents.drone)},
            {"project_id": str(uuid4())},
        ]
    ):
        response = client.post(
            "/api/v1/projects",
            json=agents.payload | change,
            headers={"Idempotency-Key": f"invalid-{index}"},
        )
        assert response.status_code == 409, response.text
    for index, change in enumerate(
        [
            {"workspace": "relative/path"},
            {"name": "   "},
            {
                "resources": [
                    {
                        "kind": "db",
                        "label": "Private",
                        "reference": "postgresql://name:secret@localhost/db",
                    }
                ]
            },
        ]
    ):
        response = client.post(
            "/api/v1/projects",
            json=agents.payload | change,
            headers={"Idempotency-Key": f"bad-{index}"},
        )
        assert response.status_code == 422, response.text
        assert "secret" not in response.text
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM formation.project").fetchone() == (0,)
        assert connection.execute(
            "SELECT count(*) FROM formation.library WHERE project_id IS NOT NULL"
        ).fetchone() == (0,)
        assert connection.execute(
            "SELECT count(*) FROM formation.operation_receipt"
        ).fetchone() == (0,)


def test_different_request_keys_cannot_duplicate_a_reserved_project(
    formation_client, project_agents, database
):
    client, agents = formation_client, project_agents
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(
            executor.map(
                lambda index: client.post(
                    "/api/v1/projects",
                    json=agents.payload,
                    headers={"Idempotency-Key": f"racing-create-{index}"},
                ),
                range(2),
            )
        )
    assert sorted(response.status_code for response in responses) == [201, 409]
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM formation.project").fetchone() == (1,)
        assert connection.execute(
            "SELECT count(*) FROM formation.library WHERE project_id IS NOT NULL"
        ).fetchone() == (1,)
        assert connection.execute("SELECT count(*) FROM formation.project_resource").fetchone() == (
            1,
        )
        assert connection.execute(
            "SELECT count(*) FROM formation.operation_receipt"
        ).fetchone() == (1,)


def test_formation_dispatches_one_manager_turn_and_links_its_tasks(
    formation_client, project_agents, database
):
    client, agents = formation_client, project_agents
    assert (
        client.post(
            "/api/v1/projects", json=agents.payload, headers={"Idempotency-Key": "create"}
        ).status_code
        == 201
    )
    collection = f"/api/v1/projects/{agents.project_id}/requests"
    submission = {
        "actor": {"kind": "commander"},
        "payload": {"comment": "Plan the review", "attachments": []},
    }
    first = client.post(collection, json=submission, headers={"Idempotency-Key": "plan"})
    assert first.status_code == 202, first.text
    receipt = first.json()
    assert receipt["state"] == "queued"
    assert (
        client.post(collection, json=submission, headers={"Idempotency-Key": "plan"}).json()
        == receipt
    )
    request_url = f"{collection}/{receipt['request_id']}"

    async def deliver(body):
        db = Database(agents.settings)
        await db.open()
        try:
            frame = ProjectRequest.model_validate(body)
            await accept(db, agents.settings, frame)
            await accept(db, agents.settings, frame)
        finally:
            await db.pool.close()

    with client.websocket_connect(
        f"/api/v1/runtime/nodes/{agents.settings.node_id}/connection"
    ) as ws:
        ws.send_json(
            {
                "type": "register",
                "node_id": str(agents.settings.node_id),
                "cluster_id": str(agents.settings.cluster_id),
                "protocol_major": 1,
                "registration_id": str(uuid4()),
                "part": 0,
                "final": True,
                "instances": [
                    {
                        "agent_id": str(agents.manager),
                        "base_group": "project_manager",
                        "status": "idle",
                        "thread_state": "available",
                    }
                ],
            }
        )
        assert ws.receive_json()["type"] == "registered"
        frame = ws.receive_json()
        assert frame["type"] == "project_request" and frame["request_id"] == receipt["request_id"]
        client.portal.call(deliver, frame)
    state = client.get(request_url).json()
    assert state["state"] == "pending" and state["input_entry_id"]
    assert client.get(collection).json()["items"] == [state]
    with psycopg.connect(database) as conn:
        assert conn.execute(
            "SELECT commander_text FROM hangar.conversation_entry WHERE dispatch_id=%s",
            (receipt["request_id"],),
        ).fetchall() == [("Plan the review",)]
    task = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": "planned-task"},
        json={
            "actor": {"kind": "agent", "id": str(agents.manager)},
            "project_id": str(agents.project_id),
            "creator_id": str(agents.manager),
            "assignee_id": str(agents.drone),
            "tester_id": None,
            "fixer_id": None,
            "project_request_id": receipt["request_id"],
            "payload": {"title": "Review", "description": "Check the ledger.", "attachments": []},
        },
    )
    assert task.status_code == 201, task.text
    assert client.get(request_url).json()["task_ids"] == [task.json()["task_id"]]
