"""Frozen transcript windows preserve exact entries while newer work and Task links arrive."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
import tomlkit
from fastapi.testclient import TestClient
from hangar.agent_registry.nodes import NodeDirectory
from hangar.agent_registry.seed import seed_catalog
from hangar.agent_registry.spawning import SpawnRequest, reserve
from hangar.app import create_app
from hangar.conversation.record import EntryDraft, append, link_task_result
from wingman_wire.settings import Settings


@pytest.fixture
async def transcript(hangar_db, database, tmp_path):
    await seed_catalog(hangar_db)
    settings = Settings(
        service="hangar",
        deployment_id=uuid4(),
        deployment_label="Transcript test",
        node_id=uuid4(),
        cluster_id=uuid4(),
        node_role="main",
        ssh_user="owner",
        ssh_host="main",
        database={"dsn_env": "WINGMAN_HANGAR_TEST_DSN"},
    )
    await NodeDirectory(hangar_db, settings).initialize()
    async with hangar_db.transaction() as connection:
        definition = await (
            await connection.execute(
                "SELECT t.id AS template_id,r.recommended_harness_id AS harness_id,g.group_id "
                "FROM hangar.agent_template t JOIN hangar.agent_template_revision r "
                "ON r.template_id=t.id AND r.revision=t.revision "
                "JOIN hangar.agent_group_revision g ON g.base_group_id=2 "
                "WHERE t.code='hangar_administrator'",
            )
        ).fetchone()
        request = SpawnRequest(
            actor={"kind": "commander"},
            node_id=settings.node_id,
            label="Coordinator",
            **definition,
            workspace=str(tmp_path),
            model="openai/gpt-6.1-sol",
            effort="low",
        )
        reserved = await reserve(connection, request, settings)
    job = SimpleNamespace(database=hangar_db, settings=settings, **reserved)
    at = datetime.now(UTC)
    task_id = uuid4()
    with psycopg.connect(database) as connection:
        # Stored ended-agent history does not need a live provider process to inspect it.
        connection.execute(
            "INSERT INTO hangar.thread_binding "
            "(instance_id,node_id,connector_id,provider_thread_ref) VALUES (%s,%s,1,%s)",
            (job.instance_id, settings.node_id, f"historical-thread-{uuid4()}"),
        )
        connection.execute(
            "UPDATE hangar.agent_instance SET status_id=6,ended_at=now(),"
            "end_reason='thread_lost' WHERE id=%s",
            (job.instance_id,),
        )
        entries = []
        for sequence in range(1, 13):
            entries.append(
                connection.execute(
                    "INSERT INTO hangar.conversation_entry "
                    "(conversation_id,sequence,kind_id,actor_kind_id,actor_agent_id,text,at,"
                    "task_id) "
                    "VALUES (%s,%s,2,2,%s,%s,%s,%s) RETURNING id",
                    (
                        job.conversation_id,
                        sequence,
                        job.instance_id,
                        "repeated message" if sequence % 4 == 0 else f"message {sequence}",
                        at,
                        task_id,
                    ),
                ).fetchone()[0]
            )
        connection.execute(
            "UPDATE hangar.conversation SET latest_sequence=12,latest_at=%s WHERE id=%s",
            (at, job.conversation_id),
        )
        hash = "a" * 64
        connection.execute(
            "INSERT INTO file_store.stored_file "
            "(hash,bytes,media_type,backend_locator,availability_id) "
            "VALUES (%s,10,'text/plain','fixture-unavailable',2)",
            (hash,),
        )
        connection.execute(
            "INSERT INTO hangar.file_in_conversation_entry "
            "(conversation_entry_id,hash,filename,position) VALUES (%s,%s,'original-name.txt',0)",
            (entries[5], hash),
        )
    config = tmp_path / "hangar.toml"
    config.write_text(tomlkit.dumps(job.settings.model_dump(mode="json", exclude_none=True)))
    return SimpleNamespace(job=job, config=config, entries=entries, task_id=task_id, at=at)


def sequences(response):
    assert response.status_code == 200, response.text
    return [item["sequence"] for item in response.json()["items"]]


def test_transcript_pages_around_before_after_and_late_task_link(transcript):
    data = transcript
    app = create_app(data.job.settings, data.config)
    route = f"/api/v1/conversations/{data.job.conversation_id}/entries"
    with TestClient(app) as client:
        latest = client.get(route, params={"limit": 4})
        assert sequences(latest) == [9, 10, 11, 12]
        assert all(
            datetime.fromisoformat(row["at"]).utcoffset().total_seconds() == 0
            for row in latest.json()["items"]
        )
        snapshot = latest.json()["snapshot"]
        middle = client.get(route, params={"limit": 4, "cursor": latest.json()["previous_cursor"]})
        assert sequences(middle) == [5, 6, 7, 8]
        first = client.get(route, params={"limit": 4, "cursor": middle.json()["previous_cursor"]})
        assert sequences(first) == [1, 2, 3, 4]
        assert first.json()["snapshot"] == middle.json()["snapshot"] == snapshot
        assert first.json()["previous_cursor"] is None
        forward = client.get(route, params={"limit": 4, "cursor": first.json()["next_cursor"]})
        assert sequences(forward) == [5, 6, 7, 8]
        anchored = client.get(route, params={"limit": 3, "around": 6, "snapshot": snapshot})
        assert sequences(anchored) == [5, 6, 7]
        entry = anchored.json()["items"][1]
        by_identity = client.get(
            route,
            params={"limit": 3, "around_entry_id": entry["id"], "snapshot": snapshot},
        )
        assert by_identity.json() == anchored.json()
        assert client.get(route, params={"around_entry_id": str(uuid4())}).status_code == 404
        assert (
            client.get(route, params={"around_entry_id": entry["id"], "around": 6}).status_code
            == 422
        )
        assert (
            client.get(
                route,
                params={"around_entry_id": entry["id"], "cursor": first.json()["next_cursor"]},
            ).status_code
            == 422
        )
        assert entry["actor"] == {"kind": "agent", "id": str(data.job.instance_id)}
        assert entry["actor_label"] == "Coordinator" and entry["text"] == "message 6"
        assert entry["attachments"] == [{"hash": "a" * 64, "filename": "original-name.txt"}]
        assert entry["task_ref"] == {"task_id": str(data.task_id), "entry_id": None}
        cached = client.get(
            route,
            params={"limit": 3, "around": 6, "snapshot": snapshot},
            headers={"If-None-Match": anchored.headers["etag"]},
        )
        assert cached.status_code == 304 and not cached.content
        accepted_entry = uuid4()

        async def newer_work():
            async with app.state.database.transaction() as connection:
                await append(
                    connection,
                    data.job.conversation_id,
                    EntryDraft(
                        kind="result",
                        actor={"kind": "agent", "id": data.job.instance_id},
                        text="message 13",
                        attachments=[],
                        task_id=data.task_id,
                    ),
                )
                await link_task_result(connection, data.entries[5], data.task_id, accepted_entry)

        client.portal.call(newer_work)
        frozen = client.get(route, params={"limit": 3, "around": 6, "snapshot": snapshot})
        assert frozen.json()["items"][1]["task_ref"]["entry_id"] is None
        fresh = client.get(route, params={"limit": 3, "around": 6})
        assert fresh.json()["items"][1]["task_ref"]["entry_id"] == str(accepted_entry)
        assert sequences(client.get(route, params={"limit": 4, "snapshot": snapshot})) == [
            9,
            10,
            11,
            12,
        ]
        assert sequences(client.get(route, params={"limit": 4})) == [10, 11, 12, 13]
        before_first = client.get(route, params={"before": 1, "limit": 4, "snapshot": snapshot})
        assert sequences(before_first) == [] and before_first.json()["next_cursor"]
        assert sequences(
            client.get(route, params={"limit": 4, "cursor": before_first.json()["next_cursor"]})
        ) == [1, 2, 3, 4]
        after_last = client.get(route, params={"after": 12, "limit": 4, "snapshot": snapshot})
        assert sequences(after_last) == [] and after_last.json()["previous_cursor"]
        assert client.get(route, params={"around": 99, "snapshot": snapshot}).status_code == 404
        assert client.get(route, params={"around": 6, "after": 0}).status_code == 422
        assert client.get(route, params={"cursor": "bad-token"}).status_code == 422
        assert client.get(route + "?unknown=value").status_code == 422
        unrelated = client.get("/api/v1/templates?limit=2").json()["snapshot"]
        assert client.get(route, params={"snapshot": unrelated}).status_code == 422


def test_unknown_conversation_and_expired_transcript_cursor(transcript, database):
    data = transcript
    with TestClient(create_app(data.job.settings, data.config)) as client:
        route = f"/api/v1/conversations/{data.job.conversation_id}/entries"
        first = client.get(route, params={"limit": 2}).json()
        assert client.get(f"/api/v1/conversations/{uuid4()}/entries").status_code == 404
        with psycopg.connect(database) as connection:
            connection.execute(
                "UPDATE hangar.read_snapshot SET expires_at=as_of+interval '1 microsecond' "
                "WHERE id=%s",
                (first["snapshot"],),
            )
        expired = client.get(route, params={"cursor": first["previous_cursor"]})
        assert expired.status_code == 410 and expired.json()["code"] == "cursor_expired"


def test_search_combines_entry_filters_and_retains_ended_and_empty_histories(transcript, database):
    from datetime import timedelta

    data = transcript
    with psycopg.connect(database) as connection:
        other = connection.execute(
            "INSERT INTO hangar.agent_instance "
            "(cluster_id,node_id,label,group_revision_id,template_revision_id,harness_revision_id,"
            "base_group_id,workspace,model,effort,status_id) "
            "SELECT cluster_id,node_id,'Empty history',group_revision_id,template_revision_id,"
            "harness_revision_id,"
            "base_group_id,workspace,model,effort,2 FROM hangar.agent_instance "
            "WHERE id=%s RETURNING id",
            (data.job.instance_id,),
        ).fetchone()[0]
        other_conversation = connection.execute(
            "INSERT INTO hangar.conversation (instance_id) VALUES (%s) RETURNING id", (other,)
        ).fetchone()[0]
    app = create_app(data.job.settings, data.config)
    with TestClient(app) as client:
        first = client.get("/api/v1/conversations", params={"limit": 1})
        assert first.status_code == 200, first.text
        assert first.json()["items"][0]["agent"]["id"] == str(data.job.instance_id)
        assert first.json()["items"][0]["latest_sequence"] == 12
        assert first.json()["next_cursor"]
        task_a, task_b = uuid4(), uuid4()
        needle_at = datetime.now(UTC)

        async def append_search_entries():
            async with app.state.database.transaction() as connection:
                await append(
                    connection,
                    data.job.conversation_id,
                    EntryDraft(
                        kind="input",
                        actor={"kind": "system"},
                        text="needle in task A",
                        attachments=[],
                        task_id=task_a,
                        at=needle_at,
                    ),
                )
                await append(
                    connection,
                    data.job.conversation_id,
                    EntryDraft(
                        kind="result",
                        actor={"kind": "agent", "id": data.job.instance_id},
                        text="other output in task B",
                        attachments=[],
                        task_id=task_b,
                    ),
                )

        client.portal.call(append_search_entries)
        second = client.get(
            "/api/v1/conversations", params={"limit": 1, "cursor": first.json()["next_cursor"]}
        )
        assert second.json()["snapshot"] == first.json()["snapshot"]
        assert second.json()["items"][0]["id"] == str(other_conversation)
        assert second.json()["items"][0]["latest_sequence"] == 0
        assert (
            client.get(
                "/api/v1/conversations", params={"q": "needle", "task_id": str(task_b)}
            ).json()["items"]
            == []
        )
        assert (
            client.get("/api/v1/conversations", params={"q": "needle", "kind": "result"}).json()[
                "items"
            ]
            == []
        )
        found = client.get(
            "/api/v1/conversations",
            params={
                "q": "needle",
                "kind": "input",
                "task_id": str(task_a),
                "agent_id": str(data.job.instance_id),
                "node_id": str(data.job.settings.node_id),
            },
        )
        assert found.status_code == 200, found.text
        row = found.json()["items"][0]
        assert row["latest_sequence"] == 14 and row["matching_anchors"][0]["sequence"] == 13
        assert len(row["matching_anchors"]) == 1
        time_match = client.get(
            "/api/v1/conversations",
            params={
                "from": needle_at.isoformat(),
                "until": (needle_at + timedelta(microseconds=1)).isoformat(),
            },
        )
        assert time_match.status_code == 200, time_match.text
        assert time_match.json()["items"][0]["matching_anchors"][0]["sequence"] == 13
        assert (
            client.get(
                "/api/v1/conversations",
                params={"from": needle_at.isoformat(), "until": needle_at.isoformat()},
            ).status_code
            == 422
        )
        assert (
            client.get("/api/v1/conversations", params={"from": "2026-12-06T00:00:00"}).status_code
            == 422
        )
        mismatch = client.get(
            "/api/v1/conversations",
            params={"q": "different", "cursor": first.json()["next_cursor"]},
        )
        assert mismatch.status_code == 422
        empty = client.get(f"/api/v1/conversations/{other_conversation}/entries")
        assert empty.status_code == 200 and empty.json()["items"] == []
