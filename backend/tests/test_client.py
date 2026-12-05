from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from wingman_wire.client import ServiceClient, ServiceMismatch


@pytest.mark.parametrize("service,major", [("hangar", 1), ("formation", 2)])
async def test_identity_rejects_wrong_service_or_major(service, major):
    def reply(request):
        assert request.url.path == "/prefix/api/v1/meta"
        return httpx.Response(
            200,
            json={
                "service": service,
                "api_major": major,
                "deployment": {"id": str(uuid4()), "label": "Test"},
                "server_time": datetime.now(UTC).isoformat(),
                "capabilities": [],
                "public_web_bases": {},
            },
        )

    client = ServiceClient(
        "https://cluster.example/prefix/api/v1", "formation", transport=httpx.MockTransport(reply)
    )
    with pytest.raises(ServiceMismatch, match="expected formation API 1"):
        async with client:
            pass
    assert client.http.is_closed
