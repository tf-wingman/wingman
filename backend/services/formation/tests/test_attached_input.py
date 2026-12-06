"""Real File Store reads gate Task acceptance and restore saved input before native work."""

import hashlib
import importlib
import json
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import psycopg
import pytest
import tomlkit
from file_store.app import create_app
from hangar.agent_harness.runtime import AgentHarness
from hangar.agent_registry.spawning import SpawnRequest, reserve
from hangar.coding_agent_connector.opencode import TurnResult
from hangar.task_delivery.admission import accept_start
from hangar.task_delivery.files import AttachmentCache
from test_task_create import project, task_payload
from wingman_wire.client import ServiceClient
from wingman_wire.errors import ApiError
from wingman_wire.protocol import Dispatch
from wingman_wire.settings import Settings


class ContentFault(httpx.AsyncBaseTransport):
    def __init__(self, app):
        self.inner = httpx.ASGITransport(app)
        self.failed_hash = None
        self.downloads = []

    async def handle_async_request(self, request):
        if request.url.path.endswith("/content") and request.method == "GET":
            self.downloads.append(request.url.path)
            if self.failed_hash and self.failed_hash in request.url.path:
                raise httpx.ReadTimeout("Download interrupted", request=request)
        return await self.inner.handle_async_request(request)


@pytest.fixture
def attached_task(
    formation_client, project_agents, hosting_database, tmp_path, monkeypatch, request
):
    client, agents = formation_client, project_agents
    settings = Settings(
        service="file_store",
        deployment_id=uuid4(),
        deployment_label="Input files",
        database={"dsn_env": "WINGMAN_FORMATION_TEST_DSN"},
        storage={"directory": str(tmp_path / "store")},
    )
    config = tmp_path / "files.toml"
    config.write_text(tomlkit.dumps(settings.model_dump(mode="json", exclude_none=True)))
    app = create_app(settings, config)
    lifecycle = app.router.lifespan_context(app)
    client.portal.call(lifecycle.__aenter__)
    transport = ContentFault(app)
    file_url = "https://files.test/api/v1"
    runtime_settings = agents.settings.model_copy(update={"file_store_url": file_url})
    client.app.state.settings = client.app.state.settings.model_copy(
        update={"file_store_url": file_url}
    )
    module = importlib.import_module("formation.task.create")
    monkeypatch.setattr(module, "ServiceClient", partial(ServiceClient, transport=transport))
    attachments, contents = [], []

    async def upload():
        async with ServiceClient(file_url, "file_store", transport=transport) as peer:
            for index in range(2):
                data = f"Signed ledger {index}\n".encode() * 5000
                digest = hashlib.sha256(data).hexdigest()
                response = await peer.http.put(f"files/{digest}/content", content=data)
                assert response.status_code == 201, response.text
                attachments.append({"hash": digest, "filename": f"ledger-{index}.txt"})
                contents.append(data)

    try:
        client.portal.call(upload)
        project(client, agents)
        body = task_payload(agents)
        body["payload"]["attachments"] = attachments
        secondary_settings = None
        if getattr(request, "param", None) == "review":
            secondary_settings = runtime_settings.model_copy(
                update={
                    "node_id": uuid4(),
                    "node_role": "secondary",
                    "ssh_host": "secondary",
                }
            )

            async def tester():
                async with hosting_database.transaction() as connection:
                    await connection.execute(
                        "INSERT INTO hangar.node "
                        "(id,cluster_id,ssh_user,ssh_host,role_id,https_base,identity_host) "
                        "VALUES (%s,%s,'owner','secondary',2,'https://secondary/api/v1','secondary')",
                        (secondary_settings.node_id, agents.settings.cluster_id),
                    )
                    definition = await (
                        await connection.execute(
                            "SELECT g.group_id,t.template_id,h.harness_id,a.workspace "
                            "FROM hangar.agent_instance a "
                            "JOIN hangar.agent_group_revision g ON g.id=a.group_revision_id "
                            "JOIN hangar.agent_template_revision t ON t.id=a.template_revision_id "
                            "JOIN hangar.harness_profile_revision h ON h.id=a.harness_revision_id "
                            "WHERE a.id=%s",
                            (agents.drone,),
                        )
                    ).fetchone()
                    instance = await reserve(
                        connection,
                        SpawnRequest(
                            actor={"kind": "commander"},
                            node_id=secondary_settings.node_id,
                            label="Secondary Tester",
                            **definition,
                            model="openai/gpt-6.1-terra",
                            effort="low",
                        ),
                        secondary_settings,
                    )
                    await connection.execute(
                        "INSERT INTO hangar.thread_binding "
                        "(instance_id,node_id,connector_id,provider_thread_ref) "
                        "VALUES (%s,%s,1,%s)",
                        (instance["instance_id"], secondary_settings.node_id, "secondary-thread"),
                    )
                    await connection.execute(
                        "UPDATE hangar.agent_instance SET status_id=2 WHERE id=%s",
                        (instance["instance_id"],),
                    )
                    return instance["instance_id"]

            body["tester_id"] = str(client.portal.call(tester))
            body["fixer_id"] = str(agents.drone)
        response = client.post("/api/v1/tasks", json=body, headers={"Idempotency-Key": "files"})
        assert response.status_code == 201, response.text

        # Read the immutable wire body, as the real dispatcher does.
        async def frame():
            async with client.app.state.database.transaction() as connection:
                return Dispatch.model_validate(
                    (
                        await (
                            await connection.execute("SELECT body FROM formation.dispatch")
                        ).fetchone()
                    )["body"]
                )

        cache = AttachmentCache(runtime_settings, directory=tmp_path / "cache", transport=transport)
        yield SimpleNamespace(
            frame=client.portal.call(frame),
            settings=runtime_settings,
            cache=cache,
            transport=transport,
            attachments=attachments,
            contents=contents,
            secondary_settings=secondary_settings,
        )
    finally:
        client.portal.call(lifecycle.__aexit__, None, None, None)


