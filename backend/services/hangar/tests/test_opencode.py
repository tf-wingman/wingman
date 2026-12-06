"""Installed OpenCode qualification, explicitly enabled for runtime integration."""

import os

import pytest
from hangar.coding_agent_connector.opencode import OpenCode, ThreadMissing, UnsupportedSetting

pytestmark = pytest.mark.skipif(
    os.environ.get("WINGMAN_TEST_OPENCODE") != "1",
    reason="Set WINGMAN_TEST_OPENCODE=1 to qualify the installed provider",
)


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
            await provider.resume_thread(ids[0], tmp_path)
    finally:
        for thread_id in ids:
            await provider.rpc.call("session/delete", {"sessionId": thread_id})
        await provider.close()
