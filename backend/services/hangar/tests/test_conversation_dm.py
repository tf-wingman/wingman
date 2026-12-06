"""Transcript platform filters refer to each original message, including its direct reply."""

import json
from urllib.parse import parse_qs

import httpx
import tomlkit
from fastapi.testclient import TestClient
from hangar.agent_harness.runtime import AgentHarness
from hangar.agent_harness.turn import CommanderText
from hangar.agent_registry.removal_blockers import local_blockers
from hangar.chat_adapter.discord import Discord
from hangar.chat_adapter.inbox import receive
from hangar.chat_adapter.outgoing import Outgoing
from hangar.chat_adapter.telegram import Telegram
from hangar.conversation import api
from pydantic import SecretStr
from test_chat_inbox import accounts, incoming
from test_discord_transport import Native
from test_harness_runtime import Runtime
from wingman_wire.http import create_service


def test_cross_platform_search_and_transcript_source_metadata(
    creation_job, administrator, tmp_path
):
    job = creation_job
    config = tmp_path / "transcript.toml"
    config.write_text(tomlkit.dumps(job.settings.model_dump(mode="json", exclude_none=True)))
    with TestClient(create_service("hangar", job.settings, config, api.configure)) as client:
        settings, telegram, discord = client.portal.call(accounts, job, administrator)
        first = client.portal.call(
            receive,
            job.database,
            settings,
            incoming(telegram, text="needle on Telegram").model_copy(update={"dm_id": "9001"}),
        )
        second = client.portal.call(
            receive,
            job.database,
            settings,
            incoming(discord, text="different text", sender="owner_discord").model_copy(
                update={"dm_id": "9002"}
            ),
        )
        runtime = Runtime()
        runtime.client.release.set()
        harness = AgentHarness(job.database, settings, runtime)
        turns = []
        for source, text in ((first, "needle on Telegram"), (second, "different text")):
            turns.append(
                client.portal.call(
                    harness.commander_text,
                    CommanderText(
                        request_id=source["id"],
                        instance_id=administrator,
                        text=text,
                        source_message_id=source["id"],
                    ),
                )
            )
        assert turns[0]["conversation_id"] == turns[1]["conversation_id"]
        route = f"/api/v1/conversations/{turns[0]['conversation_id']}/entries"
        response = client.get(route)
        assert response.status_code == 200, response.text
        entries = response.json()["items"]
        assert [item["dm"]["platform"] for item in entries] == ["telegram"] * 2 + ["discord"] * 2
        assert [item["dm"]["direction"] for item in entries] == ["inbound", "outbound"] * 2
        assert [item["source_message_id"] for item in entries] == [str(first["id"])] * 2 + [
            str(second["id"])
        ] * 2
        assert entries[1]["dm"]["account_id"] == str(telegram)
        assert entries[1]["dm"]["dm_id"] == "9001"
        assert entries[1]["dm"]["delivery_outcome"]["state"] == "pending"
        assert (
            client.get(
                "/api/v1/conversations",
                params={
                    "platform": "discord",
                    "q": "needle",
                    "kind": "input",
                },
            ).json()["items"]
            == []
        )
        found = client.get(
            "/api/v1/conversations",
            params={
                "platform": "telegram",
                "q": "needle",
                "kind": "input",
            },
        )
        assert found.status_code == 200, found.text
        assert [hit["sequence"] for hit in found.json()["items"][0]["matching_anchors"]] == [1]
        replies = client.get(
            "/api/v1/conversations", params={"platform": "discord", "kind": "result"}
        )
        assert [hit["sequence"] for hit in replies.json()["items"][0]["matching_anchors"]] == [4]
        assert client.get("/api/v1/conversations?platform=unknown").status_code == 422
        requests = []

        def platform(request):
            requests.append(request)
            if request.url.host == "api.telegram.org":
                return httpx.Response(200, json={"ok": True, "result": {"message_id": 501}})
            return httpx.Response(200, json={"id": "502"})

        async def deliver():
            adapters = {
                telegram: Telegram(
                    SecretStr("123:PRIVATE_BOT_TOKEN"), transport=httpx.MockTransport(platform)
                ),
                discord: Discord(
                    SecretStr("PRIVATE_BOT_TOKEN"),
                    client_factory=Native,
                    transport=httpx.MockTransport(platform),
                ),
            }
            try:
                async with job.database.transaction() as connection:
                    rows = await (
                        await connection.execute(
                            "SELECT id FROM hangar.outgoing_message ORDER BY created_at,id",
                        )
                    ).fetchall()
                    assert any(
                        item["kind"] == "chat_output"
                        for item in await local_blockers(connection, settings.node_id)
                    )
                outbox = Outgoing(job.database, settings, harness.files, adapters)
                for row in rows:
                    await outbox.process(row["id"])
                async with job.database.transaction() as connection:
                    assert not any(
                        item["kind"] == "chat_output"
                        for item in await local_blockers(connection, settings.node_id)
                    )
            finally:
                for adapter in adapters.values():
                    await adapter.close()

        client.portal.call(deliver)
        assert len(requests) == 2
        assert parse_qs(requests[0].content.decode())["chat_id"] == ["9001"]
        assert requests[1].url.path == "/api/v10/channels/9002/messages"
        assert json.loads(requests[1].content)["content"] == turns[1]["output"]
        fresh = client.get(route).json()["items"]
        assert [fresh[index]["delivery_state"] for index in (1, 3)] == ["delivered", "delivered"]
        assert fresh[1]["dm"]["delivery_outcome"]["external_message_ids"] == ["501"]
        assert fresh[3]["dm"]["delivery_outcome"]["external_message_ids"] == ["502"]
        frozen = client.get(route, params={"snapshot": response.json()["snapshot"]}).json()["items"]
        assert frozen == entries
        client.portal.call(harness.close)
