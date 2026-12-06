"""Node DELETE uses the durable protocol and the supervisor reconciles without a caller."""

import time

import httpx
import psycopg
from fastapi import FastAPI
from hangar.agent_registry import node_api
from hangar.agent_registry.node_removal import NodeRemoval
from test_hangar_removal_process import Fault
from test_hangar_removal_process import removal_case as removal_case
from wingman_wire.errors import install_errors


def test_delete_contract_replays_success_and_preserves_retired_history(
    formation_client, removal_case, hosting_database
):
    client, case = formation_client, removal_case
    app = FastAPI()
    app.state.settings, app.state.capabilities = case.directory.settings, []
    app.state.database, app.state.nodes = hosting_database, case.directory
    controller = NodeRemoval(case.directory, transport=httpx.ASGITransport(client.app))
    app.state.node_removal = controller
    node_api.configure(app)
    install_errors(app)

    async def journey():
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url="https://hangar.test",
            ) as peer:
                path = f"/api/v1/nodes/{case.target}"
                headers = {"Idempotency-Key": "remove", "If-Match": '"membership-2"'}
                response = await peer.request(
                    "DELETE", path, json={"actor": {"kind": "commander"}}, headers=headers
                )
                assert response.status_code == 200, response.text
                body = response.json()
                assert body["retired_coordinator_id"] == str(case.coordinator)
                replay = await peer.request(
                    "DELETE", path, json={"actor": {"kind": "commander"}}, headers=headers
                )
                assert replay.json() == body and replay.status_code == 200
                history = await peer.get(path)
                assert (
                    history.status_code == 200
                    and history.json()["retired_at"] == body["retired_at"]
                )
                conflict = await peer.request(
                    "DELETE",
                    path,
                    json={"actor": {"kind": "commander"}},
                    headers=headers | {"If-Match": '"membership-3"'},
                )
                assert (
                    conflict.status_code == 409
                    and conflict.json()["code"] == "idempotency_conflict"
                )
        finally:
            await controller.close()

    client.portal.call(journey)


def test_supervisor_reconciles_a_lost_commit_reply_without_an_api_retry(
    formation_client, removal_case, database
):
    client, case = formation_client, removal_case
    transport = Fault(client.app, "POST")
    controller = NodeRemoval(case.directory, transport=transport)
    supervisor = client.portal.start_task_soon(controller.run)
    try:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            row = client.portal.call(controller.process.read, case.operation_id)
            if row["state_id"] == 5:
                break
            if row["state_id"] == 4 and transport.lost:
                with psycopg.connect(database) as connection:
                    connection.execute(
                        "UPDATE hangar.node_retirement SET "
                        "last_attempt_at=clock_timestamp()-interval '3 seconds' WHERE id=%s",
                        (case.operation_id,),
                    )
            time.sleep(0.02)
        assert row["state_id"] == 5 and transport.lost
        assert row["response_status"] == 200
        with psycopg.connect(database) as connection:
            assert connection.execute(
                "SELECT membership_revision FROM hangar.cluster"
            ).fetchone() == (3,)
            assert connection.execute("SELECT count(*) FROM hangar.node_retirement").fetchone() == (
                1,
            )
    finally:
        supervisor.cancel()
        client.portal.call(controller.close)
