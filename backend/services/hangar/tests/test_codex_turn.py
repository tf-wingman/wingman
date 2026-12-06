"""Codex turn controls and output evidence refer to one native thread and execution."""

import asyncio
from pathlib import Path

import pytest
from hangar.coding_agent_connector.codex import Codex
from hangar.coding_agent_connector.jsonrpc import ProcessClosed, RemoteError, RequestTimeout
from hangar.coding_agent_connector.types import (
    Session,
    ThreadMissing,
    TurnNotActive,
    UnsupportedSetting,
)

MODELS = [
    {
        "model": "gpt-6.1-sol",
        "supportedReasoningEfforts": [{"reasoningEffort": "low"}],
    }
]


class RPC:
    on_notification = None

    def __init__(self):
        self.calls = []
        self.ended = asyncio.Event()
        self.steering = {"turnId": "turn-1"}

    async def call(self, method, params, **kwargs):
        self.calls.append((method, params))
        if method == "turn/start":
            turn = {"id": "turn-1", "status": "inProgress", "items": []}
            self.on_notification("turn/started", {"threadId": "thread-1", "turn": turn})
            return {"turn": turn}
        if method == "turn/steer":
            return self.steering
        return {}

    async def wait_closed(self):
        await self.ended.wait()

    def emit(self, method, *, thread="thread-1", turn="turn-1", **params):
        self.on_notification(method, {"threadId": thread, "turnId": turn, **params})

    def complete(self, *, status="completed", error=None, items=()):
        self.on_notification(
            "turn/completed",
            {
                "threadId": "thread-1",
                "turn": {
                    "id": "turn-1",
                    "status": status,
                    "error": error,
                    "items": list(items),
                },
            },
        )


async def active(*, timeout=1):
    rpc = RPC()
    provider = Codex(rpc, MODELS, {"userAgent": "qualification"})
    session = Session(
        "thread-1",
        Path("/tmp"),
        [
            {"id": "model", "currentValue": "gpt-6.1-sol"},
            {"id": "effort", "currentValue": "low"},
        ],
    )
    starts = []
    work = asyncio.create_task(
        provider.run_turn(
            session,
            [{"type": "text", "text": "Exact input"}],
            "dispatch-1",
            timeout=timeout,
            on_started=lambda: starts.append(True),
        )
    )
    await asyncio.sleep(0)
    return rpc, provider, session, work, starts


async def test_only_final_parent_answer_and_each_native_usage_delta_are_recorded():
    rpc, provider, _, work, starts = await active()
    for thread, turn, item in (
        ("child", "turn-1", {"type": "agentMessage", "id": "child", "text": "Child output"}),
        ("thread-1", "old-turn", {"type": "agentMessage", "id": "old", "text": "Old output"}),
        (
            "thread-1",
            "turn-1",
            {"type": "reasoning", "id": "private", "content": ["Private thoughts"]},
        ),
        (
            "thread-1",
            "turn-1",
            {"type": "agentMessage", "id": "preamble", "text": "Working", "phase": "commentary"},
        ),
        (
            "thread-1",
            "turn-1",
            {"type": "agentMessage", "id": "partial", "text": "Partial", "phase": "partial_answer"},
        ),
    ):
        rpc.emit("item/completed", thread=thread, turn=turn, item=item)
    usage = {
        "last": {"inputTokens": 10, "outputTokens": 0},
        "total": {"inputTokens": 100, "outputTokens": 50},
    }
    rpc.emit("thread/tokenUsage/updated", tokenUsage=usage)
    rpc.emit("thread/tokenUsage/updated", tokenUsage=usage)
    rpc.emit(
        "thread/tokenUsage/updated",
        tokenUsage={
            "last": {"inputTokens": 20, "outputTokens": 4},
            "total": {"inputTokens": 120, "outputTokens": 54},
        },
    )
    rpc.complete(
        items=[
            {
                "type": "agentMessage",
                "id": "answer",
                "text": "Exact final\n🛩",
                "phase": "final_answer",
            }
        ]
    )
    result = await work
    assert result.text == "Exact final\n🛩" and result.message_id == "answer"
    assert result.usage == {"inputTokens": 30, "outputTokens": 4}
    assert starts == [True] and not provider.turns