def test_incomplete_attachment_accepts_nothing_then_retries_the_original_input(
    formation_client, hosting_database, attached_task, database
):
    client, fixture = formation_client, attached_task
    fixture.transport.failed_hash = fixture.attachments[-1]["hash"]
    accept = partial(
        accept_start, hosting_database, fixture.settings, fixture.frame, files=fixture.cache
    )
    with pytest.raises(ApiError) as error:
        client.portal.call(accept)
    assert error.value.status == 503
    with psycopg.connect(database) as connection:
        for table in ("conversation_entry", "thread_turn", "task_delivery"):
            assert connection.execute(f"SELECT count(*) FROM hangar.{table}").fetchone() == (0,)
    fixture.transport.failed_hash = None
    saved = client.portal.call(accept)
    assert client.portal.call(accept) == saved
    with psycopg.connect(database) as connection:
        files = connection.execute(
            "SELECT hash,filename FROM hangar.file_in_conversation_entry "
            "WHERE conversation_entry_id=%s ORDER BY position",
            (saved["input_entry_id"],),
        ).fetchall()
        prompt = connection.execute(
            "SELECT text FROM hangar.conversation_entry WHERE id=%s", (saved["input_entry_id"],)
        ).fetchone()[0]
    assert files == [(item["hash"], item["filename"]) for item in fixture.attachments]
    for attachment, content in zip(fixture.attachments, fixture.contents, strict=True):
        path = fixture.cache.directory / attachment["hash"]
        assert path.read_bytes() == content and str(path) in prompt
    assert len(fixture.transport.downloads) == 3  # First file is reused on the retry.


def test_saved_input_waits_for_cache_recovery_before_invoking_the_provider(
    formation_client, hosting_database, attached_task, database
):
    client, fixture = formation_client, attached_task
    client.portal.call(
        partial(
            accept_start, hosting_database, fixture.settings, fixture.frame, files=fixture.cache
        )
    )
    for attachment in fixture.attachments:
        (fixture.cache.directory / attachment["hash"]).unlink()
    text = json.dumps({"kind": "done", "payload": {"comment": "Checked", "attachments": []}})
    provider = SimpleNamespace(
        settings=AsyncMock(return_value={"model": "openai/gpt-6.1-terra", "effort": "low"}),
        run_turn=AsyncMock(return_value=TurnResult(text, "end_turn", "native", None)),
    )
    worker = AgentHarness(
        hosting_database,
        fixture.settings,
        SimpleNamespace(bind=AsyncMock(return_value=(provider, SimpleNamespace()))),
        files=fixture.cache,
    )
    fixture.transport.failed_hash = fixture.attachments[0]["hash"]
    waiting = client.portal.call(worker.process, fixture.frame.dispatch_id)
    assert waiting["state"] == "pending" and waiting["attempted_at"] is None
    assert provider.run_turn.await_count == 0
    assert provider.settings.await_count == 0
    fixture.transport.failed_hash = None
    result = client.portal.call(worker.process, fixture.frame.dispatch_id)
    assert result["state"] == "completed" and provider.run_turn.await_count == 1
    for attachment, content in zip(fixture.attachments, fixture.contents, strict=True):
        assert (fixture.cache.directory / attachment["hash"]).read_bytes() == content
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM hangar.conversation_entry").fetchone() == (
            2,
        )


