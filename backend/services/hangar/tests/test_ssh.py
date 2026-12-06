"""Preflight never authenticates using unapproved or unpinned server keys."""

import asyncio
import base64
import getpass
import shutil
import socket
import subprocess
from pathlib import Path

import pytest
from hangar.agent_registry import ssh
from wingman_wire.errors import ApiError


async def test_scan_only_discovers_public_key_and_prefers_ed25519(monkeypatch):
    calls = []

    async def command(*args, **kwargs):
        calls.append(args)
        rsa = base64.b64encode(b"rsa-key").decode()
        ed = base64.b64encode(b"ed-key").decode()
        return f"# banner\nhost ssh-rsa {rsa}\nhost ssh-ed25519 {ed}\ninvalid line\n"

    monkeypatch.setattr(ssh, "command", command)
    keys = await ssh.SSHPreflight().scan("host", 2222)
    assert keys[0].algorithm == "ssh-ed25519"
    assert keys[0].fingerprint.startswith("SHA256:")
    assert calls == [("ssh-keyscan", "-T", "5", "-p", "2222", "-t", "ed25519,ecdsa,rsa", "host")]


async def test_fixed_identity_command_pins_only_supplied_key(monkeypatch, tmp_path):
    identity = tmp_path / "managed-key"
    identity.write_text("test only")
    key = ssh.HostKey("ssh-ed25519", base64.b64encode(b"public-key").decode())

    async def command(*args, **kwargs):
        assert args[0] == "ssh" and args[-2:] == ("host", "id -un; uname -n")
        assert "BatchMode=yes" in args and "StrictHostKeyChecking=yes" in args
        assert "IdentityAgent=none" in args and "ClearAllForwardings=yes" in args
        known = next(arg.split("=", 1)[1] for arg in args if arg.startswith("UserKnownHostsFile="))
        assert key.public_key in Path(known).read_text()
        assert str(identity) in args
        return "owner\ncanonical-host\n"

    monkeypatch.setattr(ssh, "command", command)
    assert await ssh.SSHPreflight().identity("owner", "host", 22, identity, key) == (
        "owner",
        "canonical-host",
    )


@pytest.mark.parametrize(
    "host", ["-oProxyCommand=bad", "host;command", "host\nother", "a,b", "a/b"]
)
async def test_invalid_target_is_rejected_before_any_subprocess(host):
    with pytest.raises(ApiError, match="Invalid SSH"):
        await ssh.SSHPreflight().scan(host, 22)


async def test_real_openssh_identity_and_wrong_host_key(tmp_path):
    server = shutil.which("sshd")
    if not server or not shutil.which("ssh-keygen"):
        pytest.skip("OpenSSH server and keygen are required for the transport integration test")
    for name in ("host", "client", "wrong-host"):
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(tmp_path / name)], check=True
        )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    config = tmp_path / "sshd_config"
    config.write_text(
        f"Port {port}\nListenAddress 127.0.0.1\nHostKey {tmp_path}/host\n"
        f"PidFile {tmp_path}/pid\nAuthorizedKeysFile {tmp_path}/client.pub\n"
        "StrictModes no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n"
        f"UsePAM no\nAllowUsers {getpass.getuser()}\n"
    )
    process = await asyncio.create_subprocess_exec(
        server, "-D", "-e", "-f", str(config), stderr=asyncio.subprocess.DEVNULL
    )
    try:
        for _ in range(50):
            try:
                _, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.close()
                await writer.wait_closed()
                break
            except OSError:
                await asyncio.sleep(0.05)
        assert process.returncode is None, "Isolated SSH daemon failed to start"
        preflight = ssh.SSHPreflight()
        keys = await preflight.scan("127.0.0.1", port)
        public = (tmp_path / "host.pub").read_text().split()
        assert keys == [ssh.HostKey(public[0], public[1])]
        assert await preflight.identity(
            getpass.getuser(), "127.0.0.1", port, tmp_path / "client", keys[0]
        ) == (getpass.getuser(), socket.gethostname())
        wrong = (tmp_path / "wrong-host.pub").read_text().split()
        with pytest.raises(ApiError) as caught:
            await preflight.identity(
                getpass.getuser(),
                "127.0.0.1",
                port,
                tmp_path / "client",
                ssh.HostKey(wrong[0], wrong[1]),
            )
        assert caught.value.body.code == "ssh_failed"
    finally:
        if process.returncode is None:
            process.terminate()
        await process.wait()
