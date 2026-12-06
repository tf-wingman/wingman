"""Library edits advance one index revision and keep old citations tied to exact stored bytes."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
from test_attached_input import attached_task as attached_task
from wingman_wire.client import ServiceClient


def add(client, path, attachment, etag, *, key="add", title="Ledger [draft]"):
    return client.post(
        path + "/documents",
        headers={"Idempotency-Key": key, "If-Match": etag},
        json={
            "actor": {"kind": "commander"},
            "title": title,
            "attachment": attachment,
        },
    )


def test_project_and_shared_libraries_keep_immutable_prior_citations(
    formation_client, project_agents, attached_task, database
):
    client, agents, files = formation_client, project_agents, attached_task
    metadata = client.get(f"/api/v1/projects/{agents.project_id}/library")
    assert metadata.status_code == 200 and metadata.json()["index_name"] == "INDEX.md"
    path = "/api/v1/libraries/" + metadata.json()["id"]
    assert metadata.json()["documents_url"].endswith(path + "/documents")
    shared = client.get("/api/v1/libraries/shared")
    assert shared.status_code == 200 and shared.json()["project_id"] is None
    assert shared.json()["id"] != metadata.json()["id"]
    empty = client.get(path + "/index")
    assert empty.json()["revision"] == 1 and "No documents." in empty.json()["markdown"]
    response = add(client, path, files.attachments[0], metadata.headers["etag"])
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["revision"] == 2
    assert add(client, path, files.attachments[0], metadata.headers["etag"]).json() == created
    doc_path = path + "/documents/" + created["document_id"]
    first = client.get(doc_path).json()
    assert first["revision"] == 1 and first["attachment"] == files.attachments[0]
    index = client.get(path + "/index")
    assert index.json()["revision"] == 2 and "Ledger \\[draft\\]" in index.json()["markdown"]
    assert f"{created['document_id']}?revision=1" in index.json()["markdown"]
    changed = client.patch(
        doc_path,
        headers={"Idempotency-Key": "edit", "If-Match": index.headers["etag"]},
        json={
            "actor": {"kind": "agent", "id": str(agents.manager)},
            "changes": {"title": "Final ledger", "attachment": files.attachments[1]},
        },
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["revision"] == 3
    second = client.get(doc_path).json()
    assert second["revision"] == 2 and second["attachment"] == files.attachments[1]
    assert client.get(doc_path, params={"revision": 1}).json() == first
    current = client.get(path + "/index")
    assert (
        "Final ledger" in current.json()["markdown"] and "?revision=2" in current.json()["markdown"]
    )
    assert (
        client.get(path + "/index", headers={"If-None-Match": current.headers["etag"]}).status_code
        == 304
    )
    removed = client.request(
        "DELETE",
        doc_path,
        headers={"Idempotency-Key": "remove", "If-Match": current.headers["etag"]},
        json={"actor": {"kind": "commander"}},
    )
    assert removed.status_code == 200 and removed.json()["revision"] == 4
    assert client.get(path + "/documents").json()["items"] == []
    assert client.get(doc_path).status_code == 404
    assert client.get(doc_path, params={"revision": 1}).json() == first
    assert client.get(doc_path, params={"revision": 2}).json() == second

    async def retrieve(reference):
        async with ServiceClient(
            files.settings.file_store_url,
            "file_store",
            transport=files.transport,
        ) as peer:
            response = await peer.http.get(f"files/{reference['hash']}/content")
            assert response.status_code == 200
            return response.content

    assert client.portal.call(retrieve, first["attachment"]) == files.contents[0]
    assert client.portal.call(retrieve, second["attachment"]) == files.contents[1]
    shared_path = "/api/v1/libraries/" + shared.json()["id"]
    assert (
        add(
            client, shared_path, files.attachments[0], shared.headers["etag"], key="shared"
        ).status_code
        == 201
    )
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM file_store.stored_file").fetchone() == (2,)
        assert connection.execute(
            "SELECT count(*) FROM formation.document_revision"
        ).fetchone() == (3,)


def test_concurrent_library_edits_conflict_and_older_listing_remains_coherent(
    formation_client, project_agents, attached_task
):
    client, agents, files = formation_client, project_agents, attached_task
    metadata = client.get(f"/api/v1/projects/{agents.project_id}/library")
    path = "/api/v1/libraries/" + metadata.json()["id"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(
            executor.map(
                lambda i: add(
                    client,
                    path,
                    files.attachments[i],
                    metadata.headers["etag"],
                    key=f"competing-{i}",
                ),
                range(2),
            )
        )
    assert sorted(response.status_code for response in responses) == [201, 412]
    winner = next(response.json() for response in responses if response.status_code == 201)
    current = client.get(path)
    assert (
        add(client, path, files.attachments[1], current.headers["etag"], key="second").status_code
        == 201
    )
    page = client.get(path + "/documents", params={"limit": 1}).json()
    before = client.get(path + "/index")
    edited = client.patch(
        path + "/documents/" + winner["document_id"],
        headers={
            "Idempotency-Key": "rename",
            "If-Match": before.headers["etag"],
        },
        json={"actor": {"kind": "commander"}, "changes": {"title": "New title"}},
    )
    assert edited.status_code == 200
    tail = client.get(
        path + "/documents", params={"limit": 1, "cursor": page["next_cursor"]}
    ).json()
    assert tail["snapshot"] == page["snapshot"]
    assert all(row["title"] == "Ledger [draft]" for row in page["items"] + tail["items"])


def test_rejected_library_commands_leave_no_orphan_document(
    formation_client, project_agents, attached_task, database
):
    client, agents, files = formation_client, project_agents, attached_task
    metadata = client.get(f"/api/v1/projects/{agents.project_id}/library")
    path = "/api/v1/libraries/" + metadata.json()["id"]
    unknown = add(client, path, {"hash": "0" * 64, "filename": "missing"}, metadata.headers["etag"])
    assert unknown.status_code == 422
    wrong_tag = client.get("/api/v1/libraries/shared").headers["etag"]
    assert (
        add(client, path, files.attachments[0], wrong_tag, key="wrong-library").status_code == 412
    )
    missing = client.patch(
        path + "/documents/" + str(uuid4()),
        headers={
            "Idempotency-Key": "missing",
            "If-Match": metadata.headers["etag"],
        },
        json={"actor": {"kind": "commander"}, "changes": {"title": "Absent"}},
    )
    assert missing.status_code == 404
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM formation.document").fetchone() == (0,)
        assert connection.execute(
            "SELECT count(*) FROM formation.document_in_library"
        ).fetchone() == (0,)
        assert connection.execute(
            "SELECT revision FROM formation.library WHERE id=%s", (metadata.json()["id"],)
        ).fetchone() == (1,)
