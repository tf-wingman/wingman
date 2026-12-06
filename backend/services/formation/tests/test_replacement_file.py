"""A replacement's fresh thread receives recorded output references and exact immutable bytes."""

from uuid import UUID

import psycopg
from hangar.task_delivery.admission import accept_start
from test_attached_input import attached_task as attached_task
from test_review_lifecycle import active, start
from test_task_annotation import annotate
from test_task_replacement import confirmation, replacement
from test_task_replacement import successors as successors


def test_successor_carries_partial_output_files_into_its_own_conversation(
    formation_client, project_agents, attached_task, hosting_database, successors, database
):
    from formation.scheduling_dispatch.stops import stopped

    client, agents, fixture = formation_client, project_agents, attached_task
    task_id = fixture.frame.task_id
    start(client, agents.settings.node_id, fixture.frame)
    output = fixture.attachments[0] | {"filename": "partial-report.txt"}
    progress = annotate(
        client,
        task_id,
        key="partial-output",
        kind="progress",
        actor={"kind": "agent", "id": str(agents.drone)},
        payload={"comment": "Reconciliation is partially complete.", "attachments": [output]},
    )
    assert progress.status_code == 201, progress.text
    result = replacement(client, agents, task_id, successors)
    assert result.status_code == 201, result.text
    new_id = UUID(result.json()["successor_id"])
    client.portal.call(
        stopped,
        client.app.state.database,
        agents.settings.node_id,
        confirmation(database, "confirmed"),
    )
    frame = active(database, new_id)
    assert frame.payload.attachments[-1].model_dump(mode="json") == output
    assert progress.json()["entry_id"] in frame.payload.description
    assert not fixture.cache.directory.exists()

    async def accept():
        return await accept_start(
            hosting_database,
            fixture.settings,
            frame,
            files=fixture.cache,
        )

    accepted = client.portal.call(accept)
    with psycopg.connect(database) as connection:
        prompt, owner = connection.execute(
            "SELECT e.text,c.instance_id FROM hangar.conversation_entry e "
            "JOIN hangar.conversation c ON c.id=e.conversation_id WHERE e.id=%s",
            (accepted["input_entry_id"],),
        ).fetchone()
        assert owner == successors[0] and "partial-report.txt" in prompt
        assert progress.json()["entry_id"] in prompt
        assert connection.execute(
            "SELECT count(*) FROM hangar.file_in_conversation_entry WHERE conversation_entry_id=%s",
            (accepted["input_entry_id"],),
        ).fetchone() == (3,)
    assert (fixture.cache.directory / output["hash"]).read_bytes() == fixture.contents[0]
