"""Catalog history remains immutable when current definitions change."""

from uuid import uuid4

import psycopg
import pytest


def create_template(connection):
    template_id = uuid4()
    connection.execute(
        "INSERT INTO hangar.agent_template (id,code,name,origin_id) VALUES (%s,%s,%s,2)",
        (template_id, "test-template", "Test template"),
    )
    revision_id = connection.execute(
        "INSERT INTO hangar.agent_template_revision "
        "(template_id,revision,name,instructions,default_model,default_effort) "
        "VALUES (%s,1,'Test template','Original instructions','model','low') RETURNING id",
        (template_id,),
    ).fetchone()[0]
    connection.execute(
        "INSERT INTO hangar.template_in_base_group (template_revision_id,base_group_id) "
        "VALUES (%s,4)",
        (revision_id,),
    )
    return template_id, revision_id


def test_template_edit_preserves_old_instructions_and_compatibility(database):
    with psycopg.connect(database) as connection:
        template_id, old_revision = create_template(connection)
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.agent_template SET name='Renamed',revision=2,updated_at=now() "
            "WHERE id=%s",
            (template_id,),
        )
        connection.execute(
            "INSERT INTO hangar.agent_template_revision "
            "(template_id,revision,name,instructions,default_model,default_effort) "
            "VALUES (%s,2,'Renamed','New instructions','other-model','high')",
            (template_id,),
        )
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT instructions,default_model,default_effort "
            "FROM hangar.agent_template_revision WHERE id=%s",
            (old_revision,),
        ).fetchone() == ("Original instructions", "model", "low")
        assert connection.execute(
            "SELECT base_group_id FROM hangar.template_in_base_group WHERE template_revision_id=%s",
            (old_revision,),
        ).fetchone() == (4,)
    for statement in [
        "UPDATE hangar.agent_template_revision SET instructions='changed' WHERE id=%s",
        "DELETE FROM hangar.agent_template_revision WHERE id=%s",
        "DELETE FROM hangar.template_in_base_group WHERE template_revision_id=%s",
    ]:
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
            connection.execute(statement, (old_revision,))


def test_current_template_cannot_reference_an_absent_or_mismatched_snapshot(database):
    with pytest.raises(psycopg.errors.ForeignKeyViolation), psycopg.connect(database) as connection:
        create_template(connection)
        connection.execute("UPDATE hangar.agent_template SET revision=2")
    with pytest.raises(psycopg.errors.ForeignKeyViolation), psycopg.connect(database) as connection:
        create_template(connection)
        connection.execute("UPDATE hangar.agent_template SET name='Different name'")
