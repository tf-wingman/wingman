"""Concurrent startup and rolling code changes preserve bound catalog history."""

import asyncio

import pytest
from hangar.agent_registry.builtins import load_catalog
from hangar.agent_registry.seed import DIRECT_CODEX_ID, seed_catalog
from psycopg import sql


async def test_repeated_concurrent_seed_preserves_exactly_one_builtin_catalog(hangar_db):
    await asyncio.gather(seed_catalog(hangar_db), seed_catalog(hangar_db))
    async with hangar_db.transaction() as connection:
        for table, expected in [
            ("agent_template", 11),
            ("agent_group", 5),
            ("harness_profile", 12),
        ]:
            count = await (
                await connection.execute(
                    sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier("hangar", table))
                )
            ).fetchone()
            assert count["n"] == expected
        rows = await (
            await connection.execute(
                "SELECT t.code,r.default_model,r.default_effort FROM hangar.agent_template t "
                "JOIN hangar.agent_template_revision r "
                "ON r.template_id=t.id AND r.revision=t.revision"
            )
        ).fetchall()
        defaults = {row["code"]: (row["default_model"], row["default_effort"]) for row in rows}
        assert defaults["hangar_administrator"] == ("openai/gpt-6.2-sol", "medium")
        assert defaults["accountant"] == ("openai/gpt-6.2-sol", "high")
        assert defaults["backend_developer"] == ("openai/gpt-6.1-sol", "medium")
        mismatched = await (
            await connection.execute(
                "SELECT count(*) AS n FROM hangar.agent_template t "
                "JOIN hangar.agent_template_revision r ON r.template_id=t.id "
                "AND r.revision=t.revision JOIN hangar.harness_profile h "
                "ON h.id=r.recommended_harness_id WHERE h.name <> t.name"
            )
        ).fetchone()
        assert mismatched["n"] == 0
        members = await (
            await connection.execute(
                "SELECT t.code,c.code AS connector FROM hangar.harness_profile_revision h "
                "JOIN hangar.coding_tool c ON c.id=h.connector_id "
                "JOIN hangar.template_in_harness_revision m ON m.harness_revision_id=h.id "
                "JOIN hangar.agent_template t ON t.id=m.template_id WHERE h.harness_id=%s",
                (DIRECT_CODEX_ID,),
            )
        ).fetchall()
        assert {row["code"] for row in members} == {
            "backend_developer",
            "frontend_developer",
            "fullstack_developer",
            "bug_squasher",
            "qa",
        }
        assert {row["connector"] for row in members} == {"codex"}


async def test_older_node_does_not_downgrade_newly_published_template(hangar_db):
    original = load_catalog()
    await seed_catalog(hangar_db, original)
    newer = original.model_copy(deep=True)
    target = next(template for template in newer.templates if template.code == "qa")
    old_text = target.instructions
    previous_revision = target.revision
    target.revision += 1
    target.instructions += "\nAdditional deployment instructions."
    await seed_catalog(hangar_db, newer)
    await seed_catalog(hangar_db, original)
    async with hangar_db.transaction() as connection:
        rows = await (
            await connection.execute(
                "SELECT revision,instructions FROM hangar.agent_template_revision "
                "WHERE template_id=%s ORDER BY revision",
                (target.id,),
            )
        ).fetchall()
        assert [(row["revision"], row["instructions"]) for row in rows] == [
            (previous_revision, old_text),
            (target.revision, target.instructions),
        ]
        current = await (
            await connection.execute(
                "SELECT revision FROM hangar.agent_template WHERE id=%s", (target.id,)
            )
        ).fetchone()
        assert current["revision"] == target.revision


async def test_changing_an_existing_packaged_revision_rolls_back(hangar_db):
    original = load_catalog()
    await seed_catalog(hangar_db, original)
    changed = original.model_copy(deep=True)
    changed.templates[0].revision = 2
    changed.templates[0].instructions += "Valid new revision before the failure."
    changed.templates[1].instructions += "Mutated without a revision."
    with pytest.raises(ValueError, match="revision increment"):
        await seed_catalog(hangar_db, changed)
    await seed_catalog(hangar_db, original)
    async with hangar_db.transaction() as connection:
        current = await (
            await connection.execute(
                "SELECT revision FROM hangar.agent_template WHERE id=%s",
                (changed.templates[0].id,),
            )
        ).fetchone()
        assert current["revision"] == 1
