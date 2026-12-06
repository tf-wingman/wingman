"""A transcript snapshot freezes delivery evidence and late Task links together."""

from formation.task.execution import delivery
from hangar.conversation.views import WindowQuery
from hangar.conversation.window import window
from hangar.task_delivery.outbox import TaskOutbox
from test_hangar_outbox import LostResponse, allow_retry
from test_hangar_outbox import native_outcome as native_outcome


def test_outcome_delivery_state_and_task_link_share_the_transcript_snapshot(
    formation_client,
    project_agents,
    hosting_database,
    native_outcome,
    database,
):
    client, agents, native = formation_client, project_agents, native_outcome
    client.portal.call(delivery, client.app.state.database, agents.settings.node_id, native.report)

    async def transcript(snapshot=None):
        async with hosting_database.transaction() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            return await window(
                hosting_database,
                connection,
                agents.settings.cluster_id,
                native.result["conversation_id"],
                WindowQuery(snapshot=snapshot),
            )

    before = client.portal.call(transcript)
    assert [row["delivery_state"] for row in before["items"]] == ["started", "accepted"]
    assert before["items"][1]["task_ref"]["entry_id"] is None
    outbox = TaskOutbox(
        hosting_database,
        agents.settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
        transport=LostResponse(client.app),
    )
    assert client.portal.call(outbox.drain) == set()
    unconfirmed = client.portal.call(transcript)
    assert unconfirmed["items"][1]["delivery_state"] == "uncertain"
    assert unconfirmed["items"][1]["task_ref"]["entry_id"] is None
    allow_retry(database)
    assert client.portal.call(outbox.drain) == set()
    acknowledged = client.portal.call(transcript)
    assert acknowledged["items"][1]["delivery_state"] == "delivered"
    assert acknowledged["items"][1]["task_ref"]["entry_id"]
    frozen = client.portal.call(transcript, before["snapshot"])
    assert frozen == before
    assert native.provider.run_turn.await_count == 1
