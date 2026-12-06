"""A thread reference is meaningful only within its immutable coding-tool binding."""

from types import SimpleNamespace

from hangar.coding_agent_connector.runtime import ConnectorRuntime
from hangar.coding_agent_connector.types import Session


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