@pytest.mark.parametrize("published", [False, True])
def test_output_attachments_keep_exact_references_or_hold_an_unpublished_hash(
    formation_client, hosting_database, attached_task, database, published
):
    from formation.task.execution import delivery
    from hangar.task_delivery.outbox import TaskOutbox
    from hangar.task_delivery.state import refresh

    client, fixture = formation_client, attached_task
    data = b"Worker-produced result, independent of mutable workspace bytes.\n"
    digest = hashlib.sha256(data).hexdigest()
    attachment = {"hash": digest, "filename": "result.txt"}
    if published:

        async def upload():
            async with ServiceClient(
                fixture.settings.file_store_url, "file_store", transport=fixture.transport
            ) as peer:
                response = await peer.http.put(f"files/{digest}/content", content=data)
                assert response.status_code == 201, response.text

        client.portal.call(upload)
    saved = client.portal.call(
        partial(
            accept_start, hosting_database, fixture.settings, fixture.frame, files=fixture.cache
        )
    )
    text = json.dumps(
        {
            "kind": "done",
            "payload": {
                "comment": "Result uploaded",
                "attachments": [attachment],
            },
        }
    )
    provider = SimpleNamespace(
        settings=AsyncMock(return_value={"model": "openai/gpt-6.1-terra", "effort": "low"}),
        run_turn=AsyncMock(return_value=TurnResult(text, "end_turn", "native", None)),
    )
    worker = AgentHarness(
        hosting_database,
        fixture.settings,
        SimpleNamespace(bind=AsyncMock(return_value=(provider, SimpleNamespace()))),
        files=fixture.cache,
    )
    result = client.portal.call(worker.process, fixture.frame.dispatch_id)
    assert result["state"] == "completed" and result["output"] == text
    reports = client.portal.call(refresh, hosting_database, fixture.settings.node_id)
    client.portal.call(delivery, client.app.state.database, fixture.settings.node_id, reports[0])
    outbox = TaskOutbox(
        hosting_database,
        fixture.settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
        transport=httpx.ASGITransport(client.app),
    )
    assert client.portal.call(outbox.drain) == set()
    with psycopg.connect(database) as connection:
        output_files = connection.execute(
            "SELECT hash,filename FROM hangar.file_in_conversation_entry "
            "WHERE conversation_entry_id=%s",
            (result["output_entry_id"],),
        ).fetchall()
        queued = connection.execute(
            "SELECT state_id,error_code FROM hangar.task_outcome"
        ).fetchone()
        assert connection.execute(
            "SELECT sequence FROM hangar.conversation_entry ORDER BY sequence"
        ).fetchall() == [(1,), (2,)]
        assert saved["input_entry_id"] != result["output_entry_id"]
    task_url = f"/api/v1/tasks/{fixture.frame.task_id}"
    if published:
        assert output_files == [(digest, "result.txt")] and queued == (2, None)
        assert client.get(task_url).json()["status"] == "done"
        assert client.get(task_url + "/history").json()["items"][-1]["payload"]["attachments"] == [
            attachment
        ]
    else:
        assert output_files == [] and queued == (3, "unknown_attachment")
        assert client.get(task_url).json()["status"] == "in_progress"
        assert len(client.get(task_url + "/history").json()["items"]) == 2


