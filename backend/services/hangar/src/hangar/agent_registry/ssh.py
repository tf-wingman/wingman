"""Fixed OpenSSH preflight operations with explicit host-key approval."""

import asyncio
import base64
import hashlib
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from wingman_wire.errors import ApiError

HOST = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9.:_%\-]*\Z")
USER = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.\-]{0,63}\Z")
KEY_TYPES = {
    "ssh-ed25519",
    "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384",
    "ecdsa-sha2-nistp521",
    "ssh-rsa",
}


@dataclass(frozen=True)
class HostKey:
    algorithm: str
    public_key: str

    @property
    def fingerprint(self):
        digest = hashlib.sha256(base64.b64decode(self.public_key, validate=True)).digest()
        return "SHA256:" + base64.b64encode(digest).decode().rstrip("=")


async def command(*arguments, timeout=12):
    """No local shell, no inherited SSH config, no raw remote diagnostics in errors."""
    try:
        process = await asyncio.create_subprocess_exec(
            *arguments,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as error:
        raise ApiError(503, "ssh_unavailable", "OpenSSH preflight could not start") from error
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if process.returncode:
        raise ApiError(422, "ssh_failed", "SSH preflight could not verify this host")
    try:
        return output.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise ApiError(422, "ssh_invalid_response", "SSH returned an invalid response") from error


class SSHPreflight:
    async def scan(self, host, port):
        if not HOST.fullmatch(host) or not 1 <= port <= 65535:
            raise ApiError(422, "invalid_ssh_target", "Invalid SSH host or port")
        try:
            output = await command(
                "ssh-keyscan", "-T", "5", "-p", str(port), "-t", "ed25519,ecdsa,rsa", host
            )
        except TimeoutError as error:
            raise ApiError(422, "ssh_timeout", "SSH host-key discovery timed out") from error
        keys = []
        for line in output.splitlines():
            if line.startswith("#"):
                continue
            fields = line.split()
            if len(fields) != 3 or fields[1] not in KEY_TYPES:
                continue
            key = HostKey(fields[1], fields[2])
            try:
                _ = key.fingerprint
            except ValueError:
                continue
            if key not in keys:
                keys.append(key)
        if not keys:
            raise ApiError(422, "ssh_no_key", "Host did not return a supported SSH key")
        return sorted(keys, key=lambda key: (key.algorithm != "ssh-ed25519", key.algorithm))

    async def identity(self, user, host, port, identity: Path, key: HostKey):
        if not USER.fullmatch(user) or not HOST.fullmatch(host):
            raise ApiError(422, "invalid_ssh_target", "Invalid SSH user or host")
        if not identity.is_file():
            raise ApiError(
                422, "ssh_identity_unavailable", "Configured SSH identity is unavailable"
            )
        with tempfile.TemporaryDirectory(prefix="wingman-ssh-") as directory:
            known = Path(directory) / "known_hosts"
            known.write_text(
                f"[{host}]:{port} {key.algorithm} {key.public_key}\n"
                f"{host} {key.algorithm} {key.public_key}\n"
            )
            try:
                output = await command(
                    "ssh",
                    "-F",
                    "/dev/null",
                    "-T",
                    "-p",
                    str(port),
                    "-l",
                    user,
                    "-i",
                    str(identity.resolve()),
                    "-o",
                    "BatchMode=yes",
                    "-o",
                    "StrictHostKeyChecking=yes",
                    "-o",
                    f"UserKnownHostsFile={known}",
                    "-o",
                    "GlobalKnownHostsFile=/dev/null",
                    "-o",
                    "IdentitiesOnly=yes",
                    "-o",
                    "IdentityAgent=none",
                    "-o",
                    "PreferredAuthentications=publickey",
                    "-o",
                    "PasswordAuthentication=no",
                    "-o",
                    "KbdInteractiveAuthentication=no",
                    "-o",
                    "ClearAllForwardings=yes",
                    "-o",
                    "PermitLocalCommand=no",
                    "-o",
                    "ConnectTimeout=5",
                    host,
                    "id -un; uname -n",
                )
            except TimeoutError as error:
                raise ApiError(422, "ssh_timeout", "SSH identity verification timed out") from error
        fields = output.strip().splitlines()
        if len(fields) != 2 or fields[0] != user or not HOST.fullmatch(fields[1]):
            raise ApiError(422, "ssh_identity_mismatch", "SSH returned an unexpected host identity")
        return fields[0], fields[1]
