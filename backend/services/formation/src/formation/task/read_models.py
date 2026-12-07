"""Board and report filters operate on the same immutable read snapshot."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator
from wingman_wire.models import Reference, WireModel
from wingman_wire.protocol import Role

from formation.task.models import TaskStatus

Lane = Literal["queue", "work", "review", "rework", "on_hold", "closed"]
ParticipantRole = Literal["creator", "assignee", "tester", "fixer"]
LANES = (
    ("queue", "Queue", ("created",)),
    ("work", "Work", ("in_progress",)),
    ("review", "Review", ("submitted", "testing")),
    ("rework", "Rework", ("findings_submitted", "fixing", "fix_submitted")),
    ("on_hold", "On hold", ("paused", "stopped_by_user")),
    ("closed", "Closed", ("done", "failed", "blocked", "cancelled")),
)


class ParticipantFilters(WireModel):
    project_id: UUID | None = None
    participant_id: UUID | None = None
    role: ParticipantRole | None = None
    node_id: UUID | None = None


class TaskFilters(ParticipantFilters):
    status: TaskStatus | None = None
    updated_from: AwareDatetime | None = None
    updated_until: AwareDatetime | None = None
    done_from: AwareDatetime | None = None
    done_until: AwareDatetime | None = None

    @model_validator(mode="after")
    def valid_ranges(self):
        for lower, upper in (
            (self.updated_from, self.updated_until),
            (self.done_from, self.done_until),
        ):
            if lower and upper and lower >= upper:
                raise ValueError("Range upper bound must be after its lower bound")
        return self


class SnapshotQuery(TaskFilters):
    snapshot: UUID | None = None
    limit: int = Field(default=50, ge=1, le=100)


class BoardQuery(SnapshotQuery):
    selected_task_id: UUID | None = None


class TasksQuery(SnapshotQuery):
    lane: Lane | None = None
    cursor: str | None = None


class TaskCard(WireModel):
    id: UUID
    title: str
    project: Reference
    status: TaskStatus
    active_role: Role | None
    active_agent: Reference | None
    prior_phase: TaskStatus | None
    last_change_at: datetime


class CodeChoice(WireModel):
    code: str
    label: str


class FilterChoices(WireModel):
    projects: list[Reference]
    participants: list[Reference]
    nodes: list[Reference]
    roles: list[CodeChoice]
    statuses: list[CodeChoice]


class BoardLane(WireModel):
    code: Lane
    label: str
    total: int
    items: list[TaskCard]
    next_cursor: str | None


class SelectedPage(WireModel):
    lane: Lane
    cursor: str | None


class BoardView(WireModel):
    selected_page: SelectedPage | None = None
    as_of: datetime
    snapshot: UUID
    filter_choices: FilterChoices
    lanes: list[BoardLane]
