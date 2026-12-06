"""Installed OpenCode qualification, explicitly enabled for runtime integration."""

import asyncio
import os

import pytest
from hangar.coding_agent_connector.opencode import OpenCode, ThreadMissing, UnsupportedSetting
from hangar.coding_agent_connector.runtime import OpenCodeRuntime

pytestmark = pytest.mark.skipif(
    os.environ.get("WINGMAN_TEST_OPENCODE") != "1",
    reason="Set WINGMAN_TEST_OPENCODE=1 to qualify the installed provider",
)


async def test_runtime_reuses_one_transport_but_keeps_bound_thread_identity(tmp_path):
    runtime = OpenCodeRuntime()
    providers = await asyncio.gather(*(runtime.provider(tmp_path) for _ in range(5)))
    assert all(provider is providers[0] for provider in providers)
    provider = providers[0]
    sessions = [await provider.create_thread(tmp_path), await provider.create_thread(tmp_path)]
    refs = [session.thread_id for session in sessions]
    assert refs[0] != refs[1]
    await runtime.close()
    try:
        restarted, first = await runtime.bind(refs[0], tmp_path)
        same, second = await runtime.bind(refs[1], tmp_path)
        assert same is restarted and [first.thread_id, second.thread_id] == refs
        assert (await runtime.bind(refs[0], tmp_path))[1] is first
        other = tmp_path / "another-workspace"
        other.mkdir()
        with pytest.raises(ValueError, match="another workspace"):
            await runtime.bind(refs[0], other)
    finally:
        current = await runtime.provider(tmp_path)
        for thread_ref in refs:
            await current.rpc.call("session/delete", {"sessionId": thread_ref})
        await runtime.close()


async def test_distinct_threads_keep_settings_after_process_restart(tmp_path):
    provider = await OpenCode.start(tmp_path)
    ids = []
    try:
        first = await provider.create_thread(tmp_path)
        second = await provider.create_thread(tmp_path)
        ids = [first.thread_id, second.thread_id]
        assert first.thread_id != second.thread_id
        assert await provider.settings(first, model="openai/gpt-6.1-sol", effort="low") == {
            "model": "openai/gpt-6.1-sol",
            "effort": "low",
        }
        with pytest.raises(UnsupportedSetting) as error:
            await provider.settings(first, model="openai/gpt-6.1-terra", effort="invented-effort")
        assert error.value.field == "effort"
        assert first.value("model") == "openai/gpt-6.1-sol"
        assert first.value("effort") == "low"
        await provider.detach(first)
        await provider.detach(second)
    finally:
        await provider.close()
    provider = await OpenCode.start(tmp_path)
    try:
        resumed = await provider.resume_thread(ids[0], tmp_path)
        assert resumed.value("model") == "openai/gpt-6.1-sol"
        assert resumed.value("effort") == "low"
        await provider.rpc.call("session/delete", {"sessionId": ids[0]})
        with pytest.raises(ThreadMissing):
            await provider.settings(resumed, model="openai/gpt-6.1-sol", effort="low")
        with pytest.raises(ThreadMissing):
            await provider.resume_thread(ids[0], tmp_path)
    finally:
        for thread_id in ids:
            await provider.rpc.call("session/delete", {"sessionId": thread_id})
        await provider.close()


@pytest.mark.skipif(
    os.environ.get("WINGMAN_TEST_LLM") != "1",
    reason="Set WINGMAN_TEST_LLM=1 for real model turns",
)
async def test_real_turns_execute_and_keep_their_context_after_restart(tmp_path):
    provider = await OpenCode.start(tmp_path)
    ids = []
    try:
        first = await provider.create_thread(tmp_path)
        worker = await provider.create_thread(tmp_path)
        ids = [first.thread_id, worker.thread_id]
        await provider.settings(first, model="openai/gpt-6.1-sol", effort="low")
        await provider.settings(worker, model="openai/gpt-6.1-terra", effort="low")
        result = await provider.run_turn(
            first,
            [{"type": "text", "text": "Reply exactly WINGMAN_ALPHA_73 without using tools."}],
            "first",
            timeout=120,
        )
        assert result.text.strip() == "WINGMAN_ALPHA_73"
        assert result.stop_reason == "end_turn"
        assert result.usage is not None
        result = await provider.run_turn(
            worker,
            [
                {
                    "type": "text",
                    "text": "Create probe-note.txt in the current directory containing exactly "
                    "ALPHA_83 and a newline. Use a file editing tool. Do not read or change any "
                    "other file. Then reply exactly FILE_READY.",
                }
            ],
            "worker",
            timeout=120,
        )
        assert result.text.strip() == "FILE_READY"
        assert (tmp_path / "probe-note.txt").read_text() == "ALPHA_83\n"
    finally:
        await provider.close()
    provider = await OpenCode.start(tmp_path)
    try:
        resumed = await provider.resume_thread(ids[0], tmp_path)
        result = await provider.run_turn(
            resumed,
            [
                {
                    "type": "text",
                    "text": "What exact codeword did you return in the previous turn? "
                    "Reply only with that codeword, without tools.",
                }
            ],
            "resumed",
            timeout=120,
        )
        assert result.text.strip() == "WINGMAN_ALPHA_73"
        assert result.stop_reason == "end_turn"
    finally:
        for thread_id in ids:
            await provider.rpc.call("session/delete", {"sessionId": thread_id})
        await provider.close()
