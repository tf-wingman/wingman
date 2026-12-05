from uuid import uuid4

import pytest
from pydantic import ValidationError
from wingman_wire.models import Actor, AppendagePayload, Attachment, ConfigPatch, TaskPayload


def test_payload_shape_and_hash_contract():
    attachment = {"hash": "a" * 64, "filename": "balance.csv"}
    TaskPayload(title="Audit", description="Check totals", attachments=[attachment])
    AppendagePayload(comment="Found a discrepancy", attachments=[])
    with pytest.raises(ValidationError):
        Attachment(hash="ABC", filename="x")
    with pytest.raises(ValidationError):
        AppendagePayload(comment="Update", attachments=[], title="Wrong payload")


def test_actor_attribution():
    Actor(kind="commander")
    Actor(kind="agent", id=uuid4())
    with pytest.raises(ValidationError):
        Actor(kind="agent")
    with pytest.raises(ValidationError):
        Actor(kind="commander", id=uuid4())
    with pytest.raises(ValidationError):
        ConfigPatch(
            actor={"kind": "system"},
            target={"service": "formation", "id": uuid4()},
            changes={"dispatch_concurrency": 1},
        )
