"""Recall uses original Commander sources and retains append-only correction lineage."""

import asyncio
from types import SimpleNamespace
from uuid import UUID, uuid4

import psycopg
import pytest
import tomlkit
from fastapi.testclient import TestClient
from hangar.agent_registry.spawning import SpawnRequest, reserve
from hangar.chat_adapter.inbox import Incoming, bind_account, receive
from hangar.conversation.record import EntryDraft, append
from hangar.shared_memory import api
from hangar.shared_memory.models import ProposeMemory
from hangar.shared_memory.store import propose
from wingman_wire.errors import ApiError
from wingman_wire.http import create_service


@pytest.fixture
def memory_client(creation_job, administrator, tmp_path):
    job = creation_job
    settings = job.settings.model_copy(update={"commander_handles": {"telegram": "owner"}})
    config = tmp_path / "memory.toml"
    config.write_text(tomlkit.dumps(settings.model_dump(mode="json", exclude_none=True)))
    # Exercise the production memory routes and common HTTP contracts without launching a model.
    with TestClient(create_service("hangar", settings, config, api.configure)) as client:
        account = client.portal.call(
            bind_account, job.database, settings, administrator, "telegram", "memory-bot"
        )

        def original(text):
            return client.portal.call(
                receive,
                job.database,
                settings,
                Incoming(
                    account_id=account,
                    message_id=str(uuid4()),
                    dm_id="owner-dm",
                    sender_handle="owner",
                    text=text,
                    attachments=[],
                ),
            )["id"]

        yield SimpleNamespace(
            client=client,
            job=job,
            administrator=administrator,
            settings=settings,
            original=original,
        )


def body(
    data, source, *, text="The deployment checklist", term="tape", certainty="tentative", **fields
):
    return {
        "actor": {"kind": "agent", "id": str(data.administrator)},
        "kind": "dictionary",
        "text": text,
        "term": term,
        "scope": "cluster",
        "project_id": None,
        "certainty": certainty,
        "source_message_id": str(source),
        "supporting_text": "tape",
        "supersedes_id": None,
        **fields,
    }


def post(data, payload, key=None):
    return data.client.post(
        "/api/v1/memory", json=payload, headers={"Idempotency-Key": key or str(uuid4())}
    )


def test_dictionary_confirmation_correction_lineage_and_historical_citation(
    memory_client, database
):
    data = memory_client
    source = data.original("The tape needs every deployment step checked.")
    payload = body(data, source)
    tentative = post(data, payload, "first")
    assert tentative.status_code == 201, tentative.text
    old = tentative.json()
    assert old["source_message_id"] == str(source) and old["certainty"] == "tentative"
    assert post(data, payload, "first").json() == old
    conflict = post(data, payload | {"text": "Different meaning"}, "first")
    assert conflict.status_code == 409 and conflict.json()["code"] == "idempotency_conflict"
    confirmed_source = data.original("By tape I mean the deployment checklist, confirmed.")
    correction = post(
        data, body(data, confirmed_source, certainty="confirmed", supersedes_id=old["id"])
    )
    assert correction.status_code == 201, correction.text
    current = correction.json()
    assert current["supersedes_id"] == old["id"]
    recalled = data.client.get("/api/v1/memory", params={"term": "TAPE"})
    assert recalled.status_code == 200 and recalled.json()["items"] == [current]
    assert data.client.get("/api/v1/memory/" + old["id"]).json() == old
    assert (
        data.client.get("/api/v1/memory", params={"certainty": "tentative"}).json()["items"] == []
    )
    assert data.client.get("/api/v1/memory", params={"q": "deployment checklist"}).json()[
        "items"
    ] == [current]
    stale = post(data, body(data, confirmed_source, supersedes_id=old["id"]))
    assert stale.status_code == 409 and stale.json()["code"] == "memory_already_corrected"
    with psycopg.connect(database) as connection:
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                "UPDATE hangar.shared_memory SET text='rewrite' WHERE id=%s", (old["id"],)
            )


def test_prompts_outputs_and_invented_support_are_ineligible_sources(memory_client):
    data = memory_client
    source = data.original("Remember to use UTC timestamps. tape")

    async def other_entries():
        async with data.job.database.transaction() as connection:
            conversation = await (
                await connection.execute(
                    "SELECT id FROM hangar.conversation WHERE instance_id=%s",
                    (data.administrator,),
                )
            ).fetchone()
            return [
                await append(
                    connection,
                    conversation["id"],
                    EntryDraft(
                        kind=kind,
                        actor=actor,
                        text="Remember to use UTC timestamps. tape",
                        attachments=[],
                    ),
                )
                for kind, actor in (
                    ("input", {"kind": "commander"}),
                    ("result", {"kind": "agent", "id": data.administrator}),
                )
            ]

    entries = data.client.portal.call(other_entries)
    for entry in entries:
        failed = post(data, body(data, entry["id"]))
        assert failed.status_code == 422 and failed.json()["code"] == "invalid_memory_source"
    invented = post(data, body(data, source, supporting_text="User explicitly said something else"))
    assert invented.status_code == 422
    unsupported = post(data, body(data, source, kind="acknowledgement", term=None))
    assert unsupported.status_code == 422
    assert data.client.get("/api/v1/memory").json()["items"] == []


