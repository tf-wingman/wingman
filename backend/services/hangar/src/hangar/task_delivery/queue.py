"""The caller commits native output and its exact proposed Formation update together."""

from typing import Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import Field, ValidationError
from wingman_wire.models import AppendagePayload, WireModel


class TurnDecision(WireModel):
    kind: Literal["done", "failed", "submitted", "findings_submitted", "fix_submitted", "paused"]
    payload: AppendagePayload
    links: dict[str, UUID] = Field(default_factory=dict)


async def queue(connection, turn, entry_id, text, *, error_kind=None, validation_error=None):
    if turn["task_id"] is None:
        return
    source = await (
        await connection.execute(
            "SELECT body FROM hangar.task_delivery WHERE dispatch_id=%s AND task_id=%s",
            (turn["dispatch_id"], turn["task_id"]),
        )
    ).fetchone()
    if not source:
        raise ValueError("Task output has no accepted delivery")
    if source["body"].get("type") == "notice":
        # Followers make meaningful Task changes explicitly through Formation's API.
        return
    body = None
    error = validation_error
    try:
        if error_kind:
            decision = {
                "kind": error_kind,
                "payload": {"comment": text, "attachments": []},
                "links": {},
            }
        else:
            decision = TurnDecision.model_validate_json(text).model_dump(mode="json")
        body = {
            "actor": {"kind": "agent", "id": str(turn["instance_id"])},
            "kind": decision["kind"],
            "role": source["body"]["role"],
            "start_dispatch_id": str(turn["dispatch_id"]),
            "conversation_ref": {
                "conversation_id": str(turn["conversation_id"]),
                "entry_id": str(entry_id),
            },
            "payload": decision["payload"],
            "links": decision["links"],
        }
    except ValidationError, ValueError:
        error = "invalid_task_outcome"
    await connection.execute(
        "INSERT INTO hangar.task_outcome "
        "(conversation_entry_id,task_id,dispatch_id,operation_key,body,state_id,error_code) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s)",
        (
            entry_id,
            turn["task_id"],
            turn["dispatch_id"],
            f"conversation-entry:{entry_id}",
            Jsonb(body) if body is not None else None,
            3 if error else 1,
            error,
        ),
    )
