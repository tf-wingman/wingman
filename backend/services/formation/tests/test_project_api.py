"""Project creation validates the reserved manager and commits its Library atomically."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg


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
