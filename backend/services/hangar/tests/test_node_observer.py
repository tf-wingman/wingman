"""Health observations distinguish a serving identity from unreachable or mismatched endpoints."""

from datetime import UTC, datetime
from uuid import uuid4

import httpx
from hangar.agent_registry.node_observer import NodeObserver


def metadata(job):
    return {
        "service": "hangar",
        "deployment": {"id": str(uuid4()), "label": "Node"},
        "api_major": 1,
        "server_time": datetime.now(UTC).isoformat(),
        "capabilities": [],
        "public_web_bases": {},
        "node": {"id": str(job.settings.node_id), "label": "Node"},
        "cluster": {"id": str(job.settings.cluster_id), "label": "Cluster"},
    }


async def test_observations_keep_all_results_and_graceful_stop(creation_job):
    job = creation_job
    observer = NodeObserver(
        job.database,
        job.settings,
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=metadata(job))),
    )
    await observer.probe()
    wrong = metadata(job)
    wrong["node"]["id"] = str(uuid4())
    observer.transport = httpx.MockTransport(lambda request: httpx.Response(200, json=wrong))
    await observer.probe()

    def unavailable(request):
        raise httpx.ConnectError("Simulated unavailable listener", request=request)

    observer.transport = httpx.MockTransport(unavailable)
    await observer.probe()
    await observer.stop()
    async with job.database.transaction() as connection:
        rows = await (
            await connection.execute(
                "SELECT r.code,o.error_code FROM hangar.node_observation o "
                "JOIN hangar.node_reachability r ON r.id=o.reachability_id "
                "WHERE o.node_id=%s ORDER BY o.observed_at,o.id",
                (job.settings.node_id,),
            )
        ).fetchall()
    assert rows == [
        {"code": "reachable", "error_code": None},
        {"code": "offline", "error_code": "node_api_mismatch"},
        {"code": "offline", "error_code": "node_https_unreachable"},
        {"code": "offline", "error_code": "service_stopped"},
    ]


async def test_unadmitted_secondary_does_not_publish_member_observations(creation_job):
    def unexpected(request):
        raise AssertionError("An unadmitted node must not probe a member endpoint")

    settings = creation_job.settings.model_copy(
        update={"node_id": uuid4(), "node_role": "secondary"}
    )
    observer = NodeObserver(
        creation_job.database, settings, transport=httpx.MockTransport(unexpected)
    )
    await observer.probe()
    await observer.stop()
    async with creation_job.database.transaction() as connection:
        rows = await (await connection.execute("SELECT id FROM hangar.node_observation")).fetchall()
    assert rows == []
