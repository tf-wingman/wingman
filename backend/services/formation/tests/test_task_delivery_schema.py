"""Accepted input and first native-effect evidence cannot be rewritten on a delivery retry."""

import psycopg
import pytest
from psycopg.types.json import Jsonb
from wingman_wire.database import fingerprint


def test_delivery_preserves_exact_input_and_first_effect_evidence(
    formation_client, project_agents, accepted_task, database
):
    agents, task = project_agents, accepted_task
    with psycopg.connect(database) as connection:
        conversation = connection.execute(
            "SELECT id FROM hangar.conversation WHERE instance_id=%s", (agents.drone,)
        ).fetchone()[0]
        body = connection.execute("SELECT body FROM formation.dispatch").fetchone()[0]
        entry = connection.execute(
            "INSERT INTO hangar.conversation_entry "
            "(conversation_id,sequence,kind_id,actor_kind_id,text,task_id,dispatch_id,"
            "source_task_entry_id) "
            "VALUES (%s,1,1,3,'Exact prepared input',%s,%s,%s) RETURNING id",
            (conversation, task["task_id"], task["dispatch_id"], task["entry_id"]),
        ).fetchone()[0]
        delivery = connection.execute(
            "INSERT INTO hangar.task_delivery "
            "(dispatch_id,instance_id,node_id,task_id,source_entry_id,source_sequence,operation,"
            "request_fingerprint,body,input_entry_id) "
            "VALUES (%s,%s,%s,%s,%s,1,'start',%s,%s,%s) RETURNING id",
            (
                task["dispatch_id"],
                agents.drone,
                agents.settings.node_id,
                task["task_id"],
                task["entry_id"],
                fingerprint(body),
                Jsonb(body),
                entry,
            ),
        ).fetchone()[0]
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
        connection.execute("UPDATE hangar.task_delivery SET state_id=2 WHERE id=%s", (delivery,))
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.task_delivery SET state_id=2,attempted_at=clock_timestamp(),"
            "confirmed_at=clock_timestamp() WHERE id=%s",
            (delivery,),
        )
    for statement in [
        "UPDATE hangar.task_delivery SET body='{}' WHERE id=%s",
        "UPDATE hangar.task_delivery SET input_entry_id=NULL WHERE id=%s",
        "UPDATE hangar.task_delivery SET attempted_at=NULL WHERE id=%s",
        "UPDATE hangar.task_delivery SET confirmed_at=now() WHERE id=%s",
        "DELETE FROM hangar.task_delivery WHERE id=%s",
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(statement, (delivery,))
