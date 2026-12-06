"""File Store backfills names from actual Conversation, Task, amendment and Library records."""

import psycopg
from hangar.task_delivery.admission import accept_start
from test_attached_input import attached_task as attached_task
from test_library_api import add
from test_review_lifecycle import start
from test_task_annotation import annotate
from wingman_wire.client import ServiceClient


def test_real_owner_records_backfill_without_losing_old_citation_names(
    formation_client, project_agents, attached_task, hosting_database, database
):
    client, agents, files = formation_client, project_agents, attached_task

    async def input():
        return await accept_start(hosting_database, files.settings, files.frame, files=files.cache)

    client.portal.call(input)
    start(client, agents.settings.node_id, files.frame)
    original = files.attachments[0]
    scope = original | {"filename": "SCOPE-INPUT.md"}
    amended = annotate(
        client,
        files.frame.task_id,
        key="scope",
        kind="scope_amendment",
        actor={"kind": "agent", "id": str(agents.manager)},
        amendment={"attachments": [scope]},
    )
    assert amended.status_code == 201, amended.text
    metadata = client.get(f"/api/v1/projects/{agents.project_id}/library")
    path = "/api/v1/libraries/" + metadata.json()["id"]
    document = add(
        client, path, original | {"filename": "PROJECT-GOALS.md"}, metadata.headers["etag"]
    )
    assert document.status_code == 201
    renamed = client.patch(
        path + "/documents/" + document.json()["document_id"],
        headers={
            "Idempotency-Key": "rename-citation",
            "If-Match": document.headers["etag"],
        },
        json={
            "actor": {"kind": "commander"},
            "changes": {"attachment": original | {"filename": "REFERENCE.md"}},
        },
    )
    assert renamed.status_code == 200, renamed.text
    file_app = files.transport.inner.app

    async def backfill_and_read():
        for _ in range(2):
            await file_app.state.catalog.reconcile_aliases()
        async with ServiceClient(
            files.settings.file_store_url, "file_store", transport=files.transport
        ) as peer:
            detail = (await peer.http.get(f"files/{original['hash']}")).json()
            names = (await peer.http.get(f"files/{original['hash']}/names")).json()["items"]
            content = (await peer.http.get(f"files/{original['hash']}/content")).content
        return detail, names, content

    detail, names, content = client.portal.call(backfill_and_read)
    expected = sorted(["ledger-0.txt", "SCOPE-INPUT.md", "PROJECT-GOALS.md", "REFERENCE.md"])
    assert [item["filename"] for item in names] == expected
    assert detail["alias_count"] == 4 and detail["display_name"] == expected[0]
    assert content == files.contents[0]
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT DISTINCT source_owner FROM file_store.attachment_alias ORDER BY source_owner"
        ).fetchall() == [("formation",), ("hangar",)]
        before = connection.execute(
            "SELECT id,xmin::text FROM file_store.attachment_alias ORDER BY id"
        ).fetchall()
    client.portal.call(backfill_and_read)
    with psycopg.connect(database) as connection:
        assert (
            connection.execute(
                "SELECT id,xmin::text FROM file_store.attachment_alias ORDER BY id"
            ).fetchall()
            == before
        )
