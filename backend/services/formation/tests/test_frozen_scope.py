"""The first submission freezes its Task requirements and cannot point into another Task."""

from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb


def test_submitted_requirements_and_anchor_remain_frozen(
    formation_client, project_agents, accepted_task, database
):
    agents, task = project_agents, accepted_task
    with psycopg.connect(database) as connection:
        entry = connection.execute(
            "INSERT INTO formation.task_entry "
            "(task_id,sequence,kind_id,actor_kind_id,actor_agent_id,role_id,"
            "from_status_id,to_status_id,payload) "
            'VALUES (%s,2,3,2,%s,1,2,3,\'{"comment":"Output","attachments":[]}\') RETURNING id',
            (task["task_id"], agents.drone),
        ).fetchone()[0]
        connection.execute(
            "UPDATE formation.task SET frozen_scope_entry_id=%s,frozen_scope=effective_payload,"
            "current_submission_id=%s WHERE id=%s",
            (entry, entry, task["task_id"]),
        )
    for field, value in [
        ("frozen_scope_entry_id", uuid4()),
        ("frozen_scope", Jsonb({"title": "Changed", "description": "Other", "attachments": []})),
        (
            "effective_payload",
            Jsonb({"title": "Changed", "description": "Other", "attachments": []}),
        ),
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(
                f"UPDATE formation.task SET {field}=%s WHERE id=%s", (value, task["task_id"])
            )
    with pytest.raises(psycopg.errors.ForeignKeyViolation), psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE formation.task SET current_submission_id=%s WHERE id=%s",
            (uuid4(), task["task_id"]),
        )
