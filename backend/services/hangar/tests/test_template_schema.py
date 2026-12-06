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


def test_group_clone_keeps_exact_source_revision_and_template_membership(database):
    with psycopg.connect(database) as connection:
        template_id, _ = create_template(connection)
        group_id = connection.execute(
            "INSERT INTO hangar.agent_group (name,origin_id) VALUES ('Research',2) RETURNING id"
        ).fetchone()[0]
        revision_id = connection.execute(
            "INSERT INTO hangar.agent_group_revision "
            "(group_id,revision,name,description,base_group_id) "
            "VALUES (%s,1,'Research','Project research drones',4) RETURNING id",
            (group_id,),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO hangar.template_in_group_revision (template_id,group_revision_id) "
            "VALUES (%s,%s)",
            (template_id, revision_id),
        )
    with psycopg.connect(database) as connection:
        clone_id = connection.execute(
            "INSERT INTO hangar.agent_group (name,origin_id,source_id,source_revision) "
            "VALUES ('Clone',2,%s,1) RETURNING id",
            (group_id,),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO hangar.agent_group_revision "
            "(group_id,revision,name,description,base_group_id) "
            "VALUES (%s,1,'Clone','Cloned research group',4)",
            (clone_id,),
        )
        connection.execute(
            "UPDATE hangar.agent_group SET deleted_at=now() WHERE id=%s", (group_id,)
        )
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT source_id,source_revision FROM hangar.agent_group WHERE id=%s",
            (clone_id,),
        ).fetchone() == (group_id, 1)
        assert connection.execute(
            "SELECT template_id FROM hangar.template_in_group_revision WHERE group_revision_id=%s",
            (revision_id,),
        ).fetchone() == (template_id,)
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.agent_group_revision SET base_group_id=2 WHERE id=%s", (revision_id,)
        )
    with pytest.raises(psycopg.errors.RestrictViolation), psycopg.connect(database) as connection:
        connection.execute("DELETE FROM hangar.agent_group WHERE id=%s", (group_id,))


def test_harness_profile_defaults_are_versioned_independently_of_the_template(database):
    with psycopg.connect(database) as connection:
        template_id, _ = create_template(connection)
        harness_id = connection.execute(
            "INSERT INTO hangar.harness_profile (name,origin_id) VALUES ('OpenCode',2) RETURNING id"
        ).fetchone()[0]
        original = connection.execute(
            "INSERT INTO hangar.harness_profile_revision "
            "(harness_id,revision,name,description,connector_id,instructions,"
            "default_model,default_effort) VALUES (%s,1,'OpenCode','Runtime',1,'',"
            "'openai/gpt-6.1-sol','medium') RETURNING id",
            (harness_id,),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO hangar.template_in_harness_revision (template_id,harness_revision_id) "
            "VALUES (%s,%s)",
            (template_id, original),
        )
    with psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.harness_profile SET revision=2,updated_at=now() WHERE id=%s",
            (harness_id,),
        )
        connection.execute(
            "INSERT INTO hangar.harness_profile_revision "
            "(harness_id,revision,name,description,connector_id,instructions,"
            "default_model,default_effort) VALUES (%s,2,'OpenCode','Updated runtime',1,"
            "'Additional instructions','openai/gpt-6.2-sol','high')",
            (harness_id,),
        )
    with psycopg.connect(database) as connection:
        assert connection.execute(
            "SELECT instructions,default_model,default_effort "
            "FROM hangar.harness_profile_revision WHERE id=%s",
            (original,),
        ).fetchone() == ("", "openai/gpt-6.1-sol", "medium")
        assert connection.execute(
            "SELECT default_model,default_effort FROM hangar.agent_template_revision "
            "WHERE template_id=%s",
            (template_id,),
        ).fetchone() == ("model", "low")
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(database) as connection:
        connection.execute(
            "UPDATE hangar.harness_profile_revision SET default_effort='low' WHERE id=%s",
            (original,),
        )
