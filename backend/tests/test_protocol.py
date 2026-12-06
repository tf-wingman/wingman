from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from wingman_wire.protocol import FRAME_ADAPTER


def test_published_schema_and_exact_initial_payload():
    body = {
        "type": "dispatch",
        "dispatch_id": str(uuid4()),
        "operation": "start",
        "task_id": str(uuid4()),
        "agent_id": str(uuid4()),
        "role": "assignee",
        "source_entry_id": str(uuid4()),
        "source_sequence": 1,
        "payload": {"title": "Check", "description": "Check the ledger", "attachments": []},
    }
    validator = Draft202012Validator(FRAME_ADAPTER.json_schema())
    validator.validate(body)
    assert FRAME_ADAPTER.validate_python(body).payload.title == "Check"
    body["operation"] = "update"
    with pytest.raises(ValidationError, match="target start ID"):
        FRAME_ADAPTER.validate_python(body)


def test_update_requires_exact_appendage_payload():
    body = {
        "type": "dispatch",
        "dispatch_id": str(uuid4()),
        "operation": "update",
        "task_id": str(uuid4()),
        "agent_id": str(uuid4()),
        "role": "fixer",
        "source_entry_id": str(uuid4()),
        "source_sequence": 12,
        "target_start_dispatch_id": str(uuid4()),
        "payload": {"comment": "Use the attached signed ledger", "attachments": []},
    }
    FRAME_ADAPTER.validate_python(body)
    body["payload"]["routing"] = "must live outside payload"
    with pytest.raises(ValidationError):
        FRAME_ADAPTER.validate_python(body)


def test_adding_optional_amendment_metadata_preserves_old_history_bytes_and_fingerprints():
    from wingman_wire.database import canonical, fingerprint
    from wingman_wire.protocol import HistoryEntry

    original = {
        "id": str(uuid4()),
        "sequence": 3,
        "kind": "submitted",
        "actor": {"kind": "agent", "id": str(uuid4())},
        "role": "assignee",
        "payload": {"comment": "Original output", "attachments": []},
        "links": {},
    }
    restored = HistoryEntry.model_validate(original).model_dump(mode="json")
    assert canonical(restored) == canonical(original)
    assert fingerprint(restored) == fingerprint(original)


@pytest.mark.parametrize("amendment", [{}, {"title": None}, {"attachments": None}])
def test_scope_amendment_rejects_empty_and_explicit_null_changes(amendment):
    from wingman_wire.models import TaskAmendment

    with pytest.raises(ValidationError):
        TaskAmendment.model_validate(amendment)
