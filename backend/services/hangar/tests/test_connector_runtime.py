"""A thread reference is meaningful only within its immutable coding-tool binding."""

import asyncio
from types import SimpleNamespace

from hangar.coding_agent_connector.opencode import OpenCode
from hangar.coding_agent_connector.runtime import ConnectorRuntime
from hangar.coding_agent_connector.types import Session


async def test_acp_questions_use_offered_options_and_preserve_custom_answers():
    client = OpenCode(SimpleNamespace(on_notification=None), {})
    observed = []

    async def answer(request_id, title, detail, offered, *, allow_text):
        assert request_id == "same-native-turn" and detail == "Choose test settings"
        observed.append(title)
        if title == "Backend":
            assert not allow_text and offered[0] == {"id": "pg", "label": "PostgreSQL"}
            return "pg"
        assert allow_text
        return "local fixture"

    client.on_request = answer
    result = await client.form(
        SimpleNamespace(dispatch_id="same-native-turn"),
        {
            "message": "Choose test settings",
            "requestedSchema": {
                "required": ["backend", "name"],
                "properties": {
                    "backend": {
                        "title": "Backend",
                        "type": "string",
                        "oneOf": [{"const": "pg", "title": "PostgreSQL"}],
                    },
                    "name": {"title": "Name", "type": "string"},
                },
            },
        },
    )
    assert result == {"action": "accept", "content": {"backend": "pg", "name": "local fixture"}}
    assert observed == ["Backend", "Name"]


async def test_matching_thread_references_in_different_connectors_never_share_a_provider(
    tmp_path, monkeypatch
):
    created = []

    class Provider:
        def __init__(self, code, env):
            self.code, self.env = code, env
            self.rpc = SimpleNamespace(closed=False)
            self.sessions = {}

        async def resume_thread(self, reference, workspace):
            session = Session(reference, workspace, [])
            self.sessions[reference] = session
            return session

        async def close(self):
            self.rpc.closed = True

    def factory(code):
        async def start(workspace, *, env):
            instance = Provider(code, env)
            created.append(instance)
            return instance

        return SimpleNamespace(start=start)

    monkeypatch.setattr(
        "hangar.coding_agent_connector.runtime.PROVIDERS",
        {
            1: factory("opencode"),
            2: factory("codex"),
        },
    )
    environment = {"TOOL_ONLY": "preserved"}
    runtime = ConnectorRuntime(env=environment)
    try:
        first, a = await runtime.bind("same-reference", tmp_path, connector_id=1)
        second, b = await runtime.bind("same-reference", tmp_path, connector_id=2)
        assert first is not second and a is not b
        assert (first.code, second.code) == ("opencode", "codex")
        assert first.env == environment == second.env
        assert await runtime.bind("same-reference", tmp_path, connector_id=2) == (second, b)
        assert len(created) == 2
        # Losing one tool's process cannot replace or reconnect another tool's thread.
        second.rpc.closed = True
        reconnected, c = await runtime.bind("same-reference", tmp_path, connector_id=2)
        assert reconnected is not second and c.thread_id == b.thread_id
        assert await runtime.bind("same-reference", tmp_path, connector_id=1) == (first, a)
        assert not first.rpc.closed
    finally:
        await runtime.close()
    assert all(provider.rpc.closed for provider in created)


async def test_slow_connector_startup_does_not_block_access_to_another_live_tool(
    tmp_path, monkeypatch
):
    entered, release = asyncio.Event(), asyncio.Event()

    class Provider:
        def __init__(self):
            self.rpc = SimpleNamespace(closed=False)
            self.sessions = {"active": Session("active", tmp_path, [])}

        async def close(self):
            self.rpc.closed = True

    async def ready(*args, **kwargs):
        return Provider()

    async def blocked(*args, **kwargs):
        entered.set()
        await release.wait()
        return Provider()

    monkeypatch.setattr(
        "hangar.coding_agent_connector.runtime.PROVIDERS",
        {
            1: SimpleNamespace(start=ready),
            2: SimpleNamespace(start=blocked),
        },
    )
    runtime = ConnectorRuntime()
    first = await runtime.provider(tmp_path)
    starting = asyncio.create_task(runtime.provider(tmp_path, connector_id=2))
    try:
        await asyncio.wait_for(entered.wait(), 1)
        provider, session = await asyncio.wait_for(runtime.bind("active", tmp_path), 0.2)
        assert provider is first and session.thread_id == "active"
    finally:
        release.set()
        await starting
        await runtime.close()
