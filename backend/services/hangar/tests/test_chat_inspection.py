"""Operators can inspect originals and blockers without releasing or rewriting them."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
import tomlkit
from fastapi.testclient import TestClient
from hangar.chat_adapter import api
from hangar.chat_adapter.inbox import receive
from test_chat_inbox import accounts, incoming
from wingman_wire.http import create_service


@pytest.fixture
def chat_client(creation_job, administrator, tmp_path):
    job = creation_job
    config = tmp_path / "chat.toml"
    config.write_text(tomlkit.dumps(job.settings.model_dump(mode="json", exclude_none=True)))
    with TestClient(create_service("hangar", job.settings, config, api.configure)) as client:
        settings, telegram, discord = client.portal.call(accounts, job, administrator)

        def original(account=None, **fields):
            return client.portal.call(
                receive, job.database, settings, incoming(account or telegram, **fields)
            )["id"]

        yield SimpleNamespace(
            client=client,
            job=job,
            administrator=administrator,
            settings=settings,
            telegram=telegram,
            discord=discord,
            original=original,
        )


def test_stalled_original_and_blocked_ready_message_are_inspectable(chat_client):
    data = chat_client
    first = data.original(files=[{"filename": "contract.pdf", "remote_id": "vendor-file"}])
    second = data.original(data.discord, sender="owner_discord", text="Also check termination")

    async def stall():
        async with data.job.database.transaction() as connection:
            await connection.execute(
                "UPDATE hangar.inbound_delivery SET state_id=4,error_code=%s,"
                "attempt_count=1,last_attempt_at=clock_timestamp() WHERE message_id=%s",
                ("platform_file_unavailable", first),
            )

    data.client.portal.call(stall)
    response = data.client.get("/api/v1/chat/inbox")
    assert response.status_code == 200, response.text
    original, later = response.json()["items"]
    assert original["id"] == str(first) and original["state"] == "stalled"
    assert original["text"] == "Original text" and original["prepared_entry_id"] is None
    assert original["attachments"] == [{"position": 0, "filename": "contract.pdf", "hash": None}]
    assert original["error_code"] == "platform_file_unavailable"
    assert original["attempt_count"] == 1 and original["last_attempt_at"] is not None
    assert original["blocked_by_message_id"] is None
    assert later["id"] == str(second) and later["state"] == "ready"
    assert later["blocked_by_message_id"] == str(first) and later["platform"] == "discord"
    assert data.client.get(f"/api/v1/chat/inbox/{first}").json() == original
    assert data.client.get("/api/v1/chat/inbox?state=stalled").json()["items"] == [original]
    assert data.client.get("/api/v1/chat/inbox?platform=discord").json()["items"] == [later]
    assert data.client.get("/api/v1/chat/inbox", params={"account_id": str(data.telegram)}).json()[
        "items"
    ] == [original]
    assert (
        data.client.get("/api/v1/chat/inbox", params={"node_id": str(uuid4())}).json()["items"]
        == []
    )
    assert data.client.get(f"/api/v1/chat/inbox/{uuid4()}").status_code == 404
    assert data.client.get("/api/v1/chat/inbox?invented=value").status_code == 422
    assert data.client.get("/api/v1/chat/inbox?state=sending").status_code == 422
    # The inspection endpoint cannot discard the blocked original or change its disposition.
    assert data.client.delete(f"/api/v1/chat/inbox/{first}").status_code == 405
    assert data.client.get(f"/api/v1/chat/inbox/{first}").json() == original


def test_inbox_snapshot_freezes_delivery_and_cluster_boundary(chat_client):
    data = chat_client
    first, second = data.original(), data.original(message_id="2")
    response = data.client.get("/api/v1/chat/inbox?limit=1")
    assert response.status_code == 200, response.text
    snapshot = response.json()
    assert snapshot["items"][0]["id"] == str(first)

    async def mutate():
        async with data.job.database.transaction() as connection:
            await connection.execute(
                "UPDATE hangar.inbound_delivery SET error_code='busy',attempt_count=2 "
                "WHERE message_id=%s",
                (second,),
            )

    data.client.portal.call(mutate)
    page = data.client.get(
        "/api/v1/chat/inbox", params={"limit": 1, "cursor": snapshot["next_cursor"]}
    ).json()
    assert page["snapshot"] == snapshot["snapshot"]
    assert page["items"][0]["id"] == str(second)
    assert page["items"][0]["error_code"] is None and page["items"][0]["attempt_count"] == 0
    current = data.client.get(f"/api/v1/chat/inbox/{second}").json()
    assert current["error_code"] == "busy" and current["attempt_count"] == 2
    mismatch = data.client.get(
        "/api/v1/chat/inbox", params={"cursor": snapshot["next_cursor"], "platform": "telegram"}
    )
    assert mismatch.status_code == 422 and mismatch.json()["code"] == "cursor_query_mismatch"
    app = data.client.app
    app.state.settings = data.job.settings.model_copy(update={"cluster_id": uuid4()})
    assert data.client.get("/api/v1/chat/inbox").json()["items"] == []
    assert data.client.get(f"/api/v1/chat/inbox/{first}").status_code == 404
