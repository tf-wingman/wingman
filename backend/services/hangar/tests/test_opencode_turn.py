"""Turn boundaries exclude tool/child output and fence ambiguous execution."""

import asyncio
from pathlib import Path

import pytest
from hangar.coding_agent_connector.jsonrpc import RequestTimeout
from hangar.coding_agent_connector.opencode import OpenCode, Session


class Runtime:
    on_notification = None

    def __init__(self):
        self.result = asyncio.get_running_loop().create_future()
        self.calls = []

    async def call(self, method, params, **kwargs):
        self.calls.append((method, params))
        if method == "session/prompt":
            return await self.result
        return {"outcome": "injected"}

    async def notify(self, method, params):
        self.calls.append((method, params))

    def chunk(self, kind, text, message="final", **extra):
        self.on_notification(
            "session/update",
            {
                "sessionId": "thread-1",
                "update": {
                    "sessionUpdate": kind,
                    "messageId": message,
                    "content": {"type": "text", "text": text},
                    **extra,
                },
            },
        )


async def active():
    rpc = Runtime()
    provider = OpenCode(rpc, {"_meta": {"steering": {"supported": True}}})
    session = Session("thread-1", Path("/tmp"), [])
    task = asyncio.create_task(
        provider.run_turn(session, [{"type": "text", "text": "work"}], "start-1")
    )
    await asyncio.sleep(0)
    return rpc, provider, session, task


@pytest.mark.parametrize("reason", ["end_turn", "cancelled", "max_tokens", "refusal"])
async def test_provider_safety_is_classified_from_the_native_stop_reason_only(reason):
    rpc, provider, session, task = await active()
    rpc.chunk("agent_message_chunk", "I cannot help with that request.")
    rpc.result.set_result({"stopReason": reason})
    result = await task
    assert result.safety_stop is (reason == "refusal")
    assert result.text == "I cannot help with that request."


async def test_only_the_final_parent_message_becomes_the_turn_output():
    rpc, provider, session, task = await active()
    rpc.chunk("agent_message_chunk", "Interim commentary", message="interim")
    rpc.chunk("agent_thought_chunk", "Private reasoning")
    rpc.chunk(
        "agent_message_chunk", "Child result", _meta={"opencode/child-session": {"id": "child"}}
    )
    rpc.chunk("agent_message_chunk", "Final ")
    rpc.chunk("agent_message_chunk", "result")
    rpc.result.set_result(
        {"stopReason": "end_turn", "usage": {"inputTokens": 0, "outputTokens": None}}
    )
    result = await task
    assert result.text == "Final result"
    assert result.message_id == "final"
    assert result.usage == {"inputTokens": 0, "outputTokens": None}
    assert not provider.turns


async def test_controls_require_the_original_turn_and_steering_never_starts_idle_work():
    rpc, provider, session, task = await active()
    with pytest.raises(ValueError):
        await provider.interrupt(session, "other-turn")
    with pytest.raises(ValueError):
        await provider.steer(session, [], "other-turn")
    assert len(rpc.calls) == 1
    assert (
        await provider.steer(session, [{"type": "text", "text": "update"}], "start-1")
    ).state == "delivered"
    assert rpc.calls[-1][1]["_meta"] == {"steering": {"idleBehavior": "promptRequired"}}
    await provider.interrupt(session, "start-1")
    assert rpc.calls[-1] == ("session/cancel", {"sessionId": "thread-1"})
    rpc.result.set_result({"stopReason": "cancelled"})
    assert (await task).stop_reason == "cancelled"


async def test_timeout_fences_another_start_instead_of_assuming_the_provider_stopped():
    rpc, provider, session, task = await active()
    rpc.result.set_exception(RequestTimeout("confirmation lost"))
    with pytest.raises(RequestTimeout):
        await task
    assert provider.turns[session.thread_id].uncertain
    with pytest.raises(RuntimeError, match="uncertain"):
        await provider.run_turn(session, [], "start-2")
    assert len(rpc.calls) == 1


async def test_start_evidence_ignores_children_and_notifies_only_once():
    rpc = Runtime()
    provider = OpenCode(rpc, {})
    session = Session("thread-1", Path("/tmp"), [])
    starts = []
    task = asyncio.create_task(
        provider.run_turn(session, [], "start", on_started=lambda: starts.append(True))
    )
    await asyncio.sleep(0)
    rpc.chunk("agent_message_chunk", "child", _meta={"opencode/child-session": {"id": "child"}})
    rpc.chunk("user_message_chunk", "echo")
    assert starts == []
    rpc.chunk("agent_thought_chunk", "private")
    rpc.chunk("agent_message_chunk", "Final")
    assert starts == [True]
    rpc.result.set_result({"stopReason": "end_turn"})
    assert (await task).text == "Final"
    assert starts == [True]


async def test_completed_response_confirms_start_without_notifications():
    rpc = Runtime()
    provider = OpenCode(rpc, {})
    session = Session("thread-1", Path("/tmp"), [])
    started = asyncio.Event()
    rpc.result.set_result({"stopReason": "end_turn"})
    await provider.run_turn(session, [], "start", on_started=started.set)
    assert started.is_set()


@pytest.mark.parametrize(
    "reply,state",
    [
        ({"outcome": "injected"}, "delivered"),
        ({"outcome": "promptRequired", "reason": "noRunningTurn"}, "target_finished"),
        ({"outcome": "unknown"}, "uncertain"),
    ],
)
async def test_native_steering_replies_supply_only_confirmed_control_evidence(
    monkeypatch, reply, state
):
    from unittest.mock import AsyncMock

    rpc, provider, session, task = await active()
    monkeypatch.setattr(rpc, "call", AsyncMock(return_value=reply))
    try:
        result = await provider.steer(session, [{"type": "text", "text": "update"}], "start-1")
        assert result.state == state and result.message_id is None
    finally:
        rpc.result.set_result({"stopReason": "end_turn"})
        await task


async def test_no_running_turn_evidence_releases_only_the_matching_uncertain_target(monkeypatch):
    from unittest.mock import AsyncMock

    rpc, provider, session, task = await active()
    rpc.result.set_exception(RequestTimeout("Original reply was lost"))
    with pytest.raises(RequestTimeout):
        await task
    assert provider.turns[session.thread_id].uncertain
    monkeypatch.setattr(
        rpc,
        "call",
        AsyncMock(
            return_value={
                "outcome": "promptRequired",
                "reason": "noRunningTurn",
            }
        ),
    )
    result = await provider.steer(session, [], "start-1")
    assert result.state == "target_finished" and not provider.turns
