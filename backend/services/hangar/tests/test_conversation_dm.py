"""Transcript platform filters refer to each original message, including its direct reply."""

import tomlkit
from fastapi.testclient import TestClient
from hangar.agent_harness.runtime import AgentHarness
from hangar.agent_harness.turn import CommanderText
from hangar.chat_adapter.inbox import receive
from hangar.conversation import api
from test_chat_inbox import accounts, incoming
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
            receive, job.database, settings, incoming(telegram, text="needle on Telegram")
        )
        second = client.portal.call(
            receive,
            job.database,
            settings,
            incoming(discord, text="different text", sender="owner_discord"),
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
        assert entries[1]["dm"]["dm_id"] == f"dm-{telegram}"
        assert entries[1]["dm"]["delivery_outcome"] is None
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
        client.portal.call(harness.close)
