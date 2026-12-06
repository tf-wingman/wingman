"""Task read and command results published in Formation's OpenAPI schema."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field
from wingman_wire.models import (
    Actor,
    AppendagePayload,
    Reference,
    TaskAmendment,
    TaskPayload,
    WireModel,
)
from wingman_wire.protocol import Role

TaskStatus = Literal[
    "created",
    "in_progress",
    "submitted",
    "testing",
    "findings_submitted",
    "fixing",
    "fix_submitted",
    "paused",
    "done",
    "failed",
    "blocked",
    "stopped_by_user",
    "cancelled",
]


class TaskCreated(WireModel):
    task_id: UUID
    entry_id: UUID
    sequence: int
    status: Literal["created"]
    dispatch_id: UUID


class Assignment(WireModel):
    agent: Reference
    node: Reference


class TaskRoles(WireModel):
    creator: Assignment
    assignee: Assignment
    tester: Assignment | None
    fixer: Assignment | None


class TaskDetail(WireModel):
    id: UUID
    project: Reference
    sequence: int
    original_payload: TaskPayload
    effective_payload: TaskPayload
    roles: TaskRoles
    status: TaskStatus
    active_role: Role | None
    prior_phase: TaskStatus | None
    pause: dict | None
    stop: dict | None
    related_task_ids: list[UUID]
    successor_id: UUID | None
    dispatch_state: (
        Literal[
            "pending", "accepted", "started", "delivered", "uncertain", "rejected", "suppressed"
        ]
        | None
    )


class ConversationRef(WireModel):
    conversation_id: UUID
    entry_id: UUID


class TaskHistoryEntry(WireModel):
    id: UUID
    sequence: int
    at: datetime
    actor: Actor
    role: Role | None
    kind: str
    payload: TaskPayload | AppendagePayload
    from_status: TaskStatus | None
    to_status: TaskStatus
    links: dict[str, UUID]
    conversation_ref: ConversationRef | None
    amendment: TaskAmendment | None = Field(default=None, exclude_if=lambda value: value is None)
