"""Native turn storage preserves input identity and prevents parallel executions per agent."""

from uuid import uuid4

import psycopg
import pytest


def input_entry(connection, job, sequence):
    return connection.execute(
        "INSERT INTO hangar.conversation_entry "
        "(conversation_id,sequence,kind_id,actor_kind_id,text) "
        "VALUES (%s,%s,1,3,'Prepared prompt') "
        "RETURNING id",
        (job.conversation_id, sequence),
    ).fetchone()[0]


def insert_turn(connection, job, entry):
    return connection.execute(
        "INSERT INTO hangar.thread_turn "
        "(request_id,request_fingerprint,instance_id,input_entry_id,model,effort) "
        "VALUES (%s,'fingerprint',%s,%s,'openai/gpt-6.1-terra','low') RETURNING id",
        (uuid4(), job.instance_id, entry),
    ).fetchone()[0]


def test_turn_identity_and_active_slot_survive_uncertain_execution(creation_job, database):
    job = creation_job
    with psycopg.connect(database) as connection:
        first = input_entry(connection, job, 1)
        second = input_entry(connection, job, 2)
        turn_id = insert_turn(connection, job, first)
        connection.execute(
            "UPDATE hangar.thread_turn SET attempted_at=now(),state_id=4 WHERE id=%s", (turn_id,)
        )
    with pytest.raises(psycopg.errors.UniqueViolation), psycopg.connect(database) as connection:
        insert_turn(connection, job, second)
    for statement in [
        "UPDATE hangar.thread_turn SET attempted_at=NULL WHERE id=%s",
        "UPDATE hangar.thread_turn SET request_id=uuidv7() WHERE id=%s",
        "UPDATE hangar.thread_turn SET model='different' WHERE id=%s",
        "DELETE FROM hangar.thread_turn WHERE id=%s",
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(statement, (turn_id,))
    with psycopg.connect(database) as connection:
        output = connection.execute(
            "INSERT INTO hangar.conversation_entry "
            "(conversation_id,sequence,kind_id,actor_kind_id,text) "
            "VALUES (%s,3,7,3,'Confirmed ended') RETURNING id",
            (job.conversation_id,),
        ).fetchone()[0]
        connection.execute(
            "UPDATE hangar.thread_turn SET state_id=3,completed_at=now(),output_entry_id=%s "
            "WHERE id=%s",
            (output, turn_id),
        )
        assert insert_turn(connection, job, second) != turn_id
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.thread_turn SET state_id=2,started_at=now() WHERE id=%s", (turn_id,)
        )
