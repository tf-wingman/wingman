"""Both owners reconcile removal after lost HTTP replies without writing each other's rows."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from hangar.agent_registry.nodes import NodeDirectory
from hangar.agent_registry.removal_process import RemovalProcess
from hangar.agent_registry.removal_reservation import RemoveNode, prepare
from hangar.agent_registry.spawning import SpawnRequest, reserve


@pytest.fixture
def removal_case(formation_client, project_agents, hosting_database):
    client, agents = formation_client, project_agents
    target = uuid4()
    secondary = agents.settings.model_copy(update={"node_id": target, "node_role": "secondary"})

    async def create():
        async with hosting_database.transaction() as connection:
            await connection.execute(
                "INSERT INTO hangar.node "
                "(id,cluster_id,ssh_user,ssh_host,role_id,https_base,identity_host) "
                "VALUES (%s,%s,'owner','secondary',2,'https://secondary/api/v1','secondary')",
                (target, agents.settings.cluster_id),
            )
            await connection.execute("UPDATE hangar.cluster SET membership_revision=2")
            definition = await (
                await connection.execute(
                    "SELECT g.group_id,t.template_id,h.harness_id,a.workspace "
                    "FROM hangar.agent_instance a "
                    "JOIN hangar.agent_group_revision g ON g.id=a.group_revision_id "
                    "JOIN hangar.agent_template_revision t ON t.id=a.template_revision_id "
                    "JOIN hangar.harness_profile_revision h ON h.id=a.harness_revision_id "
                    "WHERE a.id=%s",
                    (agents.creator,),
                )
            ).fetchone()
            result = await reserve(
                connection,
                SpawnRequest(
                    actor={"kind": "commander"},
                    node_id=target,
                    label="Secondary Coordinator",
                    **definition,
                    model="openai/gpt-6.1-sol",
                    effort="low",
                ),
                secondary,
            )
            await connection.execute(
                "INSERT INTO hangar.thread_binding "
                "(instance_id,node_id,connector_id,provider_thread_ref) "
                "VALUES (%s,%s,1,'secondary-native-admin')",
                (result["instance_id"], target),
            )
            await connection.execute(
                "UPDATE hangar.agent_instance SET status_id=2 WHERE id=%s", (result["instance_id"],)
            )
            return result["instance_id"]

    coordinator = client.portal.call(create)
    settings = agents.settings.model_copy(update={"formation_url": "https://formation.test/api/v1"})
    directory = NodeDirectory(hosting_database, settings)
    request = RemoveNode(actor={"kind": "commander"})
    accepted = client.portal.call(prepare, directory, target, request, "remove", '"membership-2"')
    assert accepted[0] == 202
    return SimpleNamespace(
        directory=directory,
        target=target,
        coordinator=coordinator,
        request=request,
        operation_id=UUID(accepted[1]["operation_id"]),
        accepted=accepted,
    )


class Fault(httpx.AsyncBaseTransport):
    def __init__(self, app, method, *, before=None):
        self.inner, self.method, self.before = httpx.ASGITransport(app), method, before
        self.lost = False

    async def handle_async_request(self, request):
        response = await self.inner.handle_async_request(request)
        if (
            "retirement-fences" in request.url.path
            and request.method == self.method
            and not self.lost
        ):
            self.lost = True
            if self.before:
                self.before()
            await response.aread()
            await response.aclose()
            raise httpx.ReadError("Reply lost after peer commit", request=request)
        return response


@pytest.mark.parametrize("lost", [None, "PUT", "POST"])
def test_removal_reconciles_a_lost_fence_or_final_confirmation(
    formation_client, removal_case, database, lost
):
    client, case = formation_client, removal_case
    transport = Fault(client.app, lost)
    process = RemovalProcess(case.directory, transport=transport)
    first = client.portal.call(process.advance, case.operation_id)
    if lost:
        assert first == case.accepted
        with psycopg.connect(database) as connection:
            state, retired = connection.execute(
                "SELECT r.state_id,n.deleted_at FROM hangar.node_retirement r "
                "JOIN hangar.node n ON n.id=r.node_id"
            ).fetchone()
            assert state == (1 if lost == "PUT" else 4)
            assert (retired is not None) is (lost == "POST")
        restarted = RemovalProcess(case.directory, transport=httpx.ASGITransport(client.app))
        result = client.portal.call(restarted.advance, case.operation_id)
    else:
        result = first
    assert result[0] == 200 and result[1]["node_id"] == str(case.target)
    assert result[1]["retired_coordinator_id"] == str(case.coordinator)
    assert result[1]["membership_revision"] == 3
    assert (
        client.portal.call(
            prepare, case.directory, case.target, case.request, "remove", '"membership-2"'
        )
        == result
    )
    with psycopg.connect(database) as connection:
        connection.execute("SET TIME ZONE 'Pacific/Honolulu'")
        assert connection.execute("SELECT state_id FROM hangar.node_retirement").fetchone() == (5,)
        assert connection.execute("SELECT state_id FROM formation.retirement_fence").fetchone() == (
            3,
        )
        ended = connection.execute(
            "SELECT ended_at,end_reason FROM hangar.agent_instance WHERE id=%s",
            (case.coordinator,),
        ).fetchone()
        retired_at = datetime.fromisoformat(result[1]["retired_at"])
        assert retired_at.utcoffset() == timedelta(0)
        assert ended[0] == retired_at and ended[1] == "node_retired"
        assert connection.execute(
            "SELECT count(*) FROM hangar.conversation WHERE instance_id=%s", (case.coordinator,)
        ).fetchone() == (1,)


def test_membership_conflict_releases_both_fences_after_a_lost_release_reply(
    formation_client, removal_case, database
):
    client, case = formation_client, removal_case

    class MembershipChange(Fault):
        changed = False

        async def handle_async_request(self, request):
            response = await super().handle_async_request(request)
            if (
                request.method == "PUT"
                and "retirement-fences" in request.url.path
                and not self.changed
            ):
                self.changed = True
                with psycopg.connect(database) as connection:
                    connection.execute("UPDATE hangar.cluster SET membership_revision=3")
            return response

    transport = MembershipChange(client.app, "DELETE")
    process = RemovalProcess(case.directory, transport=transport)
    assert client.portal.call(process.advance, case.operation_id) == case.accepted
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT state_id FROM hangar.node_retirement").fetchone() == (2,)
        assert connection.execute("SELECT state_id FROM formation.retirement_fence").fetchone() == (
            2,
        )
        assert connection.execute(
            "SELECT spawning_fenced FROM hangar.node WHERE id=%s", (case.target,)
        ).fetchone() == (True,)
    restarted = RemovalProcess(case.directory, transport=httpx.ASGITransport(client.app))
    status, body = client.portal.call(restarted.advance, case.operation_id)
    assert status == 412 and body["code"] == "membership_changed" and body["current_revision"] == 3
    with psycopg.connect(database) as connection:
        assert connection.execute("SELECT state_id FROM hangar.node_retirement").fetchone() == (3,)
        assert connection.execute(
            "SELECT spawning_fenced,removal_operation_id,deleted_at FROM hangar.node WHERE id=%s",
            (case.target,),
        ).fetchone() == (False, None, None)
        assert connection.execute(
            "SELECT ended_at FROM hangar.agent_instance WHERE id=%s", (case.coordinator,)
        ).fetchone() == (None,)
