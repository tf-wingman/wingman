"""Formation–Hangar frames, independent of either runtime implementation."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, TypeAdapter, model_validator

from wingman_wire.models import Actor, AppendagePayload, TaskAmendment, TaskPayload, WireModel

Role = Literal["assignee", "tester", "fixer"]


class InstanceRegistration(WireModel):
    agent_id: UUID
    base_group: Literal["wingman", "coordinator", "project_manager", "drone"]
    status: str
    thread_state: Literal["available", "unknown", "lost"]


class Register(WireModel):
    type: Literal["register"]
    node_id: UUID
    cluster_id: UUID
    protocol_major: int
    registration_id: UUID
    part: int = Field(ge=0)
    final: bool
    instances: list[InstanceRegistration] = Field(max_length=1000)


class Registered(WireModel):
    type: Literal["registered"]
    registration_id: UUID
    generation: UUID
    accepted_count: int = Field(ge=0)


class HistoryEntry(WireModel):
    id: UUID
    sequence: int = Field(ge=1)
    kind: str
    actor: Actor
    role: Role | None = None
    payload: TaskPayload | AppendagePayload
    links: dict[str, UUID] = Field(default_factory=dict)
    amendment: TaskAmendment | None = Field(default=None, exclude_if=lambda value: value is None)


class FrozenScope(WireModel):
    entry_id: UUID
    sequence: int = Field(ge=1)
    payload: TaskPayload


class Handoff(WireModel):
    frozen_scope: FrozenScope
    submission: HistoryEntry
    findings: HistoryEntry | None
    fix: HistoryEntry | None
    intervening_entries: list[HistoryEntry]


class Dispatch(WireModel):
    type: Literal["dispatch"]
    dispatch_id: UUID
    operation: Literal["start", "update", "resume"]
    task_id: UUID
    agent_id: UUID
    role: Role
    source_entry_id: UUID
    source_sequence: int = Field(ge=1)
    target_start_dispatch_id: UUID | None = None
    payload: TaskPayload | AppendagePayload
    handoff: Handoff | None = None
    history: list[HistoryEntry] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid_turn_input(self):
        if self.operation == "update":
            if self.target_start_dispatch_id is None or not isinstance(
                self.payload, AppendagePayload
            ):
                raise ValueError("An update requires a target start ID and appendage payload")
        elif self.target_start_dispatch_id is not None:
            raise ValueError("Only an update targets an existing start dispatch")
        elif self.role == "assignee" and not isinstance(self.payload, TaskPayload):
            raise ValueError("An Assignee start or resume requires the Task payload")
        elif self.role in ("tester", "fixer"):
            if self.handoff is None or not isinstance(self.payload, AppendagePayload):
                raise ValueError("Testing and fixing require a handoff and appendage payload")
        return self


class Delivery(WireModel):
    type: Literal["delivery"]
    dispatch_id: UUID
    agent_id: UUID
    state: Literal["accepted", "started", "delivered", "uncertain", "rejected"]
    observed_at: datetime
    conversation_entry_id: UUID | None = None
    provider_turn_ref: str | None = None
    reason: str | None = None


class Stop(WireModel):
    type: Literal["stop"]
    stop_id: UUID
    task_id: UUID
    agent_id: UUID
    source_entry_id: UUID
    target_start_dispatch_id: UUID
    reason: str


class Stopped(WireModel):
    type: Literal["stopped"]
    stop_id: UUID
    target_start_dispatch_id: UUID
    agent_id: UUID
    state: Literal["confirmed", "uncertain"]
    observed_at: datetime


class ProjectRequest(WireModel):
    type: Literal["project_request"]
    request_id: UUID
    project_id: UUID
    manager_id: UUID
    actor: Actor
    source_conversation_ref: UUID | None
    payload: AppendagePayload


class Notice(WireModel):
    type: Literal["notice"]
    dispatch_id: UUID
    task_id: UUID
    agent_id: UUID
    source_entry_id: UUID
    source_sequence: int = Field(ge=1)
    payload: AppendagePayload


Frame = Annotated[
    Register | Registered | Dispatch | Delivery | Stop | Stopped | Notice | ProjectRequest,
    Field(discriminator="type"),
]
FRAME_ADAPTER = TypeAdapter(Frame)