@pytest.mark.parametrize("attached_task", ["review"], indirect=True)
def test_two_node_harnesses_exchange_exact_files_through_two_correction_rounds(
    formation_client, hosting_database, attached_task, tmp_path, database
):
    from pathlib import Path

    from formation.task.execution import delivery
    from hangar.task_delivery.outbox import TaskOutbox
    from hangar.task_delivery.state import refresh
    from test_review_lifecycle import active

    client, fixture = formation_client, attached_task
    secondary = fixture.secondary_settings
    nodes = {fixture.settings.node_id: fixture.settings, secondary.node_id: secondary}
    caches = {
        node_id: AttachmentCache(
            settings, directory=tmp_path / str(node_id), transport=fixture.transport
        )
        for node_id, settings in nodes.items()
    }
    version = 0
    submitted_bytes = {}
    seen_nodes = set()
    working_file = tmp_path / "mutable-output.txt"
    for index, kind in enumerate(
        [
            "submitted",
            "findings_submitted",
            "fix_submitted",
            "findings_submitted",
            "fix_submitted",
            "done",
        ]
    ):
        frame = active(database, fixture.frame.task_id)
        node_id = secondary.node_id if frame.role == "tester" else fixture.settings.node_id
        settings, cache = nodes[node_id], caches[node_id]
        wrong_node = next(value for key, value in nodes.items() if key != node_id)
        with pytest.raises(ApiError) as wrong:
            client.portal.call(accept_start, hosting_database, wrong_node, frame)
        assert wrong.value.body.code == "task_binding_mismatch"
        client.portal.call(partial(accept_start, hosting_database, settings, frame, files=cache))
        seen_nodes.add(node_id)
        links = {}
        if frame.role == "tester":
            subject = frame.handoff.fix or frame.handoff.submission
            links = {"evaluated_submission_id": str(subject.id)}
        elif frame.role == "fixer":
            subject = frame.handoff.submission
            links = {"findings_entry_id": str(frame.handoff.findings.id)}
        else:
            subject = None

        async def native(
            session,
            parts,
            dispatch_id,
            *,
            frame=frame,
            subject=subject,
            cache=cache,
            settings=settings,
            kind=kind,
            index=index,
            links=links,
            **kwargs,
        ):
            nonlocal version
            assert dispatch_id == str(frame.dispatch_id)
            context, _ = json.JSONDecoder().raw_decode(parts[0]["text"].split("Task input:\n")[1])
            if subject:
                reference = subject.payload.attachments[0]
                local = next(
                    item for item in context["local_attachments"] if item["hash"] == reference.hash
                )
                assert Path(local["path"]).parent == cache.directory
                assert Path(local["path"]).read_bytes() == submitted_bytes[reference.hash]
                assert working_file.read_bytes() == b"Changed after upload\n"
            attachments = []
            if frame.role != "tester":
                data = f"Submission version {version}\n".encode()
                working_file.write_bytes(data)
                digest = hashlib.sha256(data).hexdigest()
                async with ServiceClient(
                    settings.file_store_url, "file_store", transport=fixture.transport
                ) as peer:
                    response = await peer.http.put(
                        f"files/{digest}/content", content=working_file.read_bytes()
                    )
                    assert response.status_code == 201, response.text
                submitted_bytes[digest] = data
                attachments = [{"hash": digest, "filename": "deliverable.txt"}]
                working_file.write_bytes(b"Changed after upload\n")
                version += 1
            return TurnResult(
                json.dumps(
                    {
                        "kind": kind,
                        "payload": {"comment": f"Phase {index}", "attachments": attachments},
                        "links": links,
                    }
                ),
                "end_turn",
                f"native-{index}",
                None,
            )

        provider = SimpleNamespace(
            settings=AsyncMock(return_value={"model": "openai/gpt-6.1-terra", "effort": "low"}),
            run_turn=AsyncMock(side_effect=native),
        )
        harness = AgentHarness(
            hosting_database,
            settings,
            SimpleNamespace(bind=AsyncMock(return_value=(provider, SimpleNamespace()))),
            files=cache,
        )
        result = client.portal.call(harness.process, frame.dispatch_id)
        assert result["state"] == "completed"
        reports = client.portal.call(refresh, hosting_database, node_id)
        assert len(reports) == 1 and reports[0].dispatch_id == frame.dispatch_id
        client.portal.call(delivery, client.app.state.database, node_id, reports[0])
        outbox = TaskOutbox(
            hosting_database,
            settings.model_copy(update={"formation_url": "https://formation.test/api/v1"}),
            transport=httpx.ASGITransport(client.app),
        )
        client.portal.call(outbox.drain)
        assert provider.run_turn.await_count == 1
    assert seen_nodes == set(nodes) and version == 3
    route = f"/api/v1/tasks/{fixture.frame.task_id}"
    assert client.get(route).json()["status"] == "done"
    history = client.get(route + "/history").json()["items"]
    assert len(history) == 13
    for entry in history:
        if entry["kind"] in ("submitted", "fix_submitted"):
            ref = entry["payload"]["attachments"][0]
            assert ref["hash"] in submitted_bytes and ref["filename"] == "deliverable.txt"
