"""Shared lock identities coordinate lifecycle reads without transferring data ownership."""

import hashlib


def worker_binding_lock(agent_id):
    return int.from_bytes(
        hashlib.sha256(f"worker-binding:{agent_id}".encode()).digest()[:8], signed=True
    )