@pytest.mark.parametrize(
    "safety", ["cyberPolicy", "bioPolicy", "misalignmentPolicyViolation", None]
)
async def test_safety_comes_from_structured_provider_policy_not_refusal_text(safety):
    rpc, _, _, work, _ = await active()
    rpc.complete(
        status="failed" if safety else "completed",
        error={"codexErrorInfo": safety, "message": "Provider policy"} if safety else None,
        items=[{"type": "agentMessage", "id": "final", "text": "I cannot help with that."}],
    )
    result = await work
    assert result.safety_stop is (safety is not None)
    assert result.usage is None


async def test_steering_and_interrupt_use_native_turn_identity_without_starting_another():
    rpc, provider, session, work, starts = await active()
    with pytest.raises(TurnNotActive):
        await provider.steer(session, [], "another-dispatch")
    assert len(rpc.calls) == 1
    delivered = await provider.steer(session, [{"type": "text", "text": "Update"}], "dispatch-1")
    assert delivered.state == "delivered"
    assert rpc.calls[-1] == (
        "turn/steer",
        {
            "threadId": "thread-1",
            "expectedTurnId": "turn-1",
            "input": [{"type": "text", "text": "Update"}],
        },
    )
    rpc.steering = {"turnId": "another-turn"}
    assert (await provider.steer(session, [], "dispatch-1")).state == "uncertain"
    await provider.interrupt(session, "dispatch-1")
    assert rpc.calls[-1] == ("turn/interrupt", {"threadId": "thread-1", "turnId": "turn-1"})
    rpc.complete(status="interrupted")
    assert (await work).stop_reason == "cancelled" and starts == [True]
    assert sum(method == "turn/start" for method, _ in rpc.calls) == 1


@pytest.mark.parametrize("lost", [False, True])
async def test_timeout_or_transport_loss_holds_the_exact_execution_without_replay(lost):
    rpc, provider, session, work, _ = await active(timeout=0.02 if not lost else None)
    if lost:
        rpc.ended.set()
    with pytest.raises(ProcessClosed if lost else RequestTimeout):
        await work
    assert provider.turns[session.thread_id].uncertain
    with pytest.raises(RuntimeError):
        await provider.run_turn(session, [], "new-dispatch")
    assert len(rpc.calls) == 1


async def test_invalid_settings_and_generic_native_errors_do_not_claim_thread_loss():
    rpc = RPC()
    provider = Codex(rpc, MODELS, {})
    session = Session("thread-1", Path("/tmp"), [])
    with pytest.raises(UnsupportedSetting):
        await provider.settings(session, model="gpt-6.1-sol", effort="invented")
    assert not rpc.calls

    async def missing(method, params):
        raise RemoteError(-32600, "thread not loaded: thread-1")

    rpc.call = missing
    with pytest.raises(RemoteError):
        await provider.resume_thread("thread-1", Path("/tmp"))

    async def gone(method, params):
        raise RemoteError(-32600, "no rollout found for thread id thread-1")

    rpc.call = gone
    with pytest.raises(ThreadMissing):
        await provider.resume_thread("thread-1", Path("/tmp"))


@pytest.mark.parametrize("matches", [0, 1, 2])
async def test_dispatch_inspection_is_read_only_and_requires_one_exact_native_match(matches):
    rpc = RPC()
    provider = Codex(rpc, MODELS, {})

    async def history(method, params):
        rpc.calls.append((method, params))
        assert method == "thread/turns/list" and params["threadId"] == "thread-1"
        if params["cursor"] is None:
            return {"data": [], "nextCursor": "older"}
        return {
            "data": [
                {
                    "id": f"turn-{index}",
                    "status": "completed",
                    "items": [
                        {
                            "type": "userMessage",
                            "clientId": "dispatch-1",
                        }
                    ],
                }
                for index in range(matches)
            ],
            "nextCursor": None,
        }

    rpc.call = history
    evidence = await provider.observe_dispatch("thread-1", "dispatch-1")
    assert evidence.state == ("completed" if matches == 1 else "unknown")
    assert evidence.turn_id == ("turn-0" if matches == 1 else None)
    assert len(rpc.calls) == 2 and not provider.turns
