"""Qualify actual Codex app-server persistence, native output and independent threads."""

import asyncio
import json
import os
from uuid import uuid4

import pytest
from hangar.coding_agent_connector.codex import Codex
from hangar.coding_agent_connector.types import ThreadMissing, UnsupportedSetting

pytestmark = pytest.mark.skipif(
    os.environ.get("WINGMAN_TEST_CODEX") != "1",
    reason="Enable installed Codex qualification",
)


async def remove(provider, references):
    for reference in references:
        try:
            await provider.rpc.call("thread/delete", {"threadId": reference})
        except ThreadMissing:
            pass


async def test_empty_threads_resume_and_accept_saved_settings_after_appserver_restart(tmp_path):
    provider = await Codex.start(tmp_path)
    references = []
    try:
        for model in ("gpt-6.1-sol", "gpt-6.1-terra"):
            session = await provider.create_thread(tmp_path)
            references.append(session.thread_id)
            assert await provider.settings(session, model=model, effort="low") == {
                "model": model,
                "effort": "low",
            }
        assert references[0] != references[1]
        await provider.close()
        provider = await Codex.start(tmp_path)
        for reference, model in zip(references, ("gpt-6.1-sol", "gpt-6.1-terra"), strict=True):
            session = await provider.resume_thread(reference, tmp_path)
            assert session.thread_id == reference
            await provider.settings(session, model=model, effort="low")
            assert session.value("model") == model and session.value("effort") == "low"
            with pytest.raises(UnsupportedSetting):
                await provider.settings(session, model=model, effort="invented")
            assert session.value("effort") == "low"
        other = tmp_path / "another-workspace"
        other.mkdir()
        with pytest.raises(ValueError, match="another workspace"):
            await provider.resume_thread(references[0], other)
        await provider.rpc.call("thread/delete", {"threadId": references.pop()})
        with pytest.raises(ThreadMissing):
            await provider.resume_thread(session.thread_id, tmp_path)
    finally:
        await remove(provider, references)
        await provider.close()


@pytest.mark.skipif(os.environ.get("WINGMAN_TEST_LLM") != "1", reason="Enable actual model turns")
@pytest.mark.parametrize("control", ["steer", "interrupt"])
async def test_native_control_targets_an_already_executing_turn(tmp_path, control):
    command_started = asyncio.Event()
    owned = None

    def observe(method, params):
        if (
            method == "item/started"
            and params.get("threadId") == owned
            and params.get("item", {}).get("type") == "commandExecution"
        ):
            command_started.set()

    provider = await Codex.start(tmp_path, on_notification=observe)
    work, references = None, []
    try:
        session = await provider.create_thread(tmp_path)
        owned = session.thread_id
        references.append(owned)
        await provider.settings(session, model="gpt-6.1-terra", effort="low")
        dispatch = str(uuid4())
        work = asyncio.create_task(
            provider.run_turn(
                session,
                [
                    {
                        "type": "text",
                        "text": (
                            "Use a command tool to run python -c 'import time; time.sleep(8)'. "
                            "When the command finishes, reply exactly INITIAL_RESULT. "
                            "Do not modify any files."
                        ),
                    }
                ],
                dispatch,
                timeout=120,
            )
        )
        await asyncio.wait_for(command_started.wait(), 60)
        if control == "steer":
            receipt = await provider.steer(
                session,
                [
                    {
                        "type": "text",
                        "text": (
                            "After the running command finishes, reply exactly STEERED_RESULT "
                            "instead of INITIAL_RESULT. Do not start another command."
                        ),
                    }
                ],
                dispatch,
            )
            assert receipt.state == "delivered"
            result = await work
            assert result.text.strip() == "STEERED_RESULT", result
        else:
            await provider.interrupt(session, dispatch)
            result = await work
            assert result.stop_reason == "cancelled", result
        assert not provider.turns
    finally:
        if work and not work.done():
            work.cancel()
            await asyncio.gather(work, return_exceptions=True)
        await remove(provider, references)
        await provider.close()


@pytest.mark.skipif(os.environ.get("WINGMAN_TEST_LLM") != "1", reason="Enable actual model turns")
async def test_native_turn_keeps_context_after_restart_and_records_specific_dispatch(tmp_path):
    provider = await Codex.start(tmp_path)
    references = []
    dispatch, marker = str(uuid4()), "CODEX_CONTEXT_" + uuid4().hex
    try:
        first = await provider.create_thread(tmp_path)
        references.append(first.thread_id)
        await provider.settings(first, model="gpt-6.1-sol", effort="low")
        result = await provider.run_turn(
            first,
            [{"type": "text", "text": f"Reply exactly {marker} without using tools."}],
            dispatch,
            timeout=120,
        )
        assert result.text.strip() == marker and result.stop_reason == "end_turn", result
        assert result.message_id is not None and result.usage is not None
        await provider.close()
        provider = await Codex.start(tmp_path)
        session = await provider.resume_thread(first.thread_id, tmp_path)
        recalled = await provider.run_turn(
            session,
            [
                {
                    "type": "text",
                    "text": (
                        "Reply only with the exact codeword you returned "
                        "in your previous turn, without tools."
                    ),
                }
            ],
            str(uuid4()),
            timeout=120,
        )
        assert recalled.text.strip() == marker, recalled
        saved = await provider.rpc.call(
            "thread/read", {"threadId": session.thread_id, "includeTurns": True}
        )
        original = next(
            turn
            for turn in saved["thread"]["turns"]
            if any(
                item.get("clientId") == dispatch
                for item in turn["items"]
                if item["type"] == "userMessage"
            )
        )
        assert original["status"] == "completed"
        evidence = await provider.observe_dispatch(session.thread_id, dispatch)
        assert evidence.state == "completed" and evidence.turn_id == original["id"]
        (tmp_path / "qualification.json").write_text(
            json.dumps(
                {
                    "thread": session.thread_id,
                    "dispatch": dispatch,
                    "native_turn": original["id"],
                    "output": result.text,
                    "recalled_output": recalled.text,
                    "usage": result.usage,
                },
                indent=2,
            )
        )
    finally:
        await remove(provider, references)
        await provider.close()


@pytest.mark.skipif(os.environ.get("WINGMAN_TEST_LLM") != "1", reason="Enable actual model turns")
async def test_native_worker_can_use_a_file_tool_without_recording_tool_output_as_answer(tmp_path):
    provider = await Codex.start(tmp_path)
    references = []
    try:
        session = await provider.create_thread(tmp_path)
        references.append(session.thread_id)
        await provider.settings(session, model="gpt-6.1-terra", effort="low")
        result = await provider.run_turn(
            session,
            [
                {
                    "type": "text",
                    "text": (
                        "Create codex-probe.txt in the current workspace containing "
                        "exactly VERIFIED_42 and a newline. Use a file editing tool. "
                        "Do not read or change any other file. "
                        "Then reply exactly FILE_READY."
                    ),
                }
            ],
            str(uuid4()),
            timeout=120,
        )
        assert result.text.strip() == "FILE_READY", result
        assert (tmp_path / "codex-probe.txt").read_text() == "VERIFIED_42\n"
        assert result.usage["inputTokens"] > 0 and result.usage["outputTokens"] > 0
        observed = await provider.rpc.call("thread/read", {"threadId": session.thread_id})
        assert observed["thread"]["model"] == "gpt-6.1-terra"
        assert observed["thread"]["reasoningEffort"] == "low"
    finally:
        await remove(provider, references)
        await provider.close()