def test_recall_pages_remain_coherent_when_a_memory_is_corrected(memory_client):
    data = memory_client
    source = data.original("tape. Always use UTC timestamps. Prefer concise reports.")
    old = post(data, body(data, source)).json()
    for text in ("Use UTC timestamps", "Prefer concise reports"):
        response = post(
            data,
            body(
                data,
                source,
                kind="preference",
                term=None,
                text=text,
                certainty="confirmed",
                supporting_text="Always use UTC",
            ),
        )
        assert response.status_code == 201, response.text
    first = data.client.get("/api/v1/memory?limit=1").json()
    new_source = data.original("tape means the entire delivery checklist.")
    new = post(data, body(data, new_source, certainty="confirmed", supersedes_id=old["id"])).json()
    frozen = list(first["items"])
    cursor = first["next_cursor"]
    while cursor:
        page = data.client.get("/api/v1/memory", params={"limit": 1, "cursor": cursor}).json()
        assert page["snapshot"] == first["snapshot"]
        frozen.extend(page["items"])
        cursor = page["next_cursor"]
    assert old in frozen and new not in frozen
    current = data.client.get("/api/v1/memory").json()["items"]
    assert old not in current and new in current and len(current) == 3
    mismatch = data.client.get(
        "/api/v1/memory",
        params={
            "q": "other",
            "cursor": first["next_cursor"],
        },
    )
    assert mismatch.status_code == 422
    assert data.client.get("/api/v1/memory?invented=value").status_code == 422


def test_scope_and_subject_validation(memory_client):
    data = memory_client
    source = data.original("tape")
    for fields in (
        {"kind": "preference"},
        {"term": None},
        {"scope": "project"},
        {"text": "  "},
        {"actor": {"kind": "system"}},
    ):
        assert post(data, body(data, source, **fields)).status_code == 422
    missing_project = post(data, body(data, source, scope="project", project_id=str(uuid4())))
    assert (
        missing_project.status_code == 422 and missing_project.json()["code"] == "unknown_project"
    )
    root = post(data, body(data, source)).json()
    renamed = post(data, body(data, source, term="different subject", supersedes_id=root["id"]))
    assert renamed.status_code == 422 and renamed.json()["code"] == "memory_subject_changed"
    assert data.client.get(f"/api/v1/memory/{uuid4()}").status_code == 404


async def test_two_corrections_cannot_both_replace_the_same_interpretation(
    creation_job, administrator
):
    job = creation_job
    settings = job.settings.model_copy(update={"commander_handles": {"telegram": "owner"}})
    account = await bind_account(job.database, settings, administrator, "telegram", "memory-bot")
    source = await receive(
        job.database,
        settings,
        Incoming(
            account_id=account,
            message_id="first",
            dm_id="owner",
            sender_handle="owner",
            text="tape means the delivery checklist",
            attachments=[],
        ),
    )
    request = ProposeMemory(
        actor={"kind": "agent", "id": administrator},
        kind="dictionary",
        text="Delivery checklist",
        term="tape",
        scope="cluster",
        certainty="tentative",
        source_message_id=source["id"],
        supporting_text="tape",
    )
    _, root = await propose(job.database, settings, request, "root")
    changes = request.model_copy(
        update={"supersedes_id": UUID(root["id"]), "certainty": "confirmed"}
    )
    results = await asyncio.gather(
        *(propose(job.database, settings, changes, key) for key in ("one", "two")),
        return_exceptions=True,
    )
    assert sum(isinstance(result, tuple) for result in results) == 1
    failure = next(result for result in results if isinstance(result, ApiError))
    assert failure.body.code == "memory_already_corrected"


def test_project_recall_includes_cluster_knowledge_and_excludes_other_projects(memory_client):
    data = memory_client
    project_id = uuid4()

    async def project_fixture():
        async with data.job.database.transaction() as connection:
            definitions = await (
                await connection.execute(
                    "SELECT t.id AS template_id,r.recommended_harness_id AS harness_id,g.group_id "
                    "FROM hangar.agent_template t JOIN hangar.agent_template_revision r "
                    "ON r.template_id=t.id AND r.revision=t.revision "
                    "JOIN hangar.agent_group_revision g ON g.base_group_id=3 "
                    "WHERE t.code='project_manager'",
                )
            ).fetchone()
            manager = await reserve(
                connection,
                SpawnRequest(
                    actor={"kind": "commander"},
                    node_id=data.settings.node_id,
                    label="Audit Manager",
                    **definitions,
                    project_id=project_id,
                    workspace=data.job.request.workspace,
                    model="openai/gpt-6.1-sol",
                    effort="low",
                ),
                data.settings,
            )
            await connection.execute(
                "INSERT INTO formation.project (id,name,workspace,project_manager_id,creator_id) "
                "VALUES (%s,'Audit',%s,%s,%s)",
                (
                    project_id,
                    data.job.request.workspace,
                    manager["instance_id"],
                    data.administrator,
                ),
            )

    data.client.portal.call(project_fixture)
    source = data.original(
        "tape usually means deployment; for Audit, tape means the tax checklist."
    )
    global_memory = post(data, body(data, source, certainty="confirmed")).json()
    scoped = post(
        data,
        body(
            data,
            source,
            text="The tax checklist",
            scope="project",
            project_id=str(project_id),
            certainty="confirmed",
        ),
    )
    assert scoped.status_code == 201, scoped.text
    assert data.client.get("/api/v1/memory?term=tape").json()["items"] == [global_memory]
    applicable = data.client.get(
        "/api/v1/memory", params={"project_id": str(project_id), "term": "tape"}
    )
    assert applicable.json()["items"] == [scoped.json(), global_memory]
    other = data.client.get("/api/v1/memory", params={"project_id": str(uuid4())})
    assert other.json()["items"] == [global_memory]
