"""Recoverable controls always name the admitted Coding turn."""

from typing import Literal
from uuid import UUID

from pydantic import Field
from wingman_wire.database import Receipt
from wingman_wire.errors import ApiError
from wingman_wire.models import Actor, WireModel

from hangar.agent_harness.turn import read
from hangar.coding_agent_connector.types import SteeringUnsupported, TurnNotActive
from hangar.conversation.record import EntryDraft, append

Control = Literal["steer", "interrupt"]


class ControlInput(WireModel):
    text: str = Field(default="", max_length=150_000)


class ControlReceipt(WireModel):
    instance_id: UUID
    request_id: UUID
    action: Control
    state: Literal["requested", "delivered", "target_finished", "unsupported", "uncertain"]
    input_entry_id: UUID | None = None


async def apply(harness, instance_id, request_id, action: Control, body: ControlInput, key):
    if (action == "steer") != bool(body.text.strip()):
        raise ApiError(422, "invalid_turn_control", "Steering requires text")
    database = harness.database
    result = ControlReceipt(
        instance_id=instance_id, request_id=request_id, action=action, state="uncertain"
    )
    command = Receipt(
        database,
        Actor(kind="commander"),
        "coding_turn_control",
        str(key),
        {
            "instance_id": str(instance_id),
            "request_id": str(request_id),
            "action": action,
            "body": body.model_dump(mode="json"),
        },
    )
    async with database.transaction() as connection:
        previous = await command.lookup(connection)
        if previous:
            return ControlReceipt.model_validate(previous[1])
    # A connector may write a session-scoped interrupt. Reserve the same
    # instance runtime lock used by new turns until the control write returns.
    async with harness.commands.capacity, harness.commands.claim(instance_id) as connection:
        if connection is None:
            raise ApiError(
                409, "instance_busy", "This instance is admitting another operation", retryable=True
            )
        async with connection.transaction():
            previous = await command.begin(connection)
            if previous:
                return ControlReceipt.model_validate(previous[1])
            turn = await read(connection, request_id, harness.settings.node_id)
            if (
                turn["instance_id"] != instance_id
                or turn["commander_text"] is None
                or turn["dispatch_id"] is not None
            ):
                raise ApiError(
                    404, "unknown_turn", "No Coding turn belongs to this instance and key"
                )
            target = harness.live_targets.get(request_id)
            if turn["state"] != "running" or target is None:
                raise ApiError(409, "turn_not_active", "The named Coding turn is no longer active")
            if action == "steer":
                entry = await append(
                    connection,
                    turn["conversation_id"],
                    EntryDraft(
                        kind="input",
                        actor={"kind": "commander"},
                        text=body.text,
                        commander_text=body.text,
                        attachments=[],
                    ),
                )
                result.input_entry_id = entry["id"]
            await command.finish(connection, 202, result.model_dump(mode="json"))
        provider, session = target
        try:
            if action == "interrupt":
                await provider.interrupt(session, str(request_id))
                harness.decisions.expire(request_id)
                result.state = "requested"
            else:
                outcome = await provider.steer(
                    session, [{"type": "text", "text": body.text}], str(request_id)
                )
                result.state = outcome.state
        except TurnNotActive:
            result.state = "target_finished"
        except SteeringUnsupported:
            result.state = "unsupported"
        except OSError, RuntimeError, TimeoutError:
            # An uncertain write is visible and its key cannot send again.
            return result
        async with connection.transaction():
            await command.finish(connection, 202, result.model_dump(mode="json"))
    return result
