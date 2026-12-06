"""Provider wire ordering, callbacks and interrupted transport boundaries."""

import asyncio
import sys

import pytest
from hangar.coding_agent_connector.jsonrpc import (
    JsonRpcProcess,
    ProcessClosed,
    RemoteError,
    RequestTimeout,
)

PEER = """
import json, sys
held = None
for line in sys.stdin:
    frame = json.loads(line)
    method = frame.get("method")
    if method == "hold":
        held = frame
    elif method == "release":
        print(json.dumps({"jsonrpc":"2.0","id":frame["id"],"result":"second"}),flush=True)
        print(json.dumps({"jsonrpc":"2.0","method":"chunk","params":{"text":"ordered"}}),flush=True)
        print(json.dumps({"jsonrpc":"2.0","id":held["id"],"result":"first"}),flush=True)
    elif method == "callback":
        print(json.dumps({"jsonrpc":"2.0","id":"server-1","method":"question","params":{}}),flush=True)
        callback = json.loads(sys.stdin.readline())
        print(json.dumps({"jsonrpc":"2.0","id":frame["id"],"result":callback["result"]}),flush=True)
    elif method == "reject":
        error = {"code":-32602,"message":"bad setting","data":{"field":"effort"}}
        print(json.dumps({"jsonrpc":"2.0","id":frame["id"],"error":error}),flush=True)
    elif method == "exit":
        sys.exit(1)
    elif method == "malformed":
        print("not-json",flush=True)
"""


async def peer(tmp_path, **handlers):
    return await JsonRpcProcess.start([sys.executable, "-u", "-c", PEER], cwd=tmp_path, **handlers)


async def test_responses_can_arrive_out_of_order_without_losing_notifications(tmp_path):
    notices = []
    async with await peer(tmp_path, on_notification=lambda *args: notices.append(args)) as rpc:
        first = asyncio.create_task(rpc.call("hold", {}))
        await asyncio.sleep(0)
        assert await rpc.call("release", {}) == "second"
        assert await first == "first"
        assert notices == [("chunk", {"text": "ordered"})]


async def test_server_request_can_complete_while_the_original_call_is_pending(tmp_path):
    async def answer(method, params):
        assert method == "question"
        return {"answer": "continue"}

    async with await peer(tmp_path, on_request=answer) as rpc:
        assert await rpc.call("callback", {}) == {"answer": "continue"}
        with pytest.raises(RemoteError) as caught:
            await rpc.call("reject", {})
        assert caught.value.code == -32602
        assert caught.value.data == {"field": "effort"}


@pytest.mark.parametrize("method", ["exit", "malformed"])
async def test_protocol_failure_releases_waiters_without_claiming_thread_loss(tmp_path, method):
    async with await peer(tmp_path) as rpc:
        with pytest.raises(ProcessClosed):
            await rpc.call(method, {})
        assert not rpc.pending


async def test_timeout_does_not_resend_or_destroy_the_provider_process(tmp_path):
    async with await peer(tmp_path) as rpc:
        with pytest.raises(RequestTimeout):
            await rpc.call("hold", {}, timeout=0.03)
        assert rpc.process.returncode is None
        assert not rpc.pending
        # The late response to the timed-out ID is harmless to this new call.
        assert await rpc.call("release", {}) == "second"


BARE_PEER = """
import json, sys
frame = json.loads(sys.stdin.readline())
assert "jsonrpc" not in frame
print(json.dumps({"id":"callback","method":"question","params":{}}), flush=True)
answer = json.loads(sys.stdin.readline())
assert "jsonrpc" not in answer
print(json.dumps({"method":"event","params":{"sequence":1}}), flush=True)
print(json.dumps({"id":frame["id"],"result":answer["result"]}), flush=True)
for line in sys.stdin:
    frame = json.loads(line)
    print(json.dumps({"id":frame["id"],"error":{"code":-32602,"message":"invalid"}}), flush=True)
"""


async def test_codex_envelopes_preserve_callbacks_order_and_errors(tmp_path):
    events = []

    async def answer(method, params):
        assert method == "question"
        return {"approved": False}

    async with await JsonRpcProcess.start(
        [sys.executable, "-u", "-c", BARE_PEER],
        cwd=tmp_path,
        protocol="codex",
        on_request=answer,
        on_notification=lambda *args: events.append(args),
    ) as rpc:
        assert await rpc.call("inspect", {}) == {"approved": False}
        assert events == [("event", {"sequence": 1})]
        with pytest.raises(RemoteError) as caught:
            await rpc.call("invalid", {})
        assert caught.value.code == -32602


@pytest.mark.parametrize(
    "protocol,version", [("jsonrpc2", None), ("jsonrpc2", "1.0"), ("codex", "1.0")]
)
async def test_protocol_mode_does_not_accept_wrong_version_envelopes(tmp_path, protocol, version):
    script = (
        "import sys,json; frame=json.loads(sys.stdin.readline()); "
        "reply={'id':frame['id'],'result':{}}; "
        + (f"reply['jsonrpc']={version!r}; " if version else "")
        + "print(json.dumps(reply),flush=True); sys.stdin.read()"
    )
    async with await JsonRpcProcess.start(
        [sys.executable, "-u", "-c", script], cwd=tmp_path, protocol=protocol
    ) as rpc:
        with pytest.raises(ProcessClosed):
            await rpc.call("inspect", {})
