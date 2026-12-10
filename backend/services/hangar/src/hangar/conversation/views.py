"""Conversation transcript wire values retain immutable text and nullable routing links."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator
from wingman_wire.models import Actor, Attachment, WireModel

from hangar.coding_agent_connector.work import WorkSummary
from hangar.conversation.record import EntryKind


class TaskReference(WireModel):
    task_id: UUID
    entry_id: UUID | None


class EntryView(WireModel):
    id: UUID
    sequence: int
    kind: EntryKind
    at: datetime
    actor: Actor
    actor_label: str | None
    text: str
    commander_text: str | None = None
    source_text: str | None = None
    work: WorkSummary | None = None
    attachments: list[Attachment]
    source_message_id: UUID | None
    dispatch_id: UUID | None
    task_ref: TaskReference | None
    dm: dict | None = None
    delivery_state: Literal["accepted", "started", "delivered", "uncertain", "rejected"] | None = (
        None
    )


class EntryWindow(WireModel):
    items: list[EntryView]
    previous_cursor: str | None
    next_cursor: str | None
    as_of: datetime
    snapshot: UUID


class WindowQuery(WireModel):
    limit: int = Field(default=50, ge=1, le=100)
    around: int | None = Field(default=None, ge=1)
    around_entry_id: UUID | None = None
    before: int | None = Field(default=None, ge=1)
    after: int | None = Field(default=None, ge=0)
    snapshot: UUID | None = None
    cursor: str | None = None

    @model_validator(mode="after")
    def one_anchor(self):
        anchors = sum(
            value is not None
            for value in (self.around, self.around_entry_id, self.before, self.after)
        )
        if anchors > 1 or (self.cursor and anchors):
            raise ValueError("Use one transcript anchor or a cursor")
        return self
